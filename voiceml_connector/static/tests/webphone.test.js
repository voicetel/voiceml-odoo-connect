import {
    advanceTime,
    animationFrame,
    describe,
    destroy,
    expect,
    test,
    waitFor,
    waitUntil,
} from "@odoo/hoot";
import {
    contains,
    makeServerError,
    mountView,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {loadVoiceML, phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {browser} from "@web/core/browser/browser";
import {makeMockEnv} from "@web/../tests/_framework/env_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";
import {registry} from "@web/core/registry";
import {user} from "@web/core/user";

describe.current.tags("desktop");
defineMailModels();

const SYSTRAY = "voiceml_connector.webphone";
const arch = `<form><field name="phone" widget="phone"/></form>`;
const TICKET = "t".repeat(32);
const RESUME = "r".repeat(32);
const DESTINATION = "+16313530000";
const CALLER = "+12165285911";
const LEG = `CA${"1".repeat(32)}`;
const MENU = ".o_voiceml_webphone";
const REMOTE = `${MENU} .o_voiceml_caller`;
const MUTE = `${MENU} button[title='Mute']`;
const HOLD = `${MENU} button[title='Hold']`;
const TRANSFER = `${MENU} button[title='Transfer']`;
const HELD = `${MENU} .o_voiceml_held`;
const ANSWER = `${MENU} button:contains(Answer)`;
const RESUME_BUTTON = `${HELD} button[title='Resume the call on hold']`;

async function mountPartner() {
    const pyEnv = await startServer();
    const resId = pyEnv["res.partner"].create({name: "Dest", phone: DESTINATION});
    await mountView({
        type: "form",
        resModel: "res.partner",
        resId,
        readonly: true,
        arch,
    });
}

/** Waits for a change of the component that has no selector to wait for. */
async function until(condition) {
    for (let attempt = 0; attempt < 100 && !condition(); attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
    expect(condition()).toBe(true);
}

const gone = (selector) => () => !document.querySelector(selector);
const enabled = (selector) => () => {
    const element = document.querySelector(selector);
    return element && !element.disabled;
};

class Endpoint {
    listeners = {};
    on(event, listener) {
        (this.listeners[event] ??= []).push(listener);
    }
    emit(event, ...args) {
        for (const listener of this.listeners[event] || []) {
            listener(...args);
        }
    }
}

class FakeCall extends Endpoint {
    constructor(parameters, customParameters = {}) {
        super();
        this.parameters = parameters;
        this.customParameters = customParameters;
    }
    /** The provider answers: the leg now has its CallSid. */
    answered(sid = LEG) {
        this.parameters = {...this.parameters, CallSid: sid};
        this.emit("accept", this);
    }
    accept() {
        expect.step("accept");
        this.answered(this.parameters.CallSid);
    }
    reject() {
        expect.step("reject");
    }
    ignore() {
        expect.step("ignore");
    }
    disconnect() {
        expect.step("disconnect");
    }
    mute(muted) {
        expect.step(`mute:${muted}`);
    }
    sendDigits(digits) {
        expect.step(`digits:${digits}`);
    }
}

// The SDK's audio helper: the ringtone switch, devices and their tests.
// Tests flip `outputs` for a browser that can choose a speaker.
const audioBehavior = {outputs: false};
class FakeAudio extends Endpoint {
    constructor(device) {
        super();
        this.device = device;
        this.isOutputSelectionSupported = audioBehavior.outputs;
        this.availableOutputDevices = new Map([["spk-2", {deviceId: "spk-2"}]]);
        const collection = (name) => ({
            set: async (id) => expect.step(`${name}:${id}`),
            test: async (sound) => expect.step(`${name} test:${sound}`),
        });
        this.speakerDevices = collection("speaker");
        this.ringtoneDevices = collection("ringtone");
    }
    incoming(on) {
        this.device.ringer = on;
    }
    async setAudioConstraints(constraints) {
        expect.step(`microphone:${constraints.deviceId.ideal}`);
    }
    async unsetAudioConstraints() {
        expect.step("microphone:default");
    }
    async refresh() {
        // The devices are read again.
    }
}

// A stand-in for the SDK's Device and Call: the provider's SDK is the
// browser phone's only stack, so this is all the phone talks to.
const created = [];
class FakeDevice extends Endpoint {
    constructor(token, options) {
        super();
        created.push(this);
        this.token = token;
        this.options = options;
        // The ringtone switch both SDKs have
        this.audio = new FakeAudio(this);
    }
    async register() {
        this.emit("registered");
    }
    async connect({params}) {
        expect.step(`connect:${params.Ticket}`);
        this.call = new FakeCall({}, params);
        return this.call;
    }
    updateToken(token) {
        expect.step(`token:${token}`);
        this.token = token;
    }
    destroy() {
        this.destroyed = true;
    }
}
phoneSDKs.add("fake", async () => ({Device: FakeDevice}), {force: true});

// The unread texts the server reports, for the tests of conversations
const unreadTexts = {count: 0};

/** The record a call is placed from, in a step: its model, or a lead's bare id. */
const originModel = (origin) => (Array.isArray(origin) ? origin[0] : origin);

function mockPhone({token = "tok", held = false, sdk = "fake", ...more} = {}) {
    created.length = 0;
    onRpc("res.users", "voiceml_phone_registration", () => {
        expect.step("registration");
        return token ? {sdk, token, held, ...more} : {sdk, ...more};
    });
    // Odoo puts the number in E.164 form before anything is dialed
    onRpc(
        "res.users",
        "voiceml_dial_number",
        ({args}) => args[0].replace(/[^\d+]/g, "") || false
    );
    onRpc("voiceml.call", "action_browser_call", ({args}) => {
        if (args[4]) {
            expect.step(`ticket for extension:${args[4]}`);
            return {ticket: TICKET, to: "101", extension_id: args[4]};
        }
        if (args[2]) {
            expect.step(`ticket for colleague:${args[2]}`);
            return {ticket: TICKET, to: "Ada", colleague_id: args[2]};
        }
        expect.step(`ticket:${args[0]}:${originModel(args[1])}`);
        return {ticket: TICKET, to: DESTINATION};
    });
    // A callback is a step of its own: a test that expects none fails on it
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(`callback:${args[0]}:${originModel(args[1] || false)}`);
        return {type: "ir.actions.act_window_close"};
    });
    onRpc("res.users", "voiceml_phone_unread", () => unreadTexts.count);
    onRpc("res.users", "voiceml_phone_queues", () => more.queues || []);
}

/** The phone panel, opened, once the SDK has registered the device. */
async function mountRegistered() {
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    expect(created).toHaveLength(1);
    expect.verifySteps(["registration"]);
    return phone;
}

/** Counts the notifications the phone shows, as steps. */
function mockNotifications(phone) {
    const counter = {shown: 0};
    patchWithCleanup(phone.notification, {
        add: (message, options = {}) => {
            counter.shown++;
            expect.step(`notify:${options.type || "info"}`);
        },
    });
    return counter;
}

/** A call placed from the keypad that the destination answered. */
async function activeCall(phone) {
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await waitFor(REMOTE);
    phone.session.answered();
    await until(enabled(HOLD));
    return phone.session;
}

test("the bundled VoiceML RTC SDK has the Device the phone drives", async () => {
    const VoiceML = await loadVoiceML();
    expect(globalThis.VoiceML).toBe(VoiceML);
    expect(phoneSDKs.get("voiceml")).toBe(loadVoiceML);
    for (const method of ["register", "connect", "updateToken", "destroy", "on"]) {
        expect(typeof VoiceML.Device.prototype[method]).toBe("function");
    }
    // A VoiceML call is held in the call itself (0.4.1)
    for (const method of ["hold", "isOnHold", "mute", "sendDigits", "disconnect"]) {
        expect(typeof VoiceML.Call.prototype[method]).toBe("function");
    }
});

test("the real VoiceML Device accepts a replacement token after expiry", async () => {
    const {Device} = await loadVoiceML();
    const transport = Object.assign(new Endpoint(), {
        identity: "odoo-test",
        register: async () => {
            // A successful transport registration needs no network here.
        },
        updateToken: (token) => expect.step(`transport:${token}`),
        destroy: () => {
            // This transport owns no resources.
        },
    });
    const device = new Device("initial", {transport});
    try {
        await device.register();
        device.on("error", ({code}) => {
            expect.step(`error:${code}`);
            device.updateToken("renewed");
        });
        transport.emit("unregistered");
        transport.emit("error", {code: 31205});
        transport.emit("registered");
        expect(device.state).toBe("registered");
        expect(device.token).toBe("renewed");
        expect.verifySteps(["transport:initial", "error:31205", "transport:renewed"]);
    } finally {
        device.destroy();
    }
});

test("the phone registers with the token and dials through the device", async () => {
    mockPhone({token: "signed-token"});
    const phone = await mountRegistered();
    const device = created[0];
    expect(device.token).toBe("signed-token");
    expect(device.options).toEqual({
        logLevel: "error",
        closeProtection: true,
        allowIncomingWhileBusy: true,
    });
    phone.state.entry = "+1 631-353-0000";
    await phone.dialEntry();
    await waitFor(REMOTE);
    const call = phone.session;
    expect(call.customParameters).toEqual({To: DESTINATION, Ticket: TICKET});
    expect(phone.state.remote).toBe(DESTINATION);
    expect(phone.state.entry).toBe("");
    // No call control before the provider names the leg
    expect(phone.canControl).toBe(false);
    call.answered();
    expect(phone.state.phase).toBe("active");
    expect(phone.state.callSid).toBe(LEG);
    await until(enabled(MUTE));
    await contains(MUTE).click();
    await contains(`${MENU} [data-digit='1']`).click();
    await contains(`${MENU} button[title='Hang up']`).click();
    expect(phone.state.phase).toBe("ending");
    call.emit("disconnect");
    await until(gone(REMOTE));
    expect(phone.state.phase).toBe(null);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "mute:true",
        "digits:1",
        "disconnect",
    ]);
});

test("Twilio devices load every default sound locally, never from Twilio's CDN", async () => {
    const getSDK = phoneSDKs.get.bind(phoneSDKs);
    patchWithCleanup(phoneSDKs, {
        get: (key) =>
            key === "twilio" ? async () => ({Device: FakeDevice}) : getSDK(key),
    });
    patchWithCleanup(audioBehavior, {outputs: true});
    mockPhone({token: "twilio-token", sdk: "twilio", practice: true});
    const phone = await mountRegistered();
    const device = created[0];
    expect(device.token).toBe("twilio-token");
    expect(device.options.logLevel).toBe("error");
    expect(device.options.closeProtection).toBe(true);
    expect(device.options.allowIncomingWhileBusy).toBe(true);
    const base = "/voiceml_twilio_phone/static/lib/twilio-voice/sounds";
    const files = {
        incoming: "incoming.mp3",
        outgoing: "outgoing.mp3",
        disconnect: "disconnect.mp3",
        dtmf0: "dtmf-0.mp3",
        dtmf1: "dtmf-1.mp3",
        dtmf2: "dtmf-2.mp3",
        dtmf3: "dtmf-3.mp3",
        dtmf4: "dtmf-4.mp3",
        dtmf5: "dtmf-5.mp3",
        dtmf6: "dtmf-6.mp3",
        dtmf7: "dtmf-7.mp3",
        dtmf8: "dtmf-8.mp3",
        dtmf9: "dtmf-9.mp3",
        dtmfs: "dtmf-star.mp3",
        dtmfh: "dtmf-hash.mp3",
    };
    const expected = {};
    for (const [key, name] of Object.entries(files)) {
        expected[key] = `${base}/${name}`;
    }
    expect(device.options.sounds).toEqual(expected);
    for (const url of Object.values(device.options.sounds)) {
        expect(url.startsWith(`${base}/`)).toBe(true);
        expect(url).not.toInclude("sdk.twilio.com");
    }
    // The speaker test plays the outgoing sound, from the same place
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await contains(`${MENU} button[title='Play a test sound']`).click();
    await expect.waitForSteps([`speaker test:${base}/outgoing.mp3`]);
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();

    // Practice on a Twilio account uses the simulated Device, with no SDK sounds
    phone.togglePractice();
    await until(
        () =>
            phone.state.practice &&
            phone.state.status === "registered" &&
            phone.device?.token === "practice"
    );
    expect(phone.device.options.sounds).toBe(undefined);
    expect(phone.testSound).toBe(undefined);
    expect(device.destroyed).toBe(true);
    expect.verifySteps([]);
});

test("with a registered device the Call button dials from the browser", async () => {
    mockPhone();
    onRpc("has_group", () => true);
    await mountPartner();
    const phone = await mountRegistered();
    await contains(".o_field_phone_voiceml").click();
    await waitFor(REMOTE);
    expect(phone.state.remote).toBe(DESTINATION);
    phone.session.answered();
    await until(enabled(HOLD));
    expect(TRANSFER).toHaveCount(1);
    expect.verifySteps([`ticket:${DESTINATION}:res.partner`, `connect:${TICKET}`]);
});

test("without a token the Call button falls back to click-to-call", async () => {
    mockPhone({token: false});
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(`callback:${args[0]}`);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner();
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    // The panel shows muted text while loading too: wait for the status itself
    await until(() => phone.state.status === "unconfigured");
    await waitFor(`${MENU} .text-muted.small`);
    expect(created).toHaveLength(0);
    await contains(".o_field_phone_voiceml").click();
    expect.verifySteps(["registration", `callback:${DESTINATION}`]);
});

test("a provider whose SDK is not installed has no browser phone", async () => {
    mockPhone({sdk: "not-installed"});
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    // The panel shows muted text while loading too: wait for the status itself
    await until(() => phone.state.status === "unconfigured");
    await waitFor(`${MENU} .text-muted.small`);
    expect(created).toHaveLength(0);
    expect.verifySteps(["registration"]);
});

test("a call that cannot start is reported and leaves the phone free", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    phone.device.connect = async () => {
        throw new Error("no microphone");
    };
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await until(() => notifications.shown === 1);
    expect(phone.session).toBe(null);
    expect(phone.state.status).toBe("registered");
    expect.verifySteps([`ticket:${DESTINATION}:false`, "notify:warning"]);
});

test("a call Odoo refuses says why once, places no callback and leaves the phone free", async () => {
    const REFUSAL = "This number may not be called.";
    const SHOWN = `.modal:contains(${REFUSAL})`;
    mockPhone();
    onRpc("has_group", () => true);
    let refused = true;
    onRpc("voiceml.call", "action_browser_call", ({args}) => {
        if (refused) {
            expect.step("refused");
            throw makeServerError({message: REFUSAL});
        }
        expect.step(`ticket:${args[0]}:${originModel(args[1])}`);
        return {ticket: TICKET, to: DESTINATION};
    });
    await mountPartner();
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    // The refusal is Odoo's to show, as for any request it refuses
    expect.errors(2);
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await waitFor(SHOWN);
    expect(".modal").toHaveCount(1);
    await contains(".modal button:contains(Close)").click();
    await until(gone(".modal"));
    expect(phone.dialing).toBe(false);
    expect(phone.session).toBe(null);
    // What was typed is still there to correct
    expect(phone.state.entry).toBe(DESTINATION);
    // A record's Call button: the refusal is the answer, and no callback follows
    await contains(".o_field_phone_voiceml").click();
    await waitFor(SHOWN);
    expect(".modal").toHaveCount(1);
    await contains(".modal button:contains(Close)").click();
    await until(gone(".modal"));
    expect(phone.dialing).toBe(false);
    expect(notifications.shown).toBe(0);
    expect.verifyErrors([REFUSAL, REFUSAL]);
    expect.verifySteps(["refused", "refused"]);
    refused = false;
    await contains(".o_field_phone_voiceml").click();
    await waitFor(REMOTE);
    expect.verifySteps([`ticket:${DESTINATION}:res.partner`, `connect:${TICKET}`]);
});

test("a call the device cannot start from a Call button is told once, with no callback", async () => {
    mockPhone();
    onRpc("has_group", () => true);
    await mountPartner();
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    const connect = phone.device.connect;
    phone.device.connect = async () => {
        throw new Error("no microphone");
    };
    await contains(".o_field_phone_voiceml").click();
    await until(() => notifications.shown === 1 && !phone.dialing);
    expect(phone.session).toBe(null);
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect.verifySteps([`ticket:${DESTINATION}:res.partner`, "notify:warning"]);
    phone.device.connect = connect;
    await contains(".o_field_phone_voiceml").click();
    await waitFor(REMOTE);
    expect(notifications.shown).toBe(1);
    expect.verifySteps([`ticket:${DESTINATION}:res.partner`, `connect:${TICKET}`]);
});

test("a call error clears the call and a lost connection takes the phone offline", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const device = phone.device;
    const notifications = mockNotifications(phone);
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await waitFor(REMOTE);
    phone.session.emit("error", {code: 31486, message: "busy"});
    await until(gone(REMOTE));
    expect(phone.session).toBe(null);
    expect(phone.state.status).toBe("registered");
    // The signalling connection drops: one notice, and the SDK reconnects
    device.emit("error", {code: 31005, message: "closed"});
    device.emit("error", {code: 31000, message: "unknown"});
    expect(phone.state.status).toBe("failed");
    device.emit("registered");
    expect(phone.state.status).toBe("registered");
    expect(notifications.shown).toBe(2);
    phone.stop();
    expect(device.destroyed).toBe(true);
    expect(phone.device).toBe(null);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "notify:warning",
        "notify:warning",
    ]);
});

test("a refused sign-in waits for the user to retry", async () => {
    mockPhone();
    const phone = await mountRegistered();
    created[0].emit("error", {code: 31202, message: "bad signature"});
    await waitFor(`${MENU} .alert-danger`);
    expect(phone.state.status).toBe("failed");
    await contains(`${MENU} .alert-danger button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    expect(created).toHaveLength(2);
    expect(created[0].destroyed).toBe(true);
    expect.verifySteps(["registration"]);
});

test("an expiring or expired token is renewed without a new device", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const device = created[0];
    device.emit("tokenWillExpire", device);
    device.emit("error", {code: 31205, message: "VoiceML token expired"});
    await expect.waitForSteps(["registration", "token:tok"]);
    device.emit("error", {code: 20104, message: "Twilio token expired"});
    await expect.waitForSteps(["registration", "token:tok"]);
    expect(phone.state.error).toBe("");
    expect(created).toHaveLength(1);
});

test("a transient renewal failure keeps the registered device and retries", async () => {
    mockPhone();
    const phone = await mountRegistered();
    let fail = true;
    onRpc("res.users", "voiceml_phone_registration", () => {
        if (fail) {
            fail = false;
            expect.step("renewal failed");
            throw new Error("server restarting");
        }
        expect.step("renewal succeeded");
        return {sdk: "fake", token: "renewed", held: false};
    });
    const device = created[0];
    device.emit("tokenWillExpire", device);
    await expect.waitForSteps(["renewal failed"]);
    expect(phone.state.status).toBe("registered");
    expect(device.token).toBe("tok");
    await advanceTime(2000);
    await expect.waitForSteps(["renewal succeeded", "token:renewed"]);
    expect(created).toHaveLength(1);
});

test("a renewal response cannot update a replaced device", async () => {
    mockPhone();
    const phone = await mountRegistered();
    let reply = null;
    const pending = new Promise((resolve) => {
        reply = resolve;
    });
    let requests = 0;
    onRpc("res.users", "voiceml_phone_registration", () => {
        expect.step("registration requested");
        return requests++ === 0 ? pending : {sdk: "fake", token: "replacement"};
    });
    const device = created[0];
    const renewal = phone.refreshToken(device);
    await expect.waitForSteps(["registration requested"]);
    phone.reconnect();
    await expect.waitForSteps(["registration requested"]);
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    reply({sdk: "fake", token: "obsolete"});
    await renewal;
    expect(device.destroyed).toBe(true);
    expect(device.token).toBe("tok");
    expect(created[1].token).toBe("replacement");
    expect.verifySteps([]);
});

test("an incoming call rings, is answered, and a waiting one rings when it ends", async () => {
    mockPhone();
    onRpc("res.partner", "search_read", () => [{id: 1, display_name: "Caller Co"}]);
    const phone = await mountRegistered();
    const device = created[0];
    const first = new FakeCall({From: CALLER, CallSid: LEG});
    device.emit("incoming", first);
    await waitFor(ANSWER);
    await waitFor(`${REMOTE}:contains(Caller Co)`);
    await contains(ANSWER).click();
    expect(phone.state.phase).toBe("active");
    expect(phone.canControl).toBe(true);
    // A second call waits; once the first ends it rings on screen
    const second = new FakeCall({From: CALLER});
    device.emit("incoming", second);
    await waitFor(`${MENU} .o_voiceml_waiting`);
    await contains(`${MENU} button[title='Hang up']`).click();
    first.emit("disconnect");
    await until(gone(`${MENU} .o_voiceml_waiting`));
    await waitFor(ANSWER);
    expect(phone.session).toBe(second);
    await contains(`${MENU} button:contains(Reject)`).click();
    await until(gone(REMOTE));
    const last = new FakeCall({From: CALLER});
    device.emit("incoming", last);
    await waitFor(ANSWER);
    last.emit("cancel");
    await waitFor(`${MENU} button[title='Dial']`);
    expect.verifySteps(["accept", "disconnect", "reject"]);
});

test("hold moves the other party to Odoo's queue and resume brings it back", async () => {
    mockPhone();
    onRpc("voiceml.call", "action_browser_hold", ({args}) => {
        expect.step(`hold:${args[0]}`);
        return {id: 7, remote: DESTINATION};
    });
    onRpc("voiceml.call", "action_browser_resume", ({args}) => {
        expect.step(`resume:${args[0]}`);
        return {ticket: RESUME};
    });
    const phone = await mountRegistered();
    const call = await activeCall(phone);
    await contains(HOLD).click();
    await waitFor(HELD);
    expect(phone.state.phase).toBe("ending");
    // The provider ends the browser leg once the other party has left it
    call.emit("disconnect");
    await until(gone(REMOTE));
    expect(`${HELD}:contains(${DESTINATION})`).toHaveCount(1);
    // Another call can be placed meanwhile, but not resumed into
    await activeCall(phone);
    expect(RESUME_BUTTON).toHaveAttribute("disabled");
    phone.session.emit("disconnect");
    await until(enabled(RESUME_BUTTON));
    await contains(RESUME_BUTTON).click();
    await waitFor(REMOTE);
    expect(HELD).toHaveCount(0);
    expect(phone.state.remote).toBe(DESTINATION);
    expect(phone.session.customParameters.Ticket).toBe(RESUME);
    const dialed = [`ticket:${DESTINATION}:false`, `connect:${TICKET}`];
    expect.verifySteps([
        ...dialed,
        `hold:${LEG}`,
        ...dialed,
        "resume:7",
        `connect:${RESUME}`,
    ]);
});

test("a leg the provider is slow to end is hung up", async () => {
    mockPhone();
    onRpc("voiceml.call", "action_browser_hold", () => ({id: 7, remote: DESTINATION}));
    const phone = await mountRegistered();
    await activeCall(phone);
    await contains(HOLD).click();
    await waitFor(HELD);
    await advanceTime(5000);
    await until(gone(REMOTE));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "disconnect",
    ]);
});

test("an SDK rejection leaves a held call available for another Resume", async () => {
    const held = {id: 7, remote: DESTINATION};
    mockPhone({held});
    onRpc("res.users", "voiceml_phone_held", () => held);
    onRpc("voiceml.call", "action_browser_resume", () => {
        expect.step("resume");
        return {ticket: RESUME};
    });
    const phone = await mountRegistered();
    mockNotifications(phone);
    let fail = true;
    patchWithCleanup(phone.device, {
        async connect(options) {
            if (fail) {
                throw new Error("SDK could not connect");
            }
            return super.connect(options);
        },
    });
    await phone.resume();
    expect(phone.session).toBe(null);
    expect(phone.state.held).toEqual(held);
    await until(enabled(RESUME_BUTTON));
    fail = false;
    await contains(RESUME_BUTTON).click();
    await waitFor(REMOTE);
    expect(HELD).toHaveCount(0);
    expect.verifySteps(["resume", "notify:warning", "resume", `connect:${RESUME}`]);
});

test("transfer sends the live call on, then a held one", async () => {
    mockPhone();
    const notifications = {shown: 0};
    onRpc("voiceml.call", "action_browser_transfer", ({args}) => {
        expect.step(`transfer:${args.join(",")}`);
        return true;
    });
    onRpc("voiceml.call", "action_browser_hold", () => ({id: 7, remote: DESTINATION}));
    const phone = await mountRegistered();
    patchWithCleanup(phone.notification, {add: () => notifications.shown++});
    let call = await activeCall(phone);
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(TRANSFER).click();
    await until(() => notifications.shown === 1);
    expect(phone.state.entry).toBe("");
    call.emit("disconnect");
    await until(gone(REMOTE));
    call = await activeCall(phone);
    await contains(HOLD).click();
    await waitFor(HELD);
    call.emit("disconnect");
    await until(gone(REMOTE));
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(TRANSFER).click();
    await until(gone(HELD));
    const dialed = [`ticket:${DESTINATION}:false`, `connect:${TICKET}`];
    expect.verifySteps([
        ...dialed,
        `transfer:${CALLER},${LEG},false,false`,
        ...dialed,
        `transfer:${CALLER},false,7,false`,
    ]);
});

test("a held call shown at sign-in can be ended, and follows the server", async () => {
    mockPhone({held: {id: 7, remote: DESTINATION}});
    onRpc("voiceml.call", "action_browser_hangup_held", ({args}) => {
        expect.step(`end:${args[0]}`);
        return true;
    });
    let held = {id: 8, remote: CALLER};
    onRpc("res.users", "voiceml_phone_held", () => held);
    const phone = await mountRegistered();
    expect(`${HELD}:contains(${DESTINATION})`).toHaveCount(1);
    await contains(`${HELD} button[title='End the call on hold']`).click();
    await until(gone(HELD));
    // Another tab put a call on hold, then the caller hung up
    phone.onHeldChanged();
    await waitFor(`${HELD}:contains(${CALLER})`);
    held = false;
    phone.onHeldChanged();
    await until(gone(HELD));
    expect.verifySteps(["end:7"]);
});

test("the panel hangs below its icon, whole", async () => {
    mockPhone();
    await mountRegistered();
    const icon = document.querySelector(`${MENU} > button`).getBoundingClientRect();
    const menu = document.querySelector(`${MENU}_menu`).getBoundingClientRect();
    expect(menu.height).toBeGreaterThan(100);
    expect(menu.top).toBeGreaterThan(icon.top + icon.height / 2);
});

test("the phone icon is registered only for a user with a token", async () => {
    mockPhone();
    await makeMockEnv();
    await waitUntil(() => registry.category("systray").contains(SYSTRAY));
    expect(registry.category("systray").contains(SYSTRAY)).toBe(true);
    expect.verifySteps(["registration"]);
});

test("a user without a token gets no phone icon", async () => {
    mockPhone({token: false});
    const env = await makeMockEnv();
    await env.services.voiceml_webphone.getRegistration();
    expect(registry.category("systray").contains(SYSTRAY)).toBe(false);
    expect.verifySteps(["registration"]);
});

test("a portal user is never asked for a registration", async () => {
    mockPhone();
    patchWithCleanup(user, {isInternalUser: false});
    const env = await makeMockEnv();
    expect(await env.services.voiceml_webphone.getRegistration()).toBe(false);
    expect(registry.category("systray").contains(SYSTRAY)).toBe(false);
    expect.verifySteps([]);
});

test("a phone whose SDK fails to start tries again by itself", async () => {
    let failures = 1;
    phoneSDKs.add(
        "flaky",
        async () => {
            if (failures-- > 0) {
                expect.step("sdk failed");
                throw new Error("offline");
            }
            return {Device: FakeDevice};
        },
        {force: true}
    );
    mockPhone({sdk: "flaky"});
    const phone = await mountWithCleanup(Webphone);
    await expect.waitForSteps(["registration", "sdk failed"]);
    await until(() => phone.state.status === "failed");
    await advanceTime(2000);
    await until(() => phone.state.status === "registered");
    expect.verifySteps(["registration"]);
    expect(created).toHaveLength(1);
});

test("practice waits for a call being dialed or picked up from a queue", async () => {
    mockPhone();
    const phone = await mountRegistered();
    mockNotifications(phone);
    const device = phone.device;
    phone.dialing = true;
    phone.togglePractice();
    expect(phone.state.practice).toBe(false);
    expect(phone.device).toBe(device);
    phone.dialing = false;
    phone.queuePickup = {entryId: 3};
    phone.togglePractice();
    expect(phone.device).toBe(device);
    phone.queuePickup = null;
    expect.verifySteps(["notify:info", "notify:info"]);
});

test("a failed registration request is retried with backoff", async () => {
    created.length = 0;
    let failures = 2;
    onRpc("res.users", "voiceml_phone_registration", () => {
        if (failures-- > 0) {
            expect.step("registration failed");
            throw new Error("server restarting");
        }
        expect.step("registration");
        return {sdk: "fake", token: "tok", held: false};
    });
    const phone = await mountWithCleanup(Webphone);
    await expect.waitForSteps(["registration failed"]);
    expect(phone.state.status).toBe("loading");
    await advanceTime(2000);
    await expect.waitForSteps(["registration failed"]);
    await advanceTime(2000);
    expect.verifySteps([]);
    await advanceTime(2000);
    await expect.waitForSteps(["registration"]);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
});

test("the dial field finds contacts by name, Enter dials, favorites have a tab", async () => {
    mockPhone();
    onRpc("res.partner", "search_read", ({kwargs}) => {
        const [, criterion] = kwargs.domain;
        expect.step(`search:${criterion.join(" ")}`);
        return [{id: 1, display_name: "Test Contact", phone_sanitized: DESTINATION}];
    });
    const phone = await mountRegistered();
    const field = `${MENU} input[aria-label='Name or number to call']`;
    await contains(field).edit("Tes", {confirm: false});
    await waitFor(`${MENU} .o_voiceml_matches li:contains(Test Contact)`);
    await contains(
        `${MENU} .o_voiceml_matches button[title='Toggle favorite']`
    ).click();
    expect(phone.state.favorites).toEqual([DESTINATION]);
    // Digits search the numbers, from the third one
    await contains(field).edit("63", {confirm: false});
    await until(() => !phone.state.matches.length);
    await contains(field).edit("631", {confirm: false});
    await until(() => phone.state.matches.length === 1);
    await contains(field).edit("Test", {confirm: false});
    await until(() => phone.state.matches.length === 1);
    await contains(field).press("Enter");
    await waitFor(REMOTE);
    expect(phone.state.remote).toBe(DESTINATION);
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    await contains(`${MENU} button[data-tab='favorites']`).click();
    await contains(
        `${MENU} .o_voiceml_favorites button:contains(${DESTINATION})`
    ).click();
    await waitFor(REMOTE);
    expect.verifySteps([
        "search:name ilike Tes",
        "search:phone_sanitized ilike 631",
        "search:name ilike Test",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
    ]);
});

const FIELD = `${MENU} input[aria-label='Name or number to call']`;
const BACKSPACE = `${MENU} .o_voiceml_keypad button:has(.fa-long-arrow-left)`;
const TESS = {id: 2, display_name: "Tess Other", phone_sanitized: CALLER};
const TEST = {id: 1, display_name: "Test Contact", phone_sanitized: DESTINATION};
const extension = (id, name) => ({
    id,
    extensionId: id,
    key: `extension:${id}`,
    name,
    username: name,
    domain: "sip.example.com",
    status: "available",
});

/**
 * A directory whose answer depends on the text searched for. The search of
 * `slow` is answered only once the test releases it, however long that takes.
 */
function mockDirectory(slow) {
    const contacts = {T: [TEST], Test: [TEST], Tes: [TESS, TEST]};
    const extensions = {101: [extension(91, "101")], 10: [extension(90, "100")]};
    const release = Promise.withResolvers();
    onRpc("res.partner", "search_read", async ({kwargs}) => {
        const [, [, , text]] = kwargs.domain;
        if (text === slow) {
            await release.promise;
        }
        return contacts[text] || [];
    });
    onRpc("res.users", "voiceml_phone_colleagues", () => []);
    onRpc("voiceml.sip.credential", "voiceml_phone_extensions", async ({args}) => {
        if (args[0] === slow) {
            await release.promise;
        }
        return extensions[args[0]] || [];
    });
    return release.resolve;
}

test("after the keypad's Backspace, Enter dials no contact found before it", async () => {
    mockPhone();
    const release = mockDirectory("Tes");
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    await contains(FIELD).edit("Test", {confirm: false});
    await waitFor(`${MENU} .o_voiceml_matches li:contains(Test Contact)`);
    await contains(BACKSPACE).click();
    expect(phone.state.entry).toBe("Tes");
    // The shorter text has not been searched yet: only the text is there to dial
    await contains(FIELD).press("Enter");
    await until(() => notifications.shown === 1);
    expect(phone.session).toBe(null);
    expect.verifySteps(["notify:info"]);
    // Once it has, Enter dials the first contact found for it
    release();
    await waitFor(`${MENU} .o_voiceml_matches li:contains(Tess Other)`);
    await contains(FIELD).press("Enter");
    await waitFor(REMOTE);
    expect.verifySteps([`ticket:${CALLER}:false`, `connect:${TICKET}`]);
});

test("after Backspace to nothing, no contact is left to dial", async () => {
    mockPhone();
    mockDirectory();
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    await contains(FIELD).edit("T", {confirm: false});
    await waitFor(`${MENU} .o_voiceml_matches li:contains(Test Contact)`);
    await contains(BACKSPACE).click();
    await until(gone(`${MENU} .o_voiceml_matches`));
    await contains(FIELD).press("Enter");
    await until(() => notifications.shown === 1);
    expect(phone.session).toBe(null);
    expect.verifySteps(["notify:info"]);
});

test("an extension found for a longer number is not called once a digit is deleted", async () => {
    mockPhone();
    const release = mockDirectory("10");
    const phone = await mountRegistered();
    const found = (name) => `${MENU} .o_voiceml_colleague_matches li:contains(${name})`;
    await contains(FIELD).edit("101", {confirm: false});
    await waitFor(found("101"));
    // With the keyboard, and Enter before the shorter number is searched
    await contains(FIELD).press("Backspace");
    expect(phone.state.entry).toBe("10");
    await contains(FIELD).press("Enter");
    await waitFor(REMOTE);
    expect(phone.session.customParameters.To).toBe(DESTINATION);
    expect.verifySteps(["ticket:10:false", `connect:${TICKET}`]);
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    // And after: the extension the shorter number finds
    release();
    await contains(FIELD).edit("101", {confirm: false});
    await waitFor(found("101"));
    await contains(FIELD).press("Backspace");
    await waitFor(found("100"));
    await contains(FIELD).press("Enter");
    await waitFor(REMOTE);
    expect(phone.session.customParameters.To).toBe("extension");
    expect.verifySteps(["ticket for extension:90", `connect:${TICKET}`]);
});

test("Enter while a longer text is being searched dials no contact of the shorter", async () => {
    mockPhone();
    const release = mockDirectory("Tesla");
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    await contains(FIELD).edit("Tes", {confirm: false});
    await waitFor(`${MENU} .o_voiceml_matches li:contains(Tess Other)`);
    await contains(FIELD).press("l");
    await contains(FIELD).press("a");
    expect(phone.state.entry).toBe("Tesla");
    await contains(FIELD).press("Enter");
    await until(() => notifications.shown === 1);
    expect(phone.session).toBe(null);
    release();
    await until(gone(`${MENU} .o_voiceml_matches`));
    expect.verifySteps(["notify:info"]);
});

test("keyboard digits send tones during a call, not while typing in a field", async () => {
    mockPhone();
    const phone = await mountRegistered();
    await activeCall(phone);
    const key = (target, value, options = {}) =>
        target.dispatchEvent(
            new KeyboardEvent("keydown", {key: value, bubbles: true, ...options})
        );
    key(document.body, "5");
    key(document.body, "#");
    key(document.body, "a");
    key(document.body, "7", {ctrlKey: true});
    key(document.body, "7", {repeat: true});
    key(document.querySelector(`${MENU} input`), "9");
    await waitFor(`${MENU} .o_voiceml_tones:contains(5#)`);
    // The keypad sends tones too, shown with the others
    await contains(`${MENU} [data-digit='1']`).click();
    await waitFor(`${MENU} .o_voiceml_tones:contains(5#1)`);
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    key(document.body, "3");
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "digits:5",
        "digits:#",
        "digits:1",
    ]);
});

test("recent calls are grouped by day and call back, open or star", async () => {
    mockPhone();
    const stamp = (days) =>
        luxon.DateTime.utc().minus({days}).toFormat("yyyy-MM-dd HH:mm:ss");
    onRpc("res.users", "voiceml_phone_recent", () => [
        {
            id: 3,
            direction: "inbound",
            number: CALLER,
            name: "Caller Co",
            partner_id: 9,
            outcome: "missed",
            duration: 0,
            date: stamp(0),
        },
        {
            id: 2,
            direction: "outbound",
            number: DESTINATION,
            name: "",
            partner_id: false,
            outcome: "answered",
            duration: 61,
            date: stamp(1),
        },
        {
            id: 1,
            direction: "outbound",
            number: DESTINATION,
            name: "",
            partner_id: false,
            outcome: "busy",
            duration: 0,
            date: stamp(9),
        },
    ]);
    const phone = await mountRegistered();
    patchWithCleanup(phone.env.services.action, {
        doAction: (action) => expect.step(`open:${action.res_model}:${action.res_id}`),
    });
    await contains(`${MENU} button[data-tab='recent']`).click();
    await waitFor(`${MENU} .o_voiceml_recent .fw-bold:contains(Today)`);
    expect(`${MENU} .o_voiceml_recent .fw-bold:contains(Yesterday)`).toHaveCount(1);
    expect(`${MENU} .o_voiceml_recent_line`).toHaveCount(3);
    expect(`${MENU} .o_voiceml_recent_line:contains(Missed)`).toHaveCount(1);
    expect(`${MENU} .o_voiceml_recent_line .text-danger`).toHaveCount(2);
    await contains(
        `${MENU} .o_voiceml_recent_line button[title='Toggle favorite']`
    ).click();
    expect(phone.state.favorites).toEqual([CALLER]);
    await contains(
        `${MENU} .o_voiceml_recent_line button[title='Open the call']`
    ).click();
    await contains(`${MENU} .o_voiceml_recent_line button[title='Call back']`).click();
    await waitFor(REMOTE);
    expect.verifySteps([
        "open:voiceml.call:3",
        `ticket:${CALLER}:false`,
        `connect:${TICKET}`,
    ]);
});

test("the ringer can be muted, and stays muted for the next device", async () => {
    mockPhone();
    const phone = await mountRegistered();
    expect(created[0].ringer).toBe(true);
    await contains(`${MENU} button[title='Mute the ringer']`).click();
    expect(created[0].ringer).toBe(false);
    expect(`${MENU} button[title='Mute the ringer'] .fa-bell-slash`).toHaveCount(1);
    created[0].emit("error", {code: 31202});
    await contains(`${MENU} .alert-danger button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    expect(created[1].ringer).toBe(false);
    expect(phone.state.ringerMuted).toBe(true);
    expect.verifySteps(["registration"]);
});

test("a desktop alert shows a call that rings in a hidden page", async () => {
    mockPhone();
    class FakeNotification {
        static permission = "default";
        static async requestPermission() {
            expect.step("permission");
            FakeNotification.permission = "granted";
            return "granted";
        }
        constructor(title, options) {
            expect.step(`alert:${title}:${options.body}`);
            FakeNotification.last = this;
        }
        close() {
            expect.step("alert closed");
        }
    }
    patchWithCleanup(browser, {Notification: FakeNotification});
    patchWithCleanup(Webphone.prototype, {pageHidden: () => true});
    const phone = await mountRegistered();
    await contains(`${MENU} button[title='Desktop alerts for incoming calls']`).click();
    await until(() => phone.state.alerts);
    phone.state.open = false;
    const call = new FakeCall({From: CALLER, CallSid: LEG});
    created[0].emit("incoming", call);
    await until(() => Boolean(FakeNotification.last));
    FakeNotification.last.onclick();
    expect(phone.state.open).toBe(true);
    call.emit("cancel");
    expect.verifySteps([
        "permission",
        "alert:Incoming call:Open Odoo to answer.",
        "alert closed",
    ]);
});

test("a call in progress can be hung up from the systray", async () => {
    mockPhone();
    const phone = await mountRegistered();
    await activeCall(phone);
    await contains(`${MENU} > button[title='Phone']`).click();
    expect(phone.state.open).toBe(false);
    await contains(`${MENU} .o_voiceml_systray_hangup`).click();
    expect(phone.state.phase).toBe("ending");
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "disconnect",
    ]);
});

test("the caller card opens a known contact and creates an unknown one", async () => {
    mockPhone();
    let contacts = [{id: 9, display_name: "Dest"}];
    onRpc("res.partner", "search_read", () => contacts);
    const phone = await mountRegistered();
    patchWithCleanup(phone.env.services.action, {
        doAction: (action) =>
            expect.step(
                `action:${action.res_id || "new"}:${action.context?.default_phone || ""}`
            ),
    });
    let call = await activeCall(phone);
    await waitFor(`${MENU} .o_voiceml_caller:contains(Dest)`);
    expect(`${MENU} .o_voiceml_caller img`).toHaveCount(1);
    await contains(`${MENU} button[title='Open contact']`).click();
    call.emit("disconnect");
    await until(gone(REMOTE));
    // A number two contacts share names nobody, and offers no new contact
    contacts = [
        {id: 9, display_name: "Dest"},
        {id: 10, display_name: "Other"},
    ];
    call = await activeCall(phone);
    await until(() => phone.state.callerChecked);
    await animationFrame();
    expect(`${MENU} .o_voiceml_caller button[title$='contact']`).toHaveCount(0);
    expect(`${MENU} .o_voiceml_caller:contains(Dest)`).toHaveCount(0);
    call.emit("disconnect");
    await until(gone(REMOTE));
    // An unknown number can become a contact
    contacts = [];
    call = await activeCall(phone);
    await waitFor(`${MENU} button[title='Create contact']`);
    await contains(`${MENU} button[title='Create contact']`).click();
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "action:9:",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `action:new:${DESTINATION}`,
    ]);
});

test("a call that fails says what to do", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const messages = [];
    patchWithCleanup(phone.notification, {
        add: (message) => messages.push(String(message)),
    });
    let call = await activeCall(phone);
    call.emit("error", {code: 31401});
    await until(() => messages.length === 1);
    expect(messages[0]).toInclude("microphone");
    await until(gone(REMOTE));
    call = await activeCall(phone);
    call.emit("error", {code: 31005});
    await until(() => messages.length === 2);
    await until(gone(REMOTE));
    expect(messages[1]).toInclude("network");
    call = await activeCall(phone);
    call.emit("error", {code: 31486});
    await until(() => messages.length === 3);
    expect(messages[2]).toBe("The phone could not complete the call.");
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
    ]);
});

test("the SIP phone's favorites move to the browser phone once", async () => {
    const legacy = "voiceml.phone.favorites:sip.example.com:101";
    const second = "voiceml.phone.favorites:two.example.com:202";
    const current = `voiceml.phone.favorites:fake:${user.userId}`;
    const other = "+15005550009";
    browser.localStorage.setItem(legacy, JSON.stringify([DESTINATION, CALLER, 7]));
    browser.localStorage.setItem(second, JSON.stringify([other, DESTINATION]));
    browser.localStorage.setItem(current, JSON.stringify([CALLER]));
    const keys = [legacy, second, "voiceml.phone.favorites:gone.example.com:303"];
    mockPhone({favorites_from: keys});
    const phone = await mountRegistered();
    expect(phone.state.favorites).toEqual([CALLER, DESTINATION, other]);
    expect(JSON.parse(browser.localStorage.getItem(current))).toEqual([
        CALLER,
        DESTINATION,
        other,
    ]);
    expect(browser.localStorage.getItem(legacy)).toBe(null);
    expect(browser.localStorage.getItem(second)).toBe(null);
    // The next registration names them again, and changes nothing
    phone.loadFavorites(keys);
    expect(phone.state.favorites).toEqual([CALLER, DESTINATION, other]);
});

test("a call whose SDK can hold is held in the call, without Odoo", async () => {
    mockPhone();
    onRpc("voiceml.call", "action_browser_hold", () =>
        expect.step("unexpected REST hold")
    );
    const phone = await mountRegistered();
    const call = await activeCall(phone);
    let refuse = false;
    call.hold = async (onHold) => {
        expect.step(`hold:${onHold}`);
        if (refuse) {
            throw new Error("491 Request Pending");
        }
    };
    const notifications = mockNotifications(phone);
    await contains(HOLD).click();
    await until(() => phone.state.onHold);
    await animationFrame();
    expect(`${HOLD}.active`).toHaveCount(1);
    expect(HELD).toHaveCount(0);
    expect(phone.session).toBe(call);
    // A refused change keeps the call as it was
    refuse = true;
    await contains(HOLD).click();
    await until(() => notifications.shown === 1);
    expect(phone.state.onHold).toBe(true);
    refuse = false;
    await until(enabled(HOLD));
    await contains(HOLD).click();
    await until(() => !phone.state.onHold);
    call.emit("disconnect");
    await until(gone(REMOTE));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "hold:true",
        "hold:false",
        "notify:warning",
        "hold:false",
    ]);
});

test("a call is transferred to a colleague picked in the panel", async () => {
    mockPhone();
    onRpc("res.users", "voiceml_phone_colleagues", ({args}) => {
        expect.step(`colleagues:${args[0]}`);
        return args[0]
            ? [{id: 5, name: "Ada", status: "available"}]
            : [
                  {id: 5, name: "Ada", status: "available"},
                  {id: 6, name: "Bea", status: "dnd"},
              ];
    });
    onRpc("voiceml.call", "action_browser_transfer", ({args}) => {
        expect.step(`transfer:${args.join(",")}`);
        return true;
    });
    const phone = await mountRegistered();
    patchWithCleanup(phone.notification, {add: () => null});
    // Only while there is a call to transfer
    expect(`${MENU} button[title='Transfer to a colleague']`).toHaveCount(0);
    await activeCall(phone);
    await contains(`${MENU} button[title='Transfer to a colleague']`).click();
    await waitFor(`${MENU} .o_voiceml_colleagues li:contains(Bea)`);
    // A colleague who cannot take a call shows why, and cannot be chosen
    expect(`${MENU} .o_voiceml_colleagues li:contains(Bea) .badge`).toHaveText(
        "Do not disturb"
    );
    expect(`${MENU} .o_voiceml_colleagues li:contains(Bea) button`).toHaveAttribute(
        "disabled"
    );
    // Editing the field submits the search
    await contains("input[aria-label='Find a colleague']").edit("ad");
    await until(() => phone.state.colleagues.length === 1);
    await contains(`${MENU} button[title='Transfer to this colleague']`).click();
    await until(gone(`${MENU} .o_voiceml_colleagues`));
    expect(phone.state.phase).toBe("ending");
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "colleagues:",
        "colleagues:ad",
        `transfer:false,${LEG},false,5`,
    ]);
});

const ADA = {id: 5, name: "Ada", status: "available", presence: "online"};
const BEA = {id: 6, name: "Bea", status: "dnd", presence: "offline"};

test("colleagues are found by name, called, and kept as favourites", async () => {
    mockPhone();
    onRpc("res.partner", "search_read", () => []);
    onRpc("res.users", "voiceml_phone_colleagues", ({args}) => {
        expect.step(`colleagues:${args[0]}:${args[1] || ""}`);
        return [ADA, BEA];
    });
    const phone = await mountRegistered();
    const field = `${MENU} input[aria-label='Name or number to call']`;
    await contains(field).edit("a", {confirm: false});
    await waitFor(`${MENU} .o_voiceml_colleague_matches li:contains(Ada)`);
    expect(
        `${MENU} .o_voiceml_colleague_matches li:contains(Ada) .text-success`
    ).toHaveCount(1);
    expect(`${MENU} .o_voiceml_colleague_matches li:contains(Bea) .badge`).toHaveText(
        "Do not disturb"
    );
    expect(
        `${MENU} .o_voiceml_colleague_matches li:contains(Bea) button[title='Call this colleague']`
    ).toHaveAttribute("disabled");
    await contains(
        `${MENU} .o_voiceml_colleague_matches li:contains(Ada) button[title='Toggle favorite']`
    ).click();
    expect(phone.state.favorites).toEqual(["user:5"]);
    await contains(
        `${MENU} .o_voiceml_colleague_matches li:contains(Ada) button[title='Call this colleague']`
    ).click();
    await waitFor(`${REMOTE}:contains(Ada)`);
    expect(phone.session.customParameters).toEqual({To: "colleague", Ticket: TICKET});
    expect(`${REMOTE}:contains(Colleague)`).toHaveCount(1);
    // The colleague's photo (the test runner shows a blank image instead)
    expect(`${MENU} .o_voiceml_caller img`).toHaveCount(1);
    expect(phone.callerAvatar).toBe("/web/image/res.users/5/avatar_128");
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    // The favourite is the person, called from the Favorites tab
    await contains(`${MENU} button[data-tab='favorites']`).click();
    await waitFor(`${MENU} .o_voiceml_favorites button:contains(Ada)`);
    await contains(
        `${MENU} .o_voiceml_favorites button[title='Call this colleague']`
    ).click();
    await waitFor(REMOTE);
    expect.verifySteps([
        "colleagues:a:",
        "ticket for colleague:5",
        `connect:${TICKET}`,
        "colleagues::5",
        "ticket for colleague:5",
        `connect:${TICKET}`,
    ]);
});

test("an unassigned extension is found by number and called", async () => {
    mockPhone();
    onRpc("res.partner", "search_read", () => []);
    onRpc("res.users", "voiceml_phone_colleagues", () => []);
    onRpc("voiceml.sip.credential", "voiceml_phone_extensions", ({args}) => {
        expect.step(`extensions:${args[0]}`);
        return [
            {
                id: 91,
                extensionId: 91,
                key: "extension:91",
                name: "101",
                username: "101",
                domain: "sip.example.com",
                status: "available",
            },
        ];
    });
    const phone = await mountRegistered();
    const field = `${MENU} input[aria-label='Name or number to call']`;
    await contains(field).edit("101", {confirm: false});
    await waitFor(`${MENU} .o_voiceml_colleague_matches li:contains(101)`);
    await contains(
        `${MENU} .o_voiceml_colleague_matches button[data-extension-id='91']`
    ).click();
    await waitFor(REMOTE);
    expect(phone.session.customParameters).toEqual({
        To: "extension",
        Ticket: TICKET,
    });
    expect.verifySteps([
        "extensions:101",
        "ticket for extension:91",
        `connect:${TICKET}`,
    ]);
});

test("a call from a colleague's browser names the colleague", async () => {
    mockPhone();
    onRpc("res.users", "voiceml_phone_identify", ({args}) => {
        expect.step(`identify:${args[0]}`);
        return {id: 5, name: "Ada"};
    });
    const phone = await mountRegistered();
    const identity = "client:odoo_0123456789abcdef_1_5";
    created[0].emit("incoming", new FakeCall({From: identity, CallSid: LEG}));
    await waitFor(`${REMOTE}:contains(Ada)`);
    // The colleague's photo (the test runner shows a blank image instead)
    expect(`${MENU} .o_voiceml_caller img`).toHaveCount(1);
    expect(phone.callerAvatar).toBe("/web/image/res.users/5/avatar_128");
    expect(`${MENU} button[title='Create contact']`).toHaveCount(0);
    expect.verifySteps([`identify:${identity}`]);
});

test("do not disturb is switched on for an hour, and off", async () => {
    mockPhone();
    const inAnHour = luxon.DateTime.utc()
        .plus({hours: 1})
        .toFormat("yyyy-MM-dd HH:mm:ss");
    onRpc("res.users", "voiceml_phone_dnd", ({args}) => {
        expect.step(`dnd:${args[0]}`);
        return args[0] ? inAnHour : false;
    });
    await mountRegistered();
    const button = `${MENU} button[title='Do not disturb for an hour']`;
    await contains(button).click();
    await waitFor(`${MENU} .o_voiceml_dnd`);
    await contains(button).click();
    await until(gone(`${MENU} .o_voiceml_dnd`));
    expect.verifySteps(["dnd:60", "dnd:false"]);
});

test("a colleague in recent calls is called back as the colleague", async () => {
    mockPhone();
    onRpc("res.users", "voiceml_phone_recent", () => [
        {
            id: 4,
            direction: "inbound",
            number: "",
            name: "Ada",
            partner_id: false,
            colleague_id: 5,
            outcome: "missed",
            duration: 0,
            date: luxon.DateTime.utc().toFormat("yyyy-MM-dd HH:mm:ss"),
        },
    ]);
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='recent']`).click();
    await contains(
        `${MENU} .o_voiceml_recent_line button[title='Toggle favorite']`
    ).click();
    expect(phone.state.favorites).toEqual(["user:5"]);
    await contains(`${MENU} .o_voiceml_recent_line button[title='Call back']`).click();
    await waitFor(REMOTE);
    expect.verifySteps(["ticket for colleague:5", `connect:${TICKET}`]);
});

const DEVICES = [
    {kind: "audioinput", deviceId: "mic-1", label: "Desk microphone"},
    {kind: "audioinput", deviceId: "mic-2", label: "Headset"},
    {kind: "audiooutput", deviceId: "spk-1", label: "Speakers"},
    {kind: "audiooutput", deviceId: "spk-2", label: "Headset"},
];

function mockMediaDevices({named = true, allowed = true} = {}) {
    const devices = named ? DEVICES : DEVICES.map((d) => ({...d, label: ""}));
    const state = {named};
    patchWithCleanup(browser.navigator, {
        mediaDevices: {
            enumerateDevices: async () => (state.named ? DEVICES : devices),
            getUserMedia: async () => {
                expect.step("getUserMedia");
                if (!allowed) {
                    throw new Error("NotAllowedError");
                }
                state.named = true;
                return {getTracks: () => [{stop: () => expect.step("track stopped")}]};
            },
        },
    });
}

test("the microphone, speaker and ringtone are chosen and kept for the next device", async () => {
    patchWithCleanup(audioBehavior, {outputs: true});
    mockPhone();
    mockMediaDevices();
    const phone = await mountRegistered();
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await waitFor(
        `${MENU} .o_voiceml_audio select#o_voiceml_input option:contains(Headset)`
    );
    await contains(`${MENU} select#o_voiceml_input`).select("mic-2");
    await contains(`${MENU} select#o_voiceml_speaker`).select("spk-2");
    await contains(`${MENU} select#o_voiceml_ringtone`).select("spk-2");
    // A device made later, after a reconnect, starts with the same choices
    await contains(`${MENU} button[title='Sign the phone in again']`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    await until(() => created.length === 2);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(phone.state.status).toBe("registered");
    expect.verifySteps([
        "microphone:mic-2",
        "speaker:spk-2",
        "ringtone:spk-2",
        "registration",
        "microphone:mic-2",
        "speaker:spk-2",
        "ringtone:spk-2",
    ]);
});

test("a browser that cannot choose a speaker says so, and still tests the sound", async () => {
    mockPhone();
    mockMediaDevices();
    await mountRegistered();
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await waitFor(`${MENU} .o_voiceml_audio:contains(default speaker)`);
    expect(`${MENU} select#o_voiceml_speaker`).toHaveCount(0);
    await contains(`${MENU} select#o_voiceml_input`).select("");
    expect.verifySteps(["microphone:default"]);
});

test("unnamed devices are named once the microphone is allowed", async () => {
    mockPhone();
    mockMediaDevices({named: false});
    await mountRegistered();
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await contains(
        `${MENU} .o_voiceml_audio button:contains(Allow the microphone)`
    ).click();
    await waitFor(`${MENU} select#o_voiceml_input option:contains(Desk microphone)`);
    expect(
        `${MENU} .o_voiceml_audio button:contains(Allow the microphone)`
    ).toHaveCount(0);
    expect.verifySteps(["getUserMedia", "track stopped"]);
});

test("a microphone the browser refuses is reported by the test", async () => {
    mockPhone();
    mockMediaDevices({allowed: false});
    await mountRegistered();
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await contains(`${MENU} button[title='Test the microphone']`).click();
    await waitFor(`${MENU} .o_voiceml_audio_result:contains(microphone)`);
    expect.verifySteps(["getUserMedia"]);
});

test("reconnect waits for the call to end, and an unplugged device is reported", async () => {
    mockPhone();
    mockMediaDevices();
    const phone = await mountRegistered();
    const messages = [];
    patchWithCleanup(phone.notification, {
        add: (message) => messages.push(String(message)),
    });
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await activeCall(phone);
    expect(`${MENU} button[title='Sign the phone in again']`).toHaveAttribute(
        "disabled"
    );
    created[0].audio.emit("deviceChange", [DEVICES[1]]);
    await until(() => messages.length === 1);
    expect(messages[0]).toInclude("disconnected");
    created[0].audio.emit("deviceChange", []);
    expect(messages).toHaveLength(1);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

test("the record button starts and stops a recording; a company's recording cannot be stopped", async () => {
    mockPhone({recording: "choice"});
    let recording = false;
    onRpc("voiceml.call", "action_browser_recording", ({args}) => {
        expect.step(`state:${args[0]}`);
        return {policy: "choice", recording, automatic: false, can_record: true};
    });
    onRpc("voiceml.call", "action_browser_record", ({args}) => {
        expect.step(`record:${args[1]}`);
        recording = args[1];
        return {policy: "choice", recording, automatic: false, can_record: true};
    });
    const phone = await mountRegistered();
    let call = await activeCall(phone);
    await waitFor(`${MENU} button[title='Record']:enabled`);
    await contains(`${MENU} button[title='Record']`).click();
    await waitFor(`${MENU} button[title='Stop recording']:contains(REC)`);
    await contains(`${MENU} button[title='Stop recording']`).click();
    await waitFor(`${MENU} button[title='Record']`);
    call.emit("disconnect");
    await until(gone(REMOTE));
    // The company records this call: the button only shows it
    onRpc("voiceml.call", "action_browser_recording", () => ({
        policy: "always",
        recording: true,
        automatic: true,
        can_record: false,
    }));
    call = await activeCall(phone);
    await waitFor(`${MENU} button[title='Recorded by the company']:disabled`);
    expect(`${MENU} button[title='Stop recording']`).toHaveCount(0);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `state:${LEG}`,
        "record:true",
        "record:false",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
    ]);
});

test("a company that does not record shows no record button", async () => {
    mockPhone();
    const phone = await mountRegistered();
    await activeCall(phone);
    expect(`${MENU} button[title='Record']`).toHaveCount(0);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

/** A call whose SDK holds it in the call, as the VoiceML RTC SDK does. */
function holdable(call, name) {
    call.hold = async (onHold) => expect.step(`${name} hold:${onHold}`);
    return call;
}

test("VoiceML: a second call is answered, the lines switched, and either one ended", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const first = holdable(await activeCall(phone), "first");
    phone.state.canHoldInCall = true;
    const second = holdable(
        new FakeCall({From: CALLER, CallSid: `CA${"2".repeat(32)}`}),
        "second"
    );
    created[0].emit("incoming", second);
    await waitFor(`${MENU} .o_voiceml_waiting:contains(${CALLER})`);
    // A third is left to other tabs and the user's phone
    created[0].emit("incoming", new FakeCall({From: "+15005550199"}));
    await contains(
        `${MENU} button[title='Hold this call and answer the other']`
    ).click();
    await waitFor(`${MENU} .o_voiceml_other_line:contains(${DESTINATION})`);
    expect(phone.session).toBe(second);
    expect(phone.state.remote).toBe(CALLER);
    expect(`${MENU} .o_voiceml_waiting`).toHaveCount(0);
    await contains(
        `${MENU} button[title='Hold this call and go back to the other']`
    ).click();
    await waitFor(`${MENU} .o_voiceml_other_line:contains(${CALLER})`);
    expect(phone.session).toBe(first);
    expect(phone.state.onHold).toBe(false);
    await contains(`${MENU} button[title='End the other call']`).click();
    second.emit("disconnect");
    await until(gone(`${MENU} .o_voiceml_other_line`));
    expect(phone.session).toBe(first);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "ignore",
        "first hold:true",
        "accept",
        "second hold:true",
        "first hold:false",
        "disconnect",
    ]);
});

test("VoiceML: hold and dial, then the line on screen ends and the other comes back", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const first = holdable(await activeCall(phone), "first");
    phone.state.canHoldInCall = true;
    await contains(`${MENU} button[title='Hold and dial another call']`).click();
    await waitFor(`${MENU} .o_voiceml_other_line`);
    expect(phone.session).toBe(null);
    const second = await activeCall(phone);
    expect(phone.session).toBe(second);
    second.emit("disconnect");
    await until(gone(`${MENU} .o_voiceml_other_line`));
    expect(phone.session).toBe(first);
    expect(phone.state.onHold).toBe(true);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "first hold:true",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
    ]);
});

test("Reconnect is disabled for an SDK call held beside the keypad", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const device = phone.device;
    const first = holdable(await activeCall(phone), "first");
    phone.state.canHoldInCall = true;
    await phone.holdAndDial();
    await waitFor(`${MENU} .o_voiceml_other_line`);
    expect(phone.session).toBe(null);
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    const reconnect = `${MENU} button[title='Sign the phone in again']`;
    await waitFor(reconnect);
    expect(reconnect).toHaveAttribute("disabled");
    phone.reconnect();
    expect(phone.device).toBe(device);
    expect(phone.other.call).toBe(first);
    expect(device.destroyed).not.toBe(true);
    first.emit("disconnect");
    await until(enabled(reconnect));
    await contains(reconnect).click();
    await until(() => phone.state.status === "registered" && phone.device !== device);
    expect(device.destroyed).toBe(true);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "first hold:true",
        "registration",
    ]);
});

test("Twilio: hold and answer sends the first party to the hold queue", async () => {
    mockPhone();
    onRpc("voiceml.call", "action_browser_hold", ({args}) => {
        expect.step(`hold:${args[0]}`);
        return {id: 7, remote: DESTINATION};
    });
    const phone = await mountRegistered();
    const first = await activeCall(phone);
    const second = new FakeCall({From: CALLER, CallSid: `CA${"2".repeat(32)}`});
    created[0].emit("incoming", second);
    await contains(
        `${MENU} button[title='Hold this call and answer the other']`
    ).click();
    await waitFor(`${MENU} .o_voiceml_held:contains(${DESTINATION})`);
    expect(phone.session).toBe(second);
    expect(phone.state.phase).toBe("active");
    expect(first).not.toBe(phone.session);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `hold:${LEG}`,
        "disconnect",
        "accept",
    ]);
});

test("a waiting call can be declined, and goes when its caller hangs up", async () => {
    mockPhone();
    const phone = await mountRegistered();
    await activeCall(phone);
    let waiting = new FakeCall({From: CALLER});
    created[0].emit("incoming", waiting);
    await contains(`${MENU} button[title='Decline the other call']`).click();
    await until(gone(`${MENU} .o_voiceml_waiting`));
    waiting = new FakeCall({From: CALLER});
    created[0].emit("incoming", waiting);
    await waitFor(`${MENU} .o_voiceml_waiting`);
    waiting.emit("cancel");
    await until(gone(`${MENU} .o_voiceml_waiting`));
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`, "reject"]);
});

test("a waiting call opens the panel, and a refused switch leaves both lines as they were", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const first = holdable(await activeCall(phone), "first");
    phone.state.open = false;
    const second = holdable(
        new FakeCall({From: CALLER, CallSid: `CA${"2".repeat(32)}`}),
        "second"
    );
    created[0].emit("incoming", second);
    await waitFor(`${MENU} .o_voiceml_waiting`);
    expect(phone.state.open).toBe(true);
    await contains(
        `${MENU} button[title='Hold this call and answer the other']`
    ).click();
    await waitFor(`${MENU} .o_voiceml_other_line`);
    first.hold = async (onHold) => {
        expect.step(`first hold:${onHold}`);
        throw new Error("491 Request Pending");
    };
    await contains(
        `${MENU} button[title='Hold this call and go back to the other']`
    ).click();
    await until(() => !phone.state.pending);
    expect(phone.session).toBe(second);
    expect(phone.state.onHold).toBe(false);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "first hold:true",
        "accept",
        "second hold:true",
        "first hold:false",
        "second hold:false",
    ]);
});

// Attended transfer: consult first, then transfer or come back

const CONSULTED = `CA${"3".repeat(32)}`;
const JOIN = `${MENU} button[title='Transfer the call on hold to this call']`;

/** The consultation the panel placed, answered by the other party. */
async function consulted(phone, first) {
    await until(() => Boolean(phone.session) && phone.session !== first);
    const call = phone.session;
    call.answered(CONSULTED);
    await until(() => phone.canControl);
    return call;
}

test("VoiceML: consult a number, then transfer the call on hold to it", async () => {
    mockPhone();
    onRpc("voiceml.call", "action_browser_join", ({args}) => {
        expect.step(`join:${args.join(",")}`);
        return true;
    });
    const phone = await mountRegistered();
    mockNotifications(phone);
    const first = holdable(await activeCall(phone), "first");
    phone.state.canHoldInCall = true;
    expect(JOIN).toHaveCount(0);
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(`${MENU} button[title='Consult first, then transfer']`).click();
    const consult = await consulted(phone, first);
    await waitFor(`${MENU} .o_voiceml_other_line:contains(${DESTINATION})`);
    // The second line is taken: no second consultation
    expect(`${MENU} button[title='Consult first, then transfer']`).toHaveCount(0);
    await contains(JOIN).click();
    await until(gone(`${MENU} .o_voiceml_other_line`));
    expect(phone.state.phase).toBe("ending");
    consult.emit("disconnect");
    await until(gone(REMOTE));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "first hold:true",
        `ticket:${CALLER}:false`,
        `connect:${TICKET}`,
        `join:${CONSULTED},${LEG},false`,
        "notify:info",
        "disconnect",
    ]);
});

test("VoiceML: hanging up a consultation brings the caller back off hold", async () => {
    mockPhone();
    onRpc("res.users", "voiceml_phone_colleagues", () => [ADA]);
    const phone = await mountRegistered();
    const first = holdable(await activeCall(phone), "first");
    phone.state.canHoldInCall = true;
    await contains(`${MENU} button[title='Transfer to a colleague']`).click();
    await contains(`${MENU} button[title='Consult this colleague first']`).click();
    const consult = await consulted(phone, first);
    expect(phone.state.callerName).toBe("Ada");
    await contains(`${MENU} button[title='Hang up']`).click();
    consult.emit("disconnect");
    await until(() => phone.session === first && phone.state.onHold === false);
    await animationFrame();
    expect(`${MENU} .o_voiceml_other_line`).toHaveCount(0);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "first hold:true",
        "ticket for colleague:5",
        `connect:${TICKET}`,
        "disconnect",
        "first hold:false",
    ]);
});

test("Twilio: a transfer the caller cannot follow resumes them from the queue", async () => {
    mockPhone();
    onRpc("voiceml.call", "action_browser_hold", ({args}) => {
        expect.step(`hold:${args[0]}`);
        return {id: 7, remote: DESTINATION};
    });
    onRpc("voiceml.call", "action_browser_join", ({args}) => {
        expect.step(`join:${args.join(",")}`);
        return false;
    });
    onRpc("voiceml.call", "action_browser_resume", ({args}) => {
        expect.step(`resume:${args[0]}`);
        return {ticket: RESUME};
    });
    const phone = await mountRegistered();
    mockNotifications(phone);
    const first = await activeCall(phone);
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(`${MENU} button[title='Consult first, then transfer']`).click();
    const consult = await consulted(phone, first);
    await waitFor(`${HELD}:contains(${DESTINATION})`);
    await contains(JOIN).click();
    await until(() => !phone.state.pending);
    // The consulted party is told and leaves; the caller comes back
    consult.emit("disconnect");
    await until(() => phone.session !== consult && Boolean(phone.session));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `hold:${LEG}`,
        "disconnect",
        `ticket:${CALLER}:false`,
        `connect:${TICKET}`,
        `join:${CONSULTED},false,7`,
        "notify:warning",
        "resume:7",
        `connect:${RESUME}`,
    ]);
});

test("a consultation that cannot be placed brings the caller back", async () => {
    mockPhone();
    const phone = await mountRegistered();
    mockNotifications(phone);
    const first = holdable(await activeCall(phone), "first");
    phone.state.canHoldInCall = true;
    created[0].connect = async () => {
        throw new Error("no microphone");
    };
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(`${MENU} button[title='Consult first, then transfer']`).click();
    await until(() => phone.session === first && phone.state.onHold === false);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "first hold:true",
        `ticket:${CALLER}:false`,
        "notify:warning",
        "first hold:false",
    ]);
});

// Parking

const PARKING = `${MENU} .o_voiceml_parking`;

test("a call is parked in a free slot, and the browser leaves it", async () => {
    mockPhone({park_slots: 2});
    let parked = [
        {slot: 1, remote: CALLER, name: "Caller Co", parked_by: "Ada"},
        {slot: 2, remote: false},
    ];
    onRpc("res.users", "voiceml_phone_parked", () => parked);
    onRpc("voiceml.call", "action_browser_park", ({args}) => {
        expect.step(`park:${args.join(",")}`);
        return {slot: args[1], remote: DESTINATION};
    });
    const phone = await mountRegistered();
    mockNotifications(phone);
    await activeCall(phone);
    expect(PARKING).toHaveCount(0);
    await contains(`${MENU} button[title='Park']`).click();
    await waitFor(`${PARKING} li:contains(Caller Co)`);
    // An occupied slot cannot take the call, and is not picked up during one
    expect(`${MENU} button[title='Park the call in slot 1']`).toHaveCount(0);
    expect(`${MENU} button[title='Pick up the call in slot 1']`).toHaveCount(0);
    await contains(`${MENU} button[title='Park the call in slot 2']`).click();
    await until(gone(PARKING));
    expect(phone.state.phase).toBe("ending");
    parked = [];
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `park:${LEG},2`,
        "notify:info",
    ]);
});

test("a parked call is picked up from the Parked tab, which follows the server", async () => {
    mockPhone({park_slots: 2});
    let parked = [
        {slot: 1, remote: false},
        {slot: 2, remote: CALLER, name: "", parked_by: "Ada"},
    ];
    onRpc("res.users", "voiceml_phone_parked", () => parked);
    onRpc("voiceml.call", "action_browser_pick_up", ({args}) => {
        expect.step(`pick up:${args[0]}`);
        return {ticket: RESUME, remote: CALLER};
    });
    const phone = await mountRegistered();
    // The count shows before the tab is opened
    await waitFor(`${MENU} button[data-tab='parked'] .badge:contains(1)`);
    await contains(`${MENU} button[data-tab='parked']`).click();
    await waitFor(`${PARKING} li:contains(${CALLER})`);
    expect(`${MENU} button[title='Park the call in slot 1']`).toHaveCount(0);
    await contains(`${MENU} button[title='Pick up the call in slot 2']`).click();
    await waitFor(REMOTE);
    expect(phone.state.remote).toBe(CALLER);
    phone.session.disconnect();
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    // Another user parked a call: the bus says so, the tab shows it
    parked = [
        {slot: 1, remote: DESTINATION, name: "Called Co", parked_by: "Bea"},
        {slot: 2, remote: false},
    ];
    phone.onParkedChanged();
    await waitFor(`${PARKING} li:contains(Called Co)`);
    expect.verifySteps(["pick up:2", `connect:${RESUME}`, "disconnect"]);
});

test("a pickup the browser cannot put through frees the slot for colleagues", async () => {
    mockPhone({park_slots: 2});
    onRpc("res.users", "voiceml_phone_parked", () => [
        {slot: 1, remote: false},
        {slot: 2, remote: CALLER, name: "", parked_by: "Ada"},
    ]);
    onRpc("voiceml.call", "action_browser_pick_up", () => ({
        ticket: RESUME,
        remote: CALLER,
    }));
    onRpc("voiceml.call", "action_browser_pick_up_release", ({args}) => {
        expect.step(`release:${args[0]}:${args[1]}`);
        return true;
    });
    const phone = await mountRegistered();
    mockNotifications(phone);
    patchWithCleanup(phone.device, {
        async connect() {
            throw new Error("no microphone");
        },
    });
    await contains(`${MENU} button[data-tab='parked']`).click();
    await contains(`${MENU} button[title='Pick up the call in slot 2']`).click();
    await expect.waitForSteps(["notify:warning", `release:2:${RESUME}`]);
    expect(phone.session).toBe(null);
});

test("without parking slots the panel has no Parked tab and no Park button", async () => {
    mockPhone({park_slots: 0});
    const phone = await mountRegistered();
    expect(`${MENU} button[data-tab='parked']`).toHaveCount(0);
    await activeCall(phone);
    expect(`${MENU} button[title='Park']`).toHaveCount(0);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

// Texts: conversations in the panel

const MESSAGES = `${MENU} .o_voiceml_messages`;
const SEND = `${MENU} button[title='Send the text']`;

function mockTexts({threads = [], messages = [], onRead} = {}) {
    onRpc("res.users", "voiceml_phone_threads", () => threads);
    onRpc("res.users", "voiceml_phone_thread", ({args}) => {
        onRead?.(args[0]);
        expect.step(`thread:${args[0]}`);
        return {number: args[0], name: "Caller Co", partner_id: 1, messages};
    });
    onRpc("res.users", "voiceml_phone_text", ({args}) => {
        const attachments = (args[2] || []).map((file, index) => {
            const image = file.mimetype.startsWith("image/");
            return {
                id: 100 + index,
                name: file.name,
                mimetype: file.mimetype,
                image,
                url: image
                    ? `/web/image/${100 + index}`
                    : `/web/content/${100 + index}`,
            };
        });
        const suffix = attachments.length ? `:+${attachments.length}` : "";
        expect.step(`text:${args[0]}:${args[1]}${suffix}`);
        messages.push({
            id: messages.length + 1,
            body: args[1],
            date: "2026-12-20 10:00:00",
            inbound: false,
            author: "Me",
            attachments,
        });
        return {number: args[0], name: "Caller Co", partner_id: 1, messages};
    });
}

test("the Messages tab lists conversations, opens one, and sends a reply", async () => {
    unreadTexts.count = 2;
    mockPhone();
    mockTexts({
        threads: [
            {number: CALLER, name: "Caller Co", last: "Call me", unread: 2},
            {number: DESTINATION, name: "", last: "Thanks", unread: 0},
        ],
        messages: [
            {
                id: 1,
                body: "Call me",
                date: "2026-12-20 09:00:00",
                inbound: true,
                author: "Caller Co",
                attachments: [
                    {
                        id: 11,
                        name: "photo.jpg",
                        mimetype: "image/jpeg",
                        image: true,
                        url: "/web/image/11",
                    },
                    {
                        id: 12,
                        name: "document.pdf",
                        mimetype: "application/pdf",
                        image: false,
                        url: "/web/content/12?download=true",
                    },
                ],
            },
        ],
    });
    const phone = await mountRegistered();
    // The count shows on the icon and the tab before anything is opened
    await waitFor(`${MENU} > button .o_voiceml_unread:contains(2)`);
    expect(`${MENU} button[data-tab='messages'] .badge`).toHaveText("2");
    await contains(`${MENU} button[data-tab='messages']`).click();
    await waitFor(`${MESSAGES} .o_voiceml_thread_line:contains(Caller Co)`);
    expect(`${MESSAGES} .o_voiceml_thread_line:contains(${DESTINATION})`).toHaveCount(
        1
    );
    unreadTexts.count = 0;
    await contains(`${MESSAGES} .o_voiceml_thread_line:contains(Caller Co)`).click();
    await waitFor(`${MESSAGES} .o_voiceml_text:contains(Call me)`);
    expect(phone.state.thread.messages[0].attachments).toHaveLength(2);
    await waitFor(`${MESSAGES} .o_voiceml_attachment`);
    expect(`${MESSAGES} .o_voiceml_attachment img`).toHaveCount(1);
    expect(phone.state.thread.messages[0].attachments[0].url).toBe("/web/image/11");
    expect(`${MESSAGES} a[href='/web/content/12?download=true']`).toHaveText(
        "document.pdf"
    );
    await until(gone(`${MENU} > button .o_voiceml_unread`));
    await contains(`${MESSAGES} textarea`).edit("On my way", {confirm: false});
    await contains(SEND).click();
    await waitFor(`${MESSAGES} .o_voiceml_text:contains(On my way)`);
    expect(phone.state.draft).toBe("");
    // A text in the open conversation shows there at once
    phone.state.open = true;
    await phone.onTextReceived();
    await contains(`${MENU} button[title='All conversations']`).click();
    await waitFor(`${MESSAGES} .o_voiceml_thread_line`);
    expect.verifySteps([
        `thread:${CALLER}`,
        `text:${CALLER}:On my way`,
        `thread:${CALLER}`,
    ]);
});

test("a picture attached to a panel text is sent and shown in the thread", async () => {
    unreadTexts.count = 0;
    mockPhone();
    mockTexts();
    const phone = await mountRegistered();
    await contains(`${MENU} input`).edit("+1 216 528 5911", {confirm: false});
    await contains(`${MENU} button[title='Text this number']`).click();
    await waitFor(`${MESSAGES} textarea`);
    const file = new File([new Uint8Array([137, 80, 78, 71])], "pixel.png", {
        type: "image/png",
    });
    await phone.attachFiles({target: {files: [file], value: ""}});
    await waitFor(`${MESSAGES} .o_voiceml_pending_attachments`);
    expect(`${MESSAGES} .o_voiceml_pending_attachments`).toHaveText("pixel.png");
    expect(phone.state.attachments).toHaveLength(1);
    await contains(SEND).click();
    await waitFor(`${MESSAGES} .o_voiceml_thread .o_voiceml_attachment`);
    expect(`${MESSAGES} .o_voiceml_attachment img`).toHaveCount(1);
    expect(`${MESSAGES} .o_voiceml_attachment img`).toHaveAttribute("alt", "pixel.png");
    expect(phone.state.attachments).toHaveLength(0);
    expect(phone.state.thread.messages[0].attachments[0].url).toBe("/web/image/100");
    expect.verifySteps([`thread:${CALLER}`, `text:${CALLER}::+1`]);
});

function textFile(name) {
    return new File([new Uint8Array([137, 80, 78, 71])], name, {type: "image/png"});
}

test("an older SMS load cannot replace the selected conversation", async () => {
    mockPhone();
    const replies = new Map();
    onRpc("res.users", "voiceml_phone_thread", ({args: [number]}) => {
        return new Promise((resolve) => {
            replies.set(number, () => resolve({number, name: number, messages: []}));
        });
    });
    const phone = await mountRegistered();
    const first = phone.openThread(CALLER);
    const second = phone.openThread(DESTINATION);
    await until(() => replies.size === 2);
    replies.get(DESTINATION)();
    await second;
    replies.get(CALLER)();
    await first;
    expect(phone.state.thread.number).toBe(DESTINATION);
    await waitFor(`${MESSAGES} textarea`);
    expect(`${MESSAGES}:contains(${DESTINATION})`).toHaveCount(1);
});

test("a file read in another SMS conversation is discarded", async () => {
    mockPhone();
    mockTexts();
    const phone = await mountRegistered();
    await phone.openThread(CALLER);
    const bytes = Promise.withResolvers();
    const reading = phone.attachFiles({
        target: {files: [{name: "old.png", arrayBuffer: () => bytes.promise}]},
    });
    await phone.openThread(DESTINATION);
    await phone.attachFiles({target: {files: [textFile("new.png")]}});
    bytes.resolve(new Uint8Array([137, 80, 78, 71]).buffer);
    await reading;
    expect(phone.state.attachments.map(({name}) => name)).toEqual(["new.png"]);
    expect.verifySteps([`thread:${CALLER}`, `thread:${DESTINATION}`]);
});

for (const delivered of [true, false]) {
    test(`new SMS edits survive a ${delivered ? "successful" : "failed"} pending send`, async () => {
        mockPhone();
        mockTexts();
        const phone = await mountRegistered();
        mockNotifications(phone);
        await phone.openThread(CALLER);
        const result = Promise.withResolvers();
        patchWithCleanup(phone.orm, {
            call(model, method, args) {
                if (method === "voiceml_phone_text") {
                    expect(args[0]).toBe(CALLER);
                    expect(args[1]).toBe("Original draft");
                    expect(args[2].map(({name}) => name)).toEqual(["original.png"]);
                    return result.promise;
                }
                return super.call(...arguments);
            },
        });
        phone.state.draft = " Original draft ";
        await phone.attachFiles({target: {files: [textFile("original.png")]}});
        const pending = phone.sendText();
        phone.state.draft = "A newer draft";
        await phone.attachFiles({target: {files: [textFile("new.png")]}});
        if (delivered) {
            result.resolve({number: CALLER, name: "Caller Co", messages: []});
        } else {
            result.reject(new Error("not delivered"));
        }
        await pending;
        expect(phone.state.draft).toBe("A newer draft");
        expect(phone.state.attachments.map(({name}) => name)).toEqual(
            delivered ? ["new.png"] : ["original.png", "new.png"]
        );
        expect(phone.state.sending).toBe(false);
        expect.verifySteps(
            delivered ? [`thread:${CALLER}`] : [`thread:${CALLER}`, "notify:warning"]
        );
    });
}

test("a previous SMS send cannot change the new conversation's composer", async () => {
    mockPhone();
    mockTexts();
    const phone = await mountRegistered();
    const results = new Map();
    patchWithCleanup(phone.orm, {
        call(model, method, args) {
            if (method === "voiceml_phone_text") {
                return new Promise((resolve) => results.set(args[0], resolve));
            }
            return super.call(...arguments);
        },
    });
    await phone.openThread(CALLER);
    phone.state.draft = "First";
    const first = phone.sendText();
    await phone.openThread(DESTINATION);
    phone.state.draft = "Second";
    const second = phone.sendText();
    results.get(CALLER)({number: CALLER, name: "Caller Co", messages: []});
    await first;
    expect(phone.state.thread.number).toBe(DESTINATION);
    expect(phone.state.draft).toBe("Second");
    expect(phone.state.sending).toBe(true);
    results.get(DESTINATION)({
        number: DESTINATION,
        name: "Second contact",
        messages: [],
    });
    await second;
    expect(phone.state.draft).toBe("");
    expect.verifySteps([`thread:${CALLER}`, `thread:${DESTINATION}`]);
});

test("a number typed in the dial field is texted, and a new text is announced", async () => {
    unreadTexts.count = 0;
    mockPhone();
    mockTexts();
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    await contains(`${MENU} input`).edit("+1 216 528 5911", {confirm: false});
    await contains(`${MENU} button[title='Text this number']`).click();
    await waitFor(`${MESSAGES} textarea`);
    expect(phone.state.tab).toBe("messages");
    expect(`${MESSAGES}:contains(No texts yet.)`).toHaveCount(1);
    // A text from another number: counted and announced, the open one reloaded
    unreadTexts.count = 1;
    await phone.onTextReceived();
    await waitFor(`${MENU} > button .o_voiceml_unread:contains(1)`);
    expect(notifications.shown).toBe(1);
    // A text the user may not read changes no count, and says nothing
    await phone.onTextReceived();
    expect(notifications.shown).toBe(1);
    expect.verifySteps([
        `thread:${CALLER}`,
        `thread:${CALLER}`,
        "notify:info",
        `thread:${CALLER}`,
    ]);
});

test("the caller is texted during a call, and the conversation stays after it", async () => {
    unreadTexts.count = 0;
    mockPhone();
    mockTexts();
    const phone = await mountRegistered();
    const call = await activeCall(phone);
    await contains(`${MENU} button[title='Text the caller']`).click();
    await waitFor(`${MESSAGES} textarea`);
    expect(phone.state.messagesOpen).toBe(true);
    call.emit("disconnect");
    await until(gone(REMOTE));
    expect(phone.state.tab).toBe("messages");
    expect(`${MESSAGES} textarea`).toHaveCount(1);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `thread:${DESTINATION}`,
    ]);
});

// The number card and call activities

const CARD = `${MENU} .o_voiceml_card`;

test("the number card shows the caller's history and records, and logs a call", async () => {
    mockPhone();
    onRpc("res.users", "voiceml_phone_card", ({args}) => {
        expect.step(`card:${args[0]}`);
        return {
            number: args[0],
            partner_id: 3,
            name: "Called Co",
            email: "called@example.com",
            shared: false,
            history: [
                {
                    kind: "text",
                    id: 9,
                    date: "2026-12-20 10:00:00",
                    direction: "inbound",
                    text: "Call me",
                },
                {
                    kind: "call",
                    id: 4,
                    date: "2026-12-19 10:00:00",
                    direction: "outbound",
                    outcome: "answered",
                },
            ],
            related: [
                {
                    model: "crm.lead",
                    label: "Lead",
                    count: 2,
                    ids: [1, 2],
                    domain: [],
                    field: "partner_id",
                    can_create: true,
                },
                {
                    model: "sale.order",
                    label: "Sales Order",
                    count: 0,
                    ids: [],
                    domain: [],
                    field: "partner_id",
                    can_create: false,
                },
            ],
        };
    });
    onRpc("res.users", "voiceml_phone_log_call", ({args}) => {
        expect.step(`log:${args.join(":")}`);
        return 3;
    });
    const phone = await mountRegistered();
    mockNotifications(phone);
    await activeCall(phone);
    await contains(`${MENU} .o_voiceml_caller button[title='Number card']`).click();
    await waitFor(`${CARD}:contains(Called Co)`);
    expect(`${CARD} .o_voiceml_card_history li`).toHaveCount(2);
    expect(`${CARD} .o_voiceml_card_history li:contains(Answered)`).toHaveCount(1);
    expect(`${CARD} button[title='Open Lead'] .badge`).toHaveText("2");
    expect(`${CARD} button[title='Open Sales Order']`).toHaveAttribute("disabled");
    expect(`${CARD} button[title='Create Lead']`).toHaveCount(1);
    expect(`${CARD} button[title='Create Sales Order']`).toHaveCount(0);
    // During a call the card does not call
    expect(`${CARD} button[title='Call this number']`).toHaveCount(0);
    await contains(`${CARD} button[title='Log a call']`).click();
    await contains(`${CARD} input[aria-label='Minutes']`).edit("4", {confirm: false});
    await contains(`${CARD} textarea[aria-label='Note']`).edit("Quote sent", {
        confirm: false,
    });
    await contains(`${CARD} button[title='Save the call']`).click();
    await until(gone(`${CARD} .o_voiceml_log_call`));
    await contains(`${CARD} button[title='Close the number card']`).click();
    await until(gone(CARD));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `card:${DESTINATION}`,
        `log:${DESTINATION}:outbound:answered:4:Quote sent`,
        "notify:info",
        `card:${DESTINATION}`,
    ]);
});

test("call activities are filtered, called, rescheduled and marked done", async () => {
    mockPhone();
    let activities = [
        {
            id: 1,
            summary: "Call back",
            note: "",
            date: "2026-12-18",
            state: "overdue",
            res_model: "crm.lead",
            res_id: 7,
            res_name: "Big deal",
            number: CALLER,
        },
        {
            id: 2,
            summary: "Check in",
            note: "",
            date: "2026-12-20",
            state: "today",
            res_model: "res.partner",
            res_id: 3,
            res_name: "Called Co",
            number: DESTINATION,
        },
        {
            id: 3,
            summary: "Later",
            note: "",
            date: "2026-12-30",
            state: "planned",
            res_model: "res.partner",
            res_id: 3,
            res_name: "Called Co",
            number: "",
        },
    ];
    onRpc("res.users", "voiceml_phone_activities", () => activities);
    onRpc("res.users", "voiceml_phone_activity_done", ({args}) => {
        expect.step(`done:${args.join(":")}`);
        activities = activities.filter((activity) => activity.id !== args[0]);
        return true;
    });
    onRpc("res.users", "voiceml_phone_activity_reschedule", ({args}) => {
        expect.step(`reschedule:${args.join(":")}`);
        return true;
    });
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='activities']`).click();
    await waitFor(`${MENU} .o_voiceml_activity:contains(Check in)`);
    expect(`${MENU} .o_voiceml_activity`).toHaveCount(1);
    expect(`${MENU} .o_voiceml_activities button:contains(Overdue) .badge`).toHaveText(
        "1"
    );
    // The upcoming one has no number to call
    await contains(`${MENU} .o_voiceml_activities button:contains(Upcoming)`).click();
    await waitFor(`${MENU} .o_voiceml_activity:contains(Later)`);
    expect(`${MENU} .o_voiceml_activity button[title='Call']`).toHaveAttribute(
        "disabled"
    );
    await contains(`${MENU} .o_voiceml_activity button[title='Reschedule']`).click();
    // The date field starts at the activity's date, and is sent as it is
    await contains(`${MENU} button[title='Save the date']`).click();
    await until(gone(`${MENU} .o_voiceml_activity_reschedule`));
    await contains(`${MENU} .o_voiceml_activities button:contains(Overdue)`).click();
    await waitFor(`${MENU} .o_voiceml_activity:contains(Call back)`);
    await contains(`${MENU} .o_voiceml_activity button[title='Mark as done']`).click();
    await contains(`${MENU} textarea[aria-label='Result']`).edit("Reached", {
        confirm: false,
    });
    await contains(`${MENU} .o_voiceml_activity_done input[type='checkbox']`).click();
    await contains(`${MENU} .o_voiceml_activity_done button[title='Done']`).click();
    await until(gone(`${MENU} .o_voiceml_activity_done`));
    expect(`${MENU} .o_voiceml_activity`).toHaveCount(0);
    // Calling from a lead's activity makes the lead the call's record
    activities = [
        {
            ...activities[0],
            id: 4,
            state: "today",
            res_model: "crm.lead",
            res_id: 7,
            number: CALLER,
        },
    ];
    await contains(`${MENU} button[data-tab='keypad']`).click();
    await contains(`${MENU} button[data-tab='activities']`).click();
    await waitFor(`${MENU} .o_voiceml_activity`);
    await contains(`${MENU} .o_voiceml_activity button[title='Call']`).click();
    await waitFor(REMOTE);
    expect(phone.state.remote).toBe(DESTINATION);
    expect.verifySteps([
        "reschedule:3:2026-12-30",
        "done:1:Reached:true:false",
        `ticket:${CALLER}:crm.lead`,
        `connect:${TICKET}`,
    ]);
});

// Calls from the user's own phone

const CALL_FROM = `${MENU} button[title='Place calls from your phone']`;

test("calls go from the user's phone when chosen, and the choice is remembered", async () => {
    mockPhone({own_phone: true});
    const phone = await mountRegistered();
    expect(phone.callsFromPhone).toBe(false);
    await contains(CALL_FROM).click();
    await waitFor(`${MENU} .o_voiceml_calls_from`);
    expect(
        JSON.parse(browser.localStorage.getItem(phone.preferencesKey)).callFrom
    ).toBe("phone");
    // The keypad's call rings the user's phone first
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(`${MENU} button[title='Dial']`).click();
    await until(() => phone.state.entry === "");
    expect(phone.session).toBe(null);
    // A Call button on a form is left to its own callback
    const request = {number: CALLER, origin: false, handled: false};
    phone.env.bus.trigger("voiceml:dial", request);
    expect(request.handled).toBe(false);
    // A lead's call keeps its lead
    await phone.dial(CALLER, 7);
    // A colleague is still called from the browser
    await phone.callColleague(5);
    await waitFor(REMOTE);
    expect.verifySteps([
        `callback:${CALLER}:false`,
        `callback:${CALLER}:7`,
        "ticket for colleague:5",
        `connect:${TICKET}`,
    ]);
    // A consultation beside it is a browser call too, not a callback
    holdable(phone.session, "colleague");
    phone.state.canHoldInCall = true;
    phone.session.answered();
    await until(() => phone.canConsult);
    await phone.consultWith({number: DESTINATION});
    await until(() => Boolean(phone.other) && Boolean(phone.session));
    expect.verifySteps([
        "colleague hold:true",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
    ]);
    phone.session.emit("disconnect");
    await until(() => phone.state.onHold === false);
    expect.verifySteps(["colleague hold:false"]);
    // Back to the browser
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    await contains(CALL_FROM).click();
    await until(gone(`${MENU} .o_voiceml_calls_from`));
    expect(phone.callsFromPhone).toBe(false);
});

test("without a phone of their own the user is offered no choice", async () => {
    mockPhone();
    browser.localStorage.setItem(
        `voiceml.phone.preferences:${user.userId}`,
        JSON.stringify({callFrom: "phone"})
    );
    const phone = await mountRegistered();
    expect(CALL_FROM).toHaveCount(0);
    expect(phone.callsFromPhone).toBe(false);
    await activeCall(phone);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

// Practice mode

const PRACTICE = `${MENU} .o_voiceml_practice`;

test("practice works without a browser phone, and reaches nobody", async () => {
    mockPhone({token: false, practice: true});
    onRpc("voiceml.call", "action_browser_transfer", () => expect.step("transfer"));
    const env = await makeMockEnv();
    await env.services.voiceml_webphone.getRegistration();
    // The icon shows for practice even where the company has no phone
    await waitUntil(() => registry.category("systray").contains(SYSTRAY));
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU}:contains(not set up)`);
    await contains(`${MENU} button[title='Practice with a simulated phone']`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    expect(PRACTICE).toHaveCount(1);
    expect(`${MENU} > button .o_voiceml_practice_badge`).toHaveCount(1);
    mockNotifications(phone);
    // An outgoing practice call rings, is answered, and can be held
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(`${MENU} button[title='Dial']`).click();
    await waitFor(REMOTE);
    await until(() => phone.state.phase === "active");
    await contains(HOLD).click();
    await until(() => phone.state.onHold);
    await contains(HOLD).click();
    await until(() => !phone.state.onHold);
    // A transfer only says what would happen, and ends the practice call
    await contains(`${MENU} input`).edit(DESTINATION, {confirm: false});
    await contains(TRANSFER).click();
    await until(gone(REMOTE));
    // A practice caller rings, and is answered
    await contains(`${MENU} button[title='Simulate an incoming call']`).click();
    await contains(ANSWER).click();
    await until(() => phone.state.phase === "active");
    await contains(`${MENU} button[title='Hang up']`).click();
    await until(gone(REMOTE));
    // Leaving practice asks the server again
    await contains(`${MENU} button[title='Leave practice']`).click();
    await waitFor(`${MENU}:contains(not set up)`);
    expect(PRACTICE).toHaveCount(0);
    expect.verifySteps(["registration", "notify:info", "registration"]);
});

test("a phone in a configured company can be swapped for practice and back", async () => {
    mockPhone({practice: true});
    const phone = await mountRegistered();
    await activeCall(phone);
    const notifications = mockNotifications(phone);
    // Not during a call
    await contains(`${MENU} button[title='Practice with a simulated phone']`).click();
    expect(notifications.shown).toBe(1);
    phone.session.emit("disconnect");
    await until(gone(REMOTE));
    await contains(`${MENU} button[title='Practice with a simulated phone']`).click();
    await waitFor(PRACTICE);
    expect(created[0].destroyed).toBe(true);
    // Practice keeps the user's favourites and sends no text
    expect(phone.favoritesKey).toBe(`voiceml.phone.favorites:fake:${user.userId}`);
    phone.state.thread = {number: CALLER, name: "", messages: []};
    phone.state.draft = "Hi";
    await phone.sendText();
    expect(phone.state.draft).toBe("");
    // Practice dials without a ticket
    await contains(`${MENU} input`).edit(CALLER, {confirm: false});
    await contains(`${MENU} button[title='Dial']`).click();
    await until(() => phone.state.phase === "active");
    await contains(`${MENU} button[title='Hang up']`).click();
    await until(gone(REMOTE));
    await contains(`${MENU} button[title='Practice with a simulated phone']`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    await until(() => created.length === 2);
    await animationFrame();
    expect(PRACTICE).toHaveCount(0);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "notify:info",
        "notify:info",
        "registration",
    ]);
});

// The mini phone

const MINI = ".o_voiceml_mini";

for (const mini of [false, true]) {
    test(`a text remains unread while the ${mini ? "mini phone" : "closed panel"} hides it`, async () => {
        unreadTexts.count = 0;
        mockPhone();
        const messages = [];
        mockTexts({
            messages,
            onRead: () => {
                unreadTexts.count = 0;
            },
        });
        const phone = await mountRegistered();
        const notifications = mockNotifications(phone);
        const icon = `${MENU} > button[title='Phone']`;
        if (mini) {
            await activeCall(phone);
            await contains(`${MENU} button[title='Text the caller']`).click();
            await waitFor(`${MESSAGES} textarea`);
            await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
            await waitFor(MINI);
            expect.verifySteps([
                `ticket:${DESTINATION}:false`,
                `connect:${TICKET}`,
                `thread:${DESTINATION}`,
            ]);
        } else {
            await contains(`${MENU} input`).edit("+1 216 528 5911", {confirm: false});
            await contains(`${MENU} button[title='Text this number']`).click();
            await waitFor(`${MESSAGES} textarea`);
            await contains(icon).click();
            expect.verifySteps([`thread:${CALLER}`]);
        }
        await until(gone(MESSAGES));
        messages.push({
            id: 1,
            body: "New reply",
            date: "2026-12-20 10:00:00",
            inbound: true,
            author: "Caller Co",
        });
        unreadTexts.count = 1;
        await phone.onTextReceived();
        expect(unreadTexts.count).toBe(1);
        await waitFor(`${icon} .o_voiceml_unread:contains(1)`);
        expect(notifications.shown).toBe(1);
        expect.verifySteps(["notify:info"]);
        await contains(icon).click();
        await waitFor(`${MESSAGES} .o_voiceml_text:contains(New reply)`);
        await until(gone(`${icon} .o_voiceml_unread`));
        expect.verifySteps([`thread:${mini ? DESTINATION : CALLER}`]);
    });
}

test("the mini phone keeps the call in a corner of the page, and back", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const call = await activeCall(phone);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await waitFor(`${MINI}:contains(${DESTINATION})`);
    expect(phone.state.open).toBe(false);
    expect(`${MENU} .o_voiceml_webphone_menu`).toHaveCount(0);
    await contains(`${MINI} button[title='Mute']`).click();
    await contains(`${MINI} button[title='Keypad']`).click();
    await contains(`${MINI} .o_voiceml_keypad button:contains(5)`).click();
    expect(phone.state.tones).toBe("5");
    // Back to the panel: the call goes on
    await contains(`${MINI} button[title='Back to the panel']`).click();
    await until(gone(MINI));
    expect(phone.session).toBe(call);
    expect(phone.state.open).toBe(true);
    // Shrunk again; a call waiting rings in the mini phone, not the panel
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    const waiting = new FakeCall({From: CALLER});
    created[0].emit("incoming", waiting);
    await waitFor(`${MINI} .o_voiceml_mini_waiting:contains(${CALLER})`);
    expect(phone.state.open).toBe(false);
    await contains(`${MINI} button[title='Decline the other call']`).click();
    await until(gone(`${MINI} .o_voiceml_mini_waiting`));
    // The phone icon takes the call back to the panel
    await contains(`${MENU} > button`).click();
    await until(gone(MINI));
    expect(phone.state.open).toBe(true);
    // Shrunk again, and hung up from there
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await contains(`${MINI} button[title='Hang up']`).click();
    call.emit("disconnect");
    await until(gone(MINI));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "mute:true",
        "digits:5",
        "reject",
        "disconnect",
    ]);
});

test("a browser with Picture-in-Picture gives the mini phone its own window", async () => {
    mockPhone();
    const pipDocument = document.implementation.createHTMLDocument("pip");
    const pipWindow = {
        document: pipDocument,
        listeners: {},
        addEventListener(type, listener) {
            this.listeners[type] = listener;
        },
        close() {
            expect.step("window closed");
            this.listeners.pagehide?.();
        },
    };
    patchWithCleanup(globalThis, {
        documentPictureInPicture: {
            async requestWindow(options) {
                expect.step(`window:${options.width}x${options.height}`);
                return pipWindow;
            },
        },
    });
    const phone = await mountRegistered();
    const call = await activeCall(phone);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() => Boolean(pipDocument.querySelector(MINI)));
    expect(pipDocument.querySelector(`${MINI}.o_voiceml_mini_window`)).not.toBe(null);
    expect(pipDocument.head.querySelectorAll("style, link").length > 0).toBe(true);
    // Its buttons act on the call from the other window
    pipDocument.querySelector(`${MINI} button[title='Mute']`).click();
    await until(() => phone.state.muted === true);
    // The user closes the window: the panel shows the call again
    pipWindow.listeners.pagehide();
    await until(() => phone.state.mini === false);
    expect(phone.state.open).toBe(true);
    expect(phone.session).toBe(call);
    // And the window goes with the call
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() =>
        Boolean(pipDocument.querySelector(`${MINI}.o_voiceml_mini_window`))
    );
    call.emit("disconnect");
    await until(() => !pipDocument.querySelector(MINI));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "window:280x160",
        "mute:true",
        "window:280x160",
        "window closed",
    ]);
});

function fakePipWindow() {
    const pipDocument = document.implementation.createHTMLDocument("pip");
    return {
        document: pipDocument,
        listeners: {},
        closed: 0,
        addEventListener(type, listener) {
            this.listeners[type] = listener;
        },
        close() {
            this.closed++;
            this.listeners.pagehide?.();
        },
    };
}

test("a Picture-in-Picture window answered after the call ends is closed", async () => {
    mockPhone();
    let answer = null;
    let requested = 0;
    const pipWindow = fakePipWindow();
    patchWithCleanup(globalThis, {
        documentPictureInPicture: {
            requestWindow() {
                requested++;
                return new Promise((resolve) => {
                    answer = resolve;
                });
            },
        },
    });
    const phone = await mountRegistered();
    const call = await activeCall(phone);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() => requested === 1);
    call.emit("disconnect");
    await until(() => phone.session === null);
    answer(pipWindow);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(pipWindow.closed).toBe(1);
    expect(phone.pipWindow).toBe(null);
    expect(phone.state.mini).toBe(false);
    expect(MINI).toHaveCount(0);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

test("a Picture-in-Picture window answered after the phone is destroyed is closed", async () => {
    mockPhone();
    let answer = null;
    let requested = 0;
    const pipWindow = fakePipWindow();
    patchWithCleanup(globalThis, {
        documentPictureInPicture: {
            requestWindow() {
                requested++;
                return new Promise((resolve) => {
                    answer = resolve;
                });
            },
        },
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() => requested === 1);
    destroy(phone);
    answer(pipWindow);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(pipWindow.closed).toBe(1);
    expect(phone.state.mini).toBe(false);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

test("only the latest concurrent Picture-in-Picture request opens a window", async () => {
    mockPhone();
    const pending = [];
    patchWithCleanup(globalThis, {
        documentPictureInPicture: {
            requestWindow() {
                return new Promise((resolve) => pending.push(resolve));
            },
        },
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() => pending.length === 1);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() => pending.length === 2);
    const first = fakePipWindow();
    const second = fakePipWindow();
    pending[1](second);
    await until(() => Boolean(second.document.querySelector(MINI)));
    expect(phone.state.mini).toBe(true);
    pending[0](first);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(first.closed).toBe(1);
    expect(second.closed).toBe(0);
    expect(phone.pipWindow).toBe(second);
    expect(second.document.querySelector(MINI)).not.toBe(null);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

test("a valid Picture-in-Picture window closes when the phone is destroyed", async () => {
    mockPhone();
    const pipWindow = fakePipWindow();
    patchWithCleanup(globalThis, {
        documentPictureInPicture: {
            async requestWindow() {
                return pipWindow;
            },
        },
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    await contains(`${MENU} button[title='Shrink to a mini phone']`).click();
    await until(() => Boolean(pipWindow.document.querySelector(MINI)));
    destroy(phone);
    expect(pipWindow.closed).toBe(1);
    expect.verifySteps([`ticket:${DESTINATION}:false`, `connect:${TICKET}`]);
});

// Tabs: one holds the phone, the others follow

/**
 * Web Locks as the browser grants them: one holder, a queue, and steal. A tab
 * hears in its own time that its lock was stolen: with `moving`, only when the
 * test calls `moving.lost()`, and until then two tabs take themselves for the
 * holder.
 */
function fakeLocks(moving = null) {
    const waiting = [];
    let held = null;
    function grant() {
        if (held || !waiting.length) {
            return;
        }
        const entry = (held = waiting.shift());
        Promise.resolve(entry.callback()).then((value) => {
            if (held === entry) {
                held = null;
                entry.resolve(value);
                grant();
            }
        });
    }
    return {
        request(name, options, callback) {
            if (options.ifAvailable && held) {
                return Promise.resolve(callback(null));
            }
            return new Promise((resolve, reject) => {
                const entry = {callback: () => callback({name}), resolve, reject};
                options.signal?.addEventListener("abort", () => {
                    const index = waiting.indexOf(entry);
                    if (index >= 0) {
                        waiting.splice(index, 1);
                        reject(new DOMException("aborted", "AbortError"));
                    }
                });
                if (options.steal && held) {
                    const stolen = held;
                    held = null;
                    const lost = () =>
                        stolen.reject(new DOMException("stolen", "AbortError"));
                    if (moving) {
                        moving.lost = lost;
                    } else {
                        lost();
                    }
                }
                waiting[options.steal ? "unshift" : "push"](entry);
                grant();
            });
        },
    };
}

/**
 * Closes every tab at once, as a browser that quits: none of them inherits the
 * phone and signs in again, as one does when the others close one by one.
 */
function closeTabs(...tabs) {
    for (const tab of tabs) {
        destroy(tab);
    }
}

test("a tab that inherits the phone signs in with the server's state of now", async () => {
    created.length = 0;
    let held = false;
    onRpc("res.users", "voiceml_phone_registration", () => {
        expect.step(`registration:${held ? held.id : "none"}`);
        return {sdk: "fake", token: "tok", held};
    });
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    await until(() => second.state.elsewhere === true);
    expect.verifySteps(["registration:none"]);
    // The first tab put a caller on hold, then was closed
    held = {id: 7, remote: CALLER};
    destroy(first);
    await until(() => second.state.status === "registered");
    expect(second.state.held?.id).toBe(7);
    expect.verifySteps(["registration:7"]);
});

test("one tab holds the phone; another shows its call and controls it", async () => {
    mockPhone();
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    await until(() => second.state.elsewhere === true);
    // Only the first registered a device
    expect(created).toHaveLength(1);
    await until(() => second.state.away?.status === "registered");
    // A Call button in the second tab dials through the first
    // (asked directly: the two share one page here, and so one event bus)
    expect(await second.dialElsewhere(DESTINATION, false)).toBe(true);
    // A number that cannot be dialed is left to the Call button's callback
    expect(await second.dialElsewhere("abc", false)).toBe(false);
    await until(() => Boolean(first.session));
    const call = first.session;
    call.answered();
    await until(() => second.state.away?.phase === "active");
    expect(second.awayLabel).toBe(DESTINATION);
    // Its buttons act on the first tab's call
    second.sendCommand("toggleMute");
    await until(() => first.state.muted === true);
    await until(() => second.state.away?.muted === true);
    // The phone stays with the tab that has a call
    mockNotifications(second);
    second.takeOverPhone();
    expect(created).toHaveLength(1);
    second.sendCommand("hangup");
    await until(() => first.state.phase === "ending");
    call.emit("disconnect");
    await until(() => !second.state.away?.phase);
    // A first tab that practises says so, and dials no Call button
    await first.togglePractice();
    await until(() => second.state.away?.practice === true);
    expect(await second.dialElsewhere(DESTINATION, false)).toBe(false);
    // Between calls the phone moves to the second tab
    second.takeOverPhone();
    await until(() => second.state.status === "registered");
    await until(() => first.state.elsewhere === true);
    // The first tab's practice phone, then the second tab's own
    expect(created).toHaveLength(3);
    expect(created[0].destroyed).toBe(true);
    expect(first.state.practice).toBe(false);
    expect.verifySteps([
        "registration",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "mute:true",
        "notify:info",
        "disconnect",
        // The second tab signs in with the server's state as of now
        "registration",
    ]);
    closeTabs(first, second);
});

test("a call that rings in the tab with the phone is answered from another", async () => {
    mockPhone();
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    await until(() => second.state.away?.status === "registered");
    const call = new FakeCall({From: CALLER, CallSid: LEG});
    created[0].emit("incoming", call);
    await until(() => second.state.away?.phase === "incoming");
    // The second tab opens for it, with Answer
    expect(second.state.open).toBe(true);
    await waitFor(".o_voiceml_elsewhere button[title='Answer']");
    await contains(".o_voiceml_elsewhere button[title='Answer']").click();
    await until(() => first.state.phase === "active");
    expect.verifySteps(["registration", "accept"]);
});

const COMMANDS = [
    "answer",
    "reject",
    "hangup",
    "toggleMute",
    "toggleHold",
    "switchLines",
    "holdAndAnswer",
    "declineWaiting",
    "resume",
    "hangupHeld",
];

test("a command is for the phone its tab shows, and no other tab carries it out", async () => {
    mockPhone();
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    await until(() => second.state.away?.status === "registered");
    expect(second.tabs.phone).toBe(first.tabs.id);
    expect.verifySteps(["registration"]);
    for (const name of COMMANDS) {
        first[name] = () => expect.step(name);
    }
    // From a tab that shows the phone of another tab, or of none
    for (const name of COMMANDS) {
        second.tabs.post({type: "command", name, to: "another tab"});
        second.tabs.post({type: "command", name});
    }
    // The channel delivers in order: these come after those
    for (const name of COMMANDS) {
        second.sendCommand(name);
    }
    await expect.waitForSteps(COMMANDS);
});

test("while the phone moves, a command is carried out once, by the tab it is for", async () => {
    const held = {id: 7, remote: CALLER};
    mockPhone({held});
    onRpc("voiceml.call", "action_browser_hangup_held", ({args}) => {
        expect.step(`end held:${args[0]}`);
        return true;
    });
    const moving = {};
    patchWithCleanup(navigator, {locks: fakeLocks(moving)});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    const third = await mountWithCleanup(Webphone);
    await until(() => Boolean(second.state.away?.held && third.state.away?.held));
    // The caller waits in Odoo's queue: the phone may move, and the second
    // tab has it before the first has heard that it lost it
    second.takeOverPhone();
    await until(
        () => second.state.status === "registered" && second.state.held?.id === 7
    );
    expect(first.tabs.leader).toBe(true);
    expect(second.tabs.leader).toBe(true);
    expect(first.state.held.id).toBe(7);
    expect.verifySteps(["registration", "registration"]);
    // The third tab shows the phone that told its state last. End, pressed
    // there for the call on hold, is for that phone
    second.tellTabs();
    await until(() => third.tabs.phone === second.tabs.id);
    third.sendCommand("hangupHeld");
    await until(() => second.state.held === false);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(first.state.held.id).toBe(7);
    expect.verifySteps(["end held:7"]);
    first.tellTabs();
    await until(() => third.tabs.phone === first.tabs.id);
    third.sendCommand("hangupHeld");
    await until(() => first.state.held === false);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect.verifySteps(["end held:7"]);
    moving.lost();
    await until(() => first.state.elsewhere === true);
    expect(first.tabs.leader).toBe(false);
    expect(second.tabs.leader).toBe(true);
    expect.verifySteps([]);
    closeTabs(first, second, third);
});

/** Two tabs, the first with an answered call, for the second to take over. */
async function twoTabsWithCall() {
    mockPhone();
    const holding = {refused: false, wait: null};
    onRpc("voiceml.call", "action_browser_hold", async ({args}) => {
        expect.step(`hold:${args[0]}`);
        await holding.wait;
        if (holding.refused) {
            throw makeServerError({message: "You already have a call on hold."});
        }
        return {id: 7, remote: DESTINATION};
    });
    onRpc("voiceml.call", "action_browser_resume", ({args}) => {
        expect.step(`resume:${args[0]}`);
        return {ticket: RESUME};
    });
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    await until(() => second.state.away?.status === "registered");
    first.state.entry = DESTINATION;
    await first.dialEntry();
    await until(() => Boolean(first.session));
    const call = first.session;
    call.answered();
    second.state.open = true;
    await until(() => second.state.away?.canHandOver === true);
    expect.verifySteps([
        "registration",
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
    ]);
    return {first, second, call, holding};
}

const TAKE = ".o_voiceml_elsewhere button[title='Continue this call in this tab']";

test("an idle-takeover request cannot steal the lock from a held SDK line", async () => {
    const {first, second, call} = await twoTabsWithCall();
    const device = first.device;
    holdable(call, "first");
    first.state.canHoldInCall = true;
    await first.holdAndDial();
    await until(() => !second.state.away.phase && second.state.away.busy);
    expect(first.session).toBe(null);
    expect(first.other.call).toBe(call);
    const takeOver = ".o_voiceml_elsewhere button[title='Use this tab for the phone']";
    await waitFor(`${takeOver}:disabled`);
    const notices = mockNotifications(second);
    // The follower saw an idle snapshot before the leader's held state arrived.
    second.state.away = {...second.state.away, busy: false, otherLine: false};
    second.takeOverPhone();
    await until(() => notices.shown === 1 && !second.state.taking);
    expect(first.tabs.leader).toBe(true);
    expect(second.state.elsewhere).toBe(true);
    expect(first.device).toBe(device);
    expect(device.destroyed).not.toBe(true);
    expect(first.other.call).toBe(call);
    expect.verifySteps(["first hold:true", "notify:warning"]);
});

test("an idle takeover still shows a caller held since the page loaded", async () => {
    const held = {id: 7, remote: CALLER};
    mockPhone();
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const first = await mountWithCleanup(Webphone);
    await until(() => first.state.status === "registered");
    const second = await mountWithCleanup(Webphone);
    await until(() => second.state.away?.status === "registered");
    expect.verifySteps(["registration"]);
    // On hold in Odoo's queue: no media in the first tab, so the phone may move
    onRpc("res.users", "voiceml_phone_registration", () => {
        expect.step("registration");
        return {sdk: "fake", token: "tok", held};
    });
    first.state.held = held;
    await until(() => second.state.away.held?.id === held.id);
    second.takeOverPhone();
    await until(() => second.state.status === "registered");
    await until(() => first.state.elsewhere === true);
    expect(created[0].destroyed).toBe(true);
    expect(second.state.held?.id).toBe(held.id);
    expect.verifySteps(["registration"]);
    closeTabs(first, second);
});

test("a call continues in another tab, muted as it was", async () => {
    const {first, second} = await twoTabsWithCall();
    first.toggleMute();
    await until(() => second.state.away.muted);
    await contains(TAKE).click();
    await until(() => Boolean(second.session) && first.state.elsewhere);
    expect(created).toHaveLength(2);
    // One tab has the audio: the first let its call and its device go
    expect(first.session).toBe(null);
    expect(created[0].destroyed).toBe(true);
    second.session.answered();
    await until(() => second.canControl);
    expect(second.state.remote).toBe(DESTINATION);
    expect(second.state.muted).toBe(true);
    expect(second.state.held).toBe(false);
    expect(second.state.taking).toBe(false);
    expect.verifySteps([
        "mute:true",
        `hold:${LEG}`,
        "disconnect",
        "registration",
        "resume:7",
        `connect:${RESUME}`,
        "mute:true",
    ]);
    closeTabs(first, second);
});

test("a call held after the asking tab gave up still comes to it", async () => {
    const {first, second, holding} = await twoTabsWithCall();
    let held = null;
    holding.wait = new Promise((resolve) => {
        held = resolve;
    });
    mockNotifications(second);
    await contains(TAKE).click();
    await expect.waitForSteps([`hold:${LEG}`]);
    // The provider is slow: the asking tab stops waiting and says so
    await advanceTime(15000);
    await expect.waitForSteps(["notify:warning"]);
    expect(second.state.taking).toBe(false);
    // The caller reaches the hold queue anyway: the call comes over
    held();
    await until(() => Boolean(second.session) && first.state.elsewhere);
    expect(first.session).toBe(null);
    expect.verifySteps(["disconnect", "registration", "resume:7", `connect:${RESUME}`]);
    closeTabs(first, second);
});

test("a handoff asked too long ago moves nothing", async () => {
    const {first, second} = await twoTabsWithCall();
    const posted = [];
    patchWithCleanup(first.tabs, {post: (message) => posted.push(message)});
    await first.handOver("old", false, Date.now() - 1);
    expect(posted).toEqual([{type: "handoff-refused", id: "old", reason: undefined}]);
    expect(Boolean(first.session)).toBe(true);
    expect.verifySteps([]);
    closeTabs(first, second);
});

test("a call that cannot be moved stays where it is", async () => {
    const {first, second, call, holding} = await twoTabsWithCall();
    mockNotifications(second);
    holding.refused = true;
    await contains(TAKE).click();
    await until(() => second.state.taking === false);
    expect(first.session).toBe(call);
    expect(first.canControl).toBe(true);
    expect(second.state.elsewhere).toBe(true);
    // A second line is not left behind: the button goes
    holding.refused = false;
    const waiting = new FakeCall({From: CALLER});
    created[0].emit("incoming", waiting);
    await until(() => second.state.away.canHandOver === false);
    await until(gone(TAKE));
    second.takeCall();
    expect.verifySteps([`hold:${LEG}`, "notify:warning"]);
});

test("two tabs asking at once: one gets the call", async () => {
    const {first} = await twoTabsWithCall();
    const answers = [];
    patchWithCleanup(first.tabs, {post: (message) => answers.push(message)});
    const serving = first.handOver("a");
    await first.handOver("b");
    await serving;
    expect(
        answers
            .filter(({type}) => type.startsWith("handoff"))
            .map(({type, id}) => `${type}:${id}`)
    ).toEqual(["handoff-refused:b", "handoff-ready:a"]);
    // An answer to another tab, or a late one, is not this tab's
    first.onHandoffAnswer({type: "handoff-ready", id: "a"});
    expect(first.handoff).toBe(null);
    expect.verifySteps([`hold:${LEG}`, "disconnect"]);
});

test("the tab with the phone closes while asked: the asking tab is told", async () => {
    const {second} = await twoTabsWithCall();
    mockNotifications(second);
    patchWithCleanup(second.tabs, {post: () => undefined});
    second.takeCall();
    expect(second.state.taking).toBe(true);
    await advanceTime(16000);
    expect(second.state.taking).toBe(false);
    expect.verifySteps(["notify:warning"]);
});

test("a call that cannot be resumed here waits with Resume", async () => {
    const {first, second} = await twoTabsWithCall();
    mockNotifications(second);
    onRpc("voiceml.call", "action_browser_resume", () => {
        expect.step("resume refused");
        throw makeServerError({message: "refused"});
    });
    onRpc("res.users", "voiceml_phone_held", () => ({id: 7, remote: DESTINATION}));
    await contains(TAKE).click();
    await until(() => first.state.elsewhere && second.state.held?.id === 7);
    await waitFor(HELD);
    expect(second.session).toBe(null);
    await until(() => !second.dialing);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect.verifySteps([
        `hold:${LEG}`,
        "disconnect",
        "registration",
        "resume refused",
        "notify:warning",
    ]);
    closeTabs(first, second);
});

test("a rejected SDK connection after tab handoff keeps Resume usable", async () => {
    const {first, second} = await twoTabsWithCall();
    const notices = [];
    patchWithCleanup(second.notification, {add: (message) => notices.push(message)});
    onRpc("voiceml.call", "action_browser_resume", () => ({ticket: RESUME}));
    onRpc("res.users", "voiceml_phone_held", () => ({id: 7, remote: DESTINATION}));
    let fail = true;
    patchWithCleanup(FakeDevice.prototype, {
        async connect(options) {
            if (fail && options.params.Ticket === RESUME) {
                throw new Error("SDK could not connect");
            }
            return super.connect(options);
        },
    });
    await contains(TAKE).click();
    await until(() => notices.some((message) => message.includes("press Resume")));
    expect(first.state.elsewhere).toBe(true);
    expect(second.session).toBe(null);
    expect(second.state.held?.id).toBe(7);
    // Both panels are on this page, and the first shows its own Resume button
    // for a frame more: the one to press is the second's
    const panel = document.querySelectorAll(MENU)[1];
    const button = () => panel.querySelector(RESUME_BUTTON);
    await until(() => button()?.disabled === false);
    fail = false;
    await contains(button()).click();
    await waitFor(REMOTE);
    expect(second.session.customParameters.Ticket).toBe(RESUME);
    expect(HELD).toHaveCount(0);
    expect.verifySteps([
        `hold:${LEG}`,
        "disconnect",
        "registration",
        `connect:${RESUME}`,
    ]);
    closeTabs(first, second);
});

// Conferences: host rooms, participant controls, and colleague invitations

const CONFERENCE_ID = 42;
const CONFERENCE_TICKET = "c".repeat(32);
const CONFERENCE_LEG = `CA${"4".repeat(32)}`;
const ROOM = `${MENU} .o_voiceml_conference`;
const INVITATION = `${MENU} .o_voiceml_conference_invite`;
const START_CONFERENCE = `${MENU} button[title='Start a conference']`;
const hasText = (selector, text) => () =>
    [...document.querySelectorAll(selector)].some((element) =>
        element.textContent.includes(text)
    );
const participantHas = (text) =>
    hasText(`${ROOM} .o_voiceml_conference_participant`, text);

function conferenceSnapshot(status = "connecting") {
    return {
        id: CONFERENCE_ID,
        name: "odoo-conference",
        state: "active",
        participants: [
            {
                id: 1,
                call_sid: CONFERENCE_LEG,
                label: "Host User",
                number: "",
                user_id: user.userId,
                status: "connected",
                muted: false,
                hold: false,
                is_host: true,
            },
            {
                id: 2,
                call_sid: LEG,
                label: DESTINATION,
                number: DESTINATION,
                user_id: false,
                status,
                muted: false,
                hold: false,
                is_host: false,
            },
        ],
    };
}

function mockConferenceStart(snapshot) {
    onRpc("voiceml.call", "action_browser_conference", ({args}) => {
        expect.step(`conference start:${args[0]}`);
        return {
            ticket: CONFERENCE_TICKET,
            remote: DESTINATION,
            conference: typeof snapshot === "function" ? snapshot() : snapshot,
        };
    });
}

/** Start a host room and answer its replacement leg. */
async function hostConference(phone) {
    const old = phone.session;
    expect(await phone.startConference()).toBe(true);
    const joined = phone.session;
    expect(joined).not.toBe(old);
    // StartConference uses the call returned by connect(), not just its side effects.
    expect(phone.conferenceCall).toBe(joined);
    expect(joined.customParameters).toEqual({
        To: DESTINATION,
        Ticket: CONFERENCE_TICKET,
    });
    joined.answered(CONFERENCE_LEG);
    await until(() => phone.state.phase === "active");
    await waitFor(ROOM);
    return {old, joined};
}

/** Accept the registration invitation and answer the guest leg. */
async function guestConference(phone) {
    expect(await phone.acceptConference()).toBe(true);
    const joined = phone.session;
    expect(phone.conferenceCall).toBe(joined);
    expect(joined.customParameters).toEqual({
        To: "Ada",
        Ticket: CONFERENCE_TICKET,
    });
    joined.answered(CONFERENCE_LEG);
    await until(() => phone.state.phase === "active");
    await waitFor(ROOM);
    return joined;
}

test("conference start disconnects the old leg and a late event cannot clear its replacement", async () => {
    mockPhone();
    mockConferenceStart(conferenceSnapshot());
    const phone = await mountRegistered();
    const old = await activeCall(phone);
    const disconnect = old.disconnect.bind(old);
    old.disconnect = () => {
        disconnect();
        old.emit("disconnect");
    };
    const starting = phone.startConference();
    // A second click while the start RPC is pending is refused.
    expect(await phone.startConference()).toBe(false);
    expect(await starting).toBe(true);
    const joined = phone.session;
    expect(joined).not.toBe(old);
    expect(phone.conferenceCall).toBe(joined);
    joined.answered(CONFERENCE_LEG);
    await until(() => phone.state.phase === "active");
    await waitFor(ROOM);
    expect(phone.state.conferenceHost).toBe(true);
    expect(`${ROOM} button[title='Remove participant']`).toHaveCount(1);
    // The provider's delayed event for the old leg is only a stale event.
    old.emit("disconnect");
    expect(phone.session).toBe(joined);
    expect(phone.state.conference.id).toBe(CONFERENCE_ID);
    // A host leg ending retains only room-level controls until the done event.
    joined.emit("disconnect");
    await until(() => phone.state.phase === null);
    expect(phone.state.conference.id).toBe(CONFERENCE_ID);
    expect(phone.conferenceLegActive).toBe(false);
    await waitFor(`${ROOM} .o_voiceml_conference_disconnected`);
    expect(`${ROOM} input[aria-label='Number to invite']`).toHaveCount(0);
    expect(`${ROOM} button[title='Remove participant']`).toHaveCount(0);
    expect(`${ROOM} button[title='Refresh conference']`).toHaveCount(1);
    expect(`${ROOM} button[title='Leave conference']`).toHaveCount(1);
    const done = {...conferenceSnapshot(), state: "done"};
    phone.onConferenceEvent({
        id: CONFERENCE_ID,
        kind: "state",
        state: "done",
        conference: done,
    });
    await until(gone(ROOM));
    expect(phone.state.conference).toBe(false);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `connect:${CONFERENCE_TICKET}`,
    ]);
});

test("the expected old-leg disconnect during start does not cancel the rejoin", async () => {
    mockPhone();
    let resolveStart = null;
    let startRequested = false;
    const pending = new Promise((resolve) => {
        resolveStart = resolve;
    });
    onRpc("voiceml.call", "action_browser_conference", ({args}) => {
        expect.step(`conference start:${args[0]}`);
        startRequested = true;
        return pending;
    });
    const phone = await mountRegistered();
    const old = await activeCall(phone);
    const starting = phone.startConference();
    await until(() => startRequested);
    old.emit("disconnect");
    expect(phone.conferenceOperation.cancelled).toBe(false);
    resolveStart({
        ticket: CONFERENCE_TICKET,
        remote: DESTINATION,
        conference: conferenceSnapshot(),
    });
    expect(await starting).toBe(true);
    expect(phone.session).not.toBe(old);
    expect(phone.state.conference.id).toBe(CONFERENCE_ID);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `connect:${CONFERENCE_TICKET}`,
    ]);
});

test("hangup during start cancels the rejoin and leaves a room the server created", async () => {
    mockPhone();
    let resolveStart = null;
    let startRequested = false;
    const pending = new Promise((resolve) => {
        resolveStart = resolve;
    });
    onRpc("voiceml.call", "action_browser_conference", ({args}) => {
        expect.step(`conference start:${args[0]}`);
        startRequested = true;
        return pending;
    });
    onRpc("voiceml.call", "action_browser_conference_leave", ({args}) => {
        expect.step(`conference leave:${args[0]}`);
        return true;
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    const starting = phone.startConference();
    await until(() => startRequested);
    phone.hangup();
    expect(phone.conferenceOperation.cancelled).toBe(true);
    resolveStart({
        ticket: CONFERENCE_TICKET,
        remote: DESTINATION,
        conference: conferenceSnapshot(),
    });
    expect(await starting).toBe(false);
    expect(phone.session).toBe(null);
    expect(phone.state.conference).toBe(false);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `conference leave:${CONFERENCE_ID}`,
    ]);
});

test("a failed conference rejoin keeps and refreshes the host snapshot", async () => {
    mockPhone();
    mockConferenceStart(conferenceSnapshot());
    onRpc("voiceml.call", "action_browser_conference_state", ({args}) => {
        expect.step(`conference state:${args[0]}`);
        return conferenceSnapshot("connected");
    });
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    const old = await activeCall(phone);
    phone.device.connect = async () => {
        throw new Error("no microphone");
    };
    expect(await phone.startConference()).toBe(false);
    expect(phone.session).toBe(null);
    expect(phone.state.conference.id).toBe(CONFERENCE_ID);
    expect(phone.state.conference.participants[1].status).toBe("connected");
    expect(notifications.shown).toBe(2);
    await waitFor(`${ROOM} .o_voiceml_conference_disconnected`);
    expect(`${ROOM} input[aria-label='Number to invite']`).toHaveCount(0);
    expect(`${ROOM} button[title='Refresh conference']`).toHaveCount(1);
    old.emit("disconnect");
    expect(phone.state.conference.id).toBe(CONFERENCE_ID);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        "notify:warning",
        "notify:warning",
        `conference state:${CONFERENCE_ID}`,
    ]);
});

test("conference participants follow a legacy bus refresh and can be removed", async () => {
    mockPhone();
    let snapshot = conferenceSnapshot();
    mockConferenceStart(() => snapshot);
    onRpc("voiceml.call", "action_browser_conference_state", ({args}) => {
        expect.step(`conference state:${args[0]}`);
        return snapshot;
    });
    onRpc("voiceml.call", "action_browser_conference_remove", ({args}) => {
        expect.step(`conference remove:${args.join(",")}`);
        snapshot = conferenceSnapshot("connected");
        return snapshot;
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    await hostConference(phone);
    expect(hasText(ROOM, "Host User")()).toBe(true);
    expect(hasText(ROOM, DESTINATION)()).toBe(true);
    expect(hasText(ROOM, "connecting")()).toBe(true);
    const refreshed = conferenceSnapshot("connected");
    refreshed.participants.push({
        id: 3,
        call_sid: "",
        label: "Ada",
        number: "",
        user_id: 5,
        status: "invited",
        muted: false,
        hold: false,
        is_host: false,
    });
    snapshot = refreshed;
    // No snapshot in this payload: the host uses the state RPC as before.
    phone.onConferenceEvent({id: CONFERENCE_ID, kind: "state", state: "active"});
    await until(participantHas("Ada"));
    expect(hasText(ROOM, "connected")()).toBe(true);
    await contains(`${ROOM} button[data-participant-id='3']`).click();
    await until(() => !participantHas("Ada")());
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `connect:${CONFERENCE_TICKET}`,
        `conference state:${CONFERENCE_ID}`,
        `conference remove:${CONFERENCE_ID},3`,
    ]);
});

test("a host invites a normalized number and a searchable colleague without transfer or dial", async () => {
    mockPhone();
    let snapshot = conferenceSnapshot();
    mockConferenceStart(() => snapshot);
    onRpc("voiceml.call", "action_browser_conference_invite", ({args}) => {
        expect.step(`conference invite:${args.join(",")}`);
        const number = args[1];
        const userId = args[2];
        snapshot = {
            ...snapshot,
            participants: [
                ...snapshot.participants,
                {
                    id: number ? 3 : 4,
                    call_sid: "",
                    label: number || ADA.name,
                    number: number || "",
                    user_id: userId || false,
                    status: number ? "ringing" : "invited",
                    muted: false,
                    hold: false,
                    is_host: false,
                },
            ],
        };
        return snapshot;
    });
    onRpc("res.users", "voiceml_phone_colleagues", ({args}) => {
        expect.step(`colleagues:${args[0]}`);
        return [ADA, BEA];
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    await hostConference(phone);
    await contains(`${ROOM} input[aria-label='Number to invite']`).edit(
        "+1 216 528 5911",
        {confirm: false}
    );
    await contains(`${ROOM} button[title='Invite number']`).click();
    await until(participantHas(CALLER));
    expect(phone.state.conferenceNumber).toBe("");
    await contains(`${ROOM} button[title='Invite a colleague']`).click();
    await until(hasText(`${ROOM} .o_voiceml_conference_colleagues`, "Ada"));
    expect(
        `${ROOM} .o_voiceml_conference_colleagues button[data-user-id='6']`
    ).toHaveAttribute("disabled");
    await contains(
        `${ROOM} .o_voiceml_conference_colleagues button[data-user-id='5']`
    ).click();
    await until(participantHas("Ada"));
    expect(phone.state.colleaguesOpen).toBe(false);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `connect:${CONFERENCE_TICKET}`,
        `conference invite:${CONFERENCE_ID},${CALLER},false`,
        "colleagues:",
        `conference invite:${CONFERENCE_ID},false,5`,
    ]);
});

test("Leave conference ends the room and disconnects the host leg", async () => {
    mockPhone();
    mockConferenceStart(conferenceSnapshot());
    onRpc("voiceml.call", "action_browser_conference_leave", ({args}) => {
        expect.step(`conference leave:${args[0]}`);
        return true;
    });
    const phone = await mountRegistered();
    await activeCall(phone);
    await hostConference(phone);
    await contains(`${ROOM} button[title='Leave conference']`).click();
    await until(() => !phone.session && !phone.state.conference);
    await until(gone(ROOM));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `connect:${CONFERENCE_TICKET}`,
        `conference leave:${CONFERENCE_ID}`,
        "disconnect",
    ]);
});

test("registration restores an invitation, second lines block acceptance, and decline or invite-end clears it", async () => {
    mockPhone({conference_invite: {id: CONFERENCE_ID, host: "Ada"}});
    onRpc("voiceml.call", "action_browser_conference_decline", ({args}) => {
        expect.step(`conference decline:${args[0]}`);
        return true;
    });
    const phone = await mountRegistered();
    await until(hasText(INVITATION, "Ada"));
    phone.state.held = {id: 7, remote: CALLER};
    expect(phone.canAcceptConference).toBe(false);
    phone.state.held = false;
    phone.state.waiting = {remote: CALLER, label: CALLER};
    expect(phone.canAcceptConference).toBe(false);
    phone.state.waiting = false;
    phone.state.otherLine = {remote: CALLER, label: CALLER};
    expect(phone.canAcceptConference).toBe(false);
    phone.state.otherLine = false;
    phone.other = {call: null, fields: {}};
    expect(phone.canAcceptConference).toBe(false);
    phone.other = null;
    expect(phone.canAcceptConference).toBe(true);
    await contains(
        `${INVITATION} button[title='Decline conference invitation']`
    ).click();
    await until(gone(INVITATION));
    // An invite of the user's other company is for a tab working there
    phone.onConferenceEvent({
        id: 43,
        kind: "invite",
        host: "Bea",
        company_id: user.activeCompany.id + 1,
    });
    expect(phone.state.conferenceInvite).toBe(false);
    phone.onConferenceEvent({
        id: 43,
        kind: "invite",
        host: "Bea",
        company_id: user.activeCompany.id,
    });
    await until(hasText(INVITATION, "Bea"));
    phone.onConferenceEvent({id: 43, kind: "invite-end", host: "Bea"});
    await until(gone(INVITATION));
    expect.verifySteps([`conference decline:${CONFERENCE_ID}`]);
});

test("a guest accepts, applies authorized bus snapshots without the host RPC, and clears on disconnect", async () => {
    let snapshot = conferenceSnapshot();
    mockPhone({conference_invite: {id: CONFERENCE_ID, host: "Ada"}});
    onRpc("voiceml.call", "action_browser_conference_accept", ({args}) => {
        expect.step(`conference accept:${args[0]}`);
        return {ticket: CONFERENCE_TICKET, remote: "Ada", conference: snapshot};
    });
    onRpc("voiceml.call", "action_browser_conference_state", () => {
        expect.step("unexpected guest state RPC");
        return snapshot;
    });
    const phone = await mountRegistered();
    await contains(
        `${INVITATION} button[title='Accept conference invitation']`
    ).click();
    await until(() => Boolean(phone.session));
    const joined = phone.session;
    expect(phone.conferenceCall).toBe(joined);
    joined.answered(CONFERENCE_LEG);
    await until(() => phone.state.phase === "active");
    await waitFor(ROOM);
    expect(phone.state.conferenceHost).toBe(false);
    expect(phone.state.conferenceInvite).toBe(false);
    expect(hasText(ROOM, "Joined as a guest.")()).toBe(true);
    for (const title of [
        "Invite number",
        "Invite a colleague",
        "Refresh conference",
        "Leave conference",
        "Remove participant",
    ]) {
        expect(`${ROOM} button[title='${title}']`).toHaveCount(0);
    }
    snapshot = conferenceSnapshot("connected");
    snapshot.participants.push({
        id: 3,
        call_sid: "",
        label: "Bea",
        number: "",
        user_id: 6,
        status: "connected",
        muted: false,
        hold: false,
        is_host: false,
    });
    phone.onConferenceEvent({
        id: CONFERENCE_ID,
        kind: "state",
        state: "active",
        conference: snapshot,
    });
    await until(participantHas("Bea"));
    expect(phone.state.conference).toEqual(snapshot);
    // A legacy active payload still cannot make a guest call the host-only RPC.
    phone.onConferenceEvent({id: CONFERENCE_ID, kind: "state", state: "active"});
    await new Promise((resolve) => setTimeout(resolve, 20));
    joined.emit("disconnect");
    await until(gone(ROOM));
    expect(phone.state.conference).toBe(false);
    expect(phone.session).toBe(null);
    expect.verifySteps([
        `conference accept:${CONFERENCE_ID}`,
        `connect:${CONFERENCE_TICKET}`,
    ]);
});

test("an authorized done snapshot cleans up a joined guest without a state RPC", async () => {
    const snapshot = conferenceSnapshot("connected");
    mockPhone({conference_invite: {id: CONFERENCE_ID, host: "Ada"}});
    onRpc("voiceml.call", "action_browser_conference_accept", ({args}) => {
        expect.step(`conference accept:${args[0]}`);
        return {ticket: CONFERENCE_TICKET, remote: "Ada", conference: snapshot};
    });
    onRpc("voiceml.call", "action_browser_conference_state", () => {
        expect.step("unexpected guest state RPC");
        return snapshot;
    });
    const phone = await mountRegistered();
    await guestConference(phone);
    phone.onConferenceEvent({
        id: CONFERENCE_ID,
        kind: "state",
        state: "done",
        conference: {...snapshot, state: "done"},
    });
    await until(gone(ROOM));
    expect(phone.state.conference).toBe(false);
    expect(phone.session).toBe(null);
    expect.verifySteps([
        `conference accept:${CONFERENCE_ID}`,
        `connect:${CONFERENCE_TICKET}`,
        "disconnect",
    ]);
});

// The question about the sound of the last call: never for a conference leg

const FEEDBACK = `${MENU} .o_voiceml_feedback`;

/** A leg whose SDK takes a rating, as both real ones do. */
function rateable(call) {
    call.postFeedback = async () => expect.step("rated");
    return call;
}

/** A host room on a leg that could be rated, its start already verified. */
async function rateableHostConference() {
    mockPhone();
    mockConferenceStart(conferenceSnapshot());
    onRpc("voiceml.call", "action_browser_conference_leave", ({args}) => {
        expect.step(`conference leave:${args[0]}`);
        return true;
    });
    const phone = await mountRegistered();
    rateable(await activeCall(phone));
    const {joined} = await hostConference(phone);
    rateable(joined);
    // The leg the room replaced is not asked about either
    expect(phone.state.feedback).toBe(false);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        `conference start:${LEG}`,
        "disconnect",
        `connect:${CONFERENCE_TICKET}`,
    ]);
    return {phone, joined};
}

/** A guest in a room on a leg that could be rated. */
async function rateableGuestConference() {
    mockPhone({conference_invite: {id: CONFERENCE_ID, host: "Ada"}});
    onRpc("voiceml.call", "action_browser_conference_accept", ({args}) => {
        expect.step(`conference accept:${args[0]}`);
        return {
            ticket: CONFERENCE_TICKET,
            remote: "Ada",
            conference: conferenceSnapshot("connected"),
        };
    });
    const phone = await mountRegistered();
    const joined = rateable(await guestConference(phone));
    expect.verifySteps([
        `conference accept:${CONFERENCE_ID}`,
        `connect:${CONFERENCE_TICKET}`,
    ]);
    return {phone, joined};
}

/** The room and its leg are gone, and nothing was asked about the sound. */
async function endedUnrated(phone) {
    await until(() => !phone.session && !phone.state.conference);
    await until(gone(ROOM));
    expect(phone.state.phase).toBe(null);
    expect(phone.state.feedback).toBe(false);
    expect(phone.rated).toBe(null);
    expect(FEEDBACK).toHaveCount(0);
}

test("an ordinary call that was answered is asked about its sound", async () => {
    mockPhone();
    const phone = await mountRegistered();
    const call = rateable(await activeCall(phone));
    phone.hangup();
    call.emit("disconnect");
    await waitFor(FEEDBACK);
    expect(phone.state.feedback).toBe("ask");
    expect(phone.rated).toBe(call);
    await contains(`${MENU} button[title='The sound was good']`).click();
    await until(gone(FEEDBACK));
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        `connect:${TICKET}`,
        "disconnect",
        "rated",
    ]);
});

test("a host who leaves the conference is not asked about its sound", async () => {
    const {phone} = await rateableHostConference();
    await contains(`${ROOM} button[title='Leave conference']`).click();
    await endedUnrated(phone);
    expect.verifySteps([`conference leave:${CONFERENCE_ID}`, "disconnect"]);
});

test("a host whose room is completed is not asked about its sound", async () => {
    const {phone, joined} = await rateableHostConference();
    // The SDK may tell the end of the leg while it is being hung up
    const disconnect = joined.disconnect.bind(joined);
    joined.disconnect = () => {
        disconnect();
        joined.emit("disconnect");
    };
    phone.onConferenceEvent({
        id: CONFERENCE_ID,
        kind: "state",
        state: "done",
        conference: {...conferenceSnapshot("connected"), state: "done"},
    });
    await endedUnrated(phone);
    expect.verifySteps(["disconnect"]);
});

test("a guest removed from the conference is not asked about its sound", async () => {
    const {phone, joined} = await rateableGuestConference();
    phone.onConferenceEvent({id: CONFERENCE_ID, kind: "invite-end", host: "Ada"});
    await endedUnrated(phone);
    // The provider's own word of the end comes later, and changes nothing
    joined.emit("disconnect");
    expect(phone.state.feedback).toBe(false);
    expect.verifySteps(["disconnect"]);
});

test("a guest whose room is completed is not asked about its sound", async () => {
    const {phone} = await rateableGuestConference();
    // The notification older servers send: no snapshot with it
    phone.onConferenceEvent({id: CONFERENCE_ID, kind: "state", state: "done"});
    await endedUnrated(phone);
    expect.verifySteps(["disconnect"]);
});

test("a conference leg that ends by itself is not asked about its sound", async () => {
    const {phone, joined} = await rateableGuestConference();
    joined.emit("disconnect");
    await endedUnrated(phone);
    expect.verifySteps([]);
});

test("practice refuses to start or join a real conference", async () => {
    mockPhone({practice: true});
    const phone = await mountRegistered();
    phone.togglePractice();
    await until(
        () =>
            phone.state.practice &&
            phone.state.status === "registered" &&
            typeof phone.device?.simulateIncoming === "function"
    );
    phone.state.entry = CALLER;
    await phone.dialEntry();
    await until(() => phone.state.phase === "active");
    const notifications = mockNotifications(phone);
    await animationFrame();
    expect(START_CONFERENCE).toHaveAttribute("disabled");
    expect(await phone.startConference()).toBe(false);
    phone.state.conferenceInvite = {id: CONFERENCE_ID, host: "Ada"};
    expect(await phone.acceptConference()).toBe(false);
    expect(phone.state.conference).toBe(false);
    expect(notifications.shown).toBe(2);
    expect.verifySteps(["notify:info", "notify:info"]);
    phone.session.disconnect();
});

// Inbound queues and agent pickup

function queueSnapshot(state = "waiting") {
    return [
        {
            id: 3,
            name: "Support",
            max_size: 10,
            wait_timeout: 300,
            waiting: [
                {
                    id: 7,
                    remote: CALLER,
                    name: "Caller Co",
                    state,
                    since: "2026-12-20 12:00:00",
                    wait_time: 4,
                    position: 1,
                    agent_id: false,
                    agent_name: "",
                },
            ],
        },
    ];
}

test("first queue arrival shows the number, live wait and separate estimate", async () => {
    let queues = [{...queueSnapshot()[0], waiting: []}];
    mockPhone({queues});
    let reads = 0;
    onRpc("res.users", "voiceml_phone_queues", () => {
        reads++;
        return queues;
    });
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='queues']`).click();
    const row = `${MENU} .o_voiceml_queue_entry`;
    expect(row).toHaveCount(0);
    queues = queueSnapshot();
    queues[0].waiting[0].estimated_wait = 30;
    await phone.onQueueChanged();
    await waitFor(row);
    expect(row).toHaveText(/Caller Co/);
    expect(row).toHaveText(new RegExp(CALLER.slice(1)));
    expect(row).toHaveText(/Est. remaining: ~30s/);
    const before = reads;
    await advanceTime(2000);
    await until(() => document.querySelector(row)?.textContent.includes("6s"));
    expect(reads).toBe(before);
    queues = queueSnapshot();
    Object.assign(queues[0].waiting[0], {remote: "", name: "", wait_time: 10});
    await phone.onQueueChanged();
    await until(() => document.querySelector(row)?.textContent.includes("10s"));
    expect(row).toHaveText(/Unknown caller/);
    expect(row).toHaveText(/Estimate unavailable/);
    queues = [{...queues[0], waiting: []}];
    await phone.onQueueChanged();
    await until(gone(row));
    await advanceTime(2000);
    expect(phone.state.queueElapsed).toBe(0);
});

test("an agent sees queue callers and rings their browser for the selected caller", async () => {
    let queues = queueSnapshot();
    mockPhone({queues});
    onRpc("res.users", "voiceml_phone_queues", () => queues);
    onRpc("voiceml.call", "action_browser_queue_pick_up", ({args}) => {
        expect.step(`queue pickup:${args[0]}`);
        queues[0].waiting[0].state = "ringing";
        queues[0].waiting[0].agent_id = user.userId;
        queues[0].waiting[0].agent_name = "Agent";
        return {remote: CALLER, queue_id: 3, entry_id: 7, state: "ringing"};
    });
    onRpc("voiceml.call", "action_browser_queue_dequeue", ({args}) => {
        expect.step(`queue dequeue:${args[0]}`);
        return {remote: CALLER, queue_id: 3, entry_id: 7, state: "ringing"};
    });
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='queues']`).click();
    await waitFor(`${MENU} .o_voiceml_queue_entry`);
    expect(`${MENU} button[data-tab='queues'] .badge`).toHaveText("1");
    expect(`${MENU} .o_voiceml_queue_entry`).toHaveText(/Caller Co/);
    expect(`${MENU} .o_voiceml_queue_entry`).toHaveText(/4s/);
    await contains(`${MENU} button[title='Pick up queue call 7']`).click();
    await until(() => phone.state.queues[0]?.waiting[0]?.state === "ringing");
    expect(phone.session).toBe(null);
    await animationFrame();
    expect(`${MENU} button[title='Pick up queue call 7']`).not.toHaveAttribute(
        "disabled"
    );
    expect(`${MENU} button[title='Pick up queue call 7']`).toHaveText("Retry");
    // Same-agent retry uses the dequeue RPC again, not another claim.
    expect(await phone.pickUpQueue({currentTarget: {dataset: {entryId: "7"}}})).toBe(
        true
    );
    expect(`${MENU} .o_voiceml_queue_entry`).toHaveText(/Ringing Agent/);
    // The provider rings the selected agent through the normal incoming event.
    const incoming = new FakeCall({From: CALLER, CallSid: LEG});
    created[0].emit("incoming", incoming);
    await contains(ANSWER).click();
    await until(() => phone.state.phase === "active");
    expect(phone.session).toBe(incoming);
    queues = [{...queues[0], waiting: []}];
    phone.onQueueChanged();
    await until(() => phone.queueWaitingCount === 0);
    expect.verifySteps([
        "queue pickup:7",
        "queue dequeue:7",
        "queue dequeue:7",
        "accept",
    ]);
});

test("the queue list is read again after the bus reconnects", async () => {
    const queues = queueSnapshot();
    mockPhone({queues});
    let reads = 0;
    onRpc("res.users", "voiceml_phone_queues", () => {
        reads++;
        return queues;
    });
    const phone = await mountRegistered();
    const before = reads;
    // Notices sent while the bus was down are lost: Odoo's bus says so
    phone.bus.trigger("BUS:RECONNECT");
    await until(() => reads > before);
});

test("another agent's stale queue claim can be taken over", async () => {
    const queues = queueSnapshot("ringing");
    queues[0].waiting[0].agent_id = 999;
    mockPhone({queues});
    onRpc("voiceml.call", "action_browser_queue_pick_up", ({args}) => {
        expect.step(`queue pickup:${args[0]}`);
        return {state: "ringing"};
    });
    onRpc("voiceml.call", "action_browser_queue_dequeue", ({args}) => {
        expect.step(`queue dequeue:${args[0]}`);
        return {state: "ringing"};
    });
    const phone = await mountRegistered();
    await until(() => phone.state.queues[0]?.waiting.length === 1);
    const entry = phone.state.queues[0].waiting[0];
    expect(phone.canPickUpQueue(entry)).toBe(false);
    entry.claim_stale = true;
    expect(phone.canPickUpQueue(entry)).toBe(true);
    await phone.pickUpQueue({currentTarget: {dataset: {entryId: "7"}}});
    // The claim is taken over first, then the caller dequeued
    expect.verifySteps(["queue pickup:7", "queue dequeue:7"]);
});

test("queue pickup is disabled for other agents and in practice", async () => {
    const queues = queueSnapshot("ringing");
    queues[0].waiting[0].agent_id = 999;
    queues[0].waiting[0].agent_name = "Other";
    mockPhone({queues});
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='queues']`).click();
    await waitFor(`${MENU} .o_voiceml_queue_entry`);
    expect(`${MENU} button[title='Pick up queue call 7']`).toHaveAttribute("disabled");
    expect(phone.canPickUpQueue(queues[0].waiting[0])).toBe(false);
    queues[0].waiting[0].agent_id = user.userId;
    expect(phone.canPickUpQueue(queues[0].waiting[0])).toBe(true);
    expect(phone.queuePickupLabel(queues[0].waiting[0])).toBe("Retry");
    phone.state.practice = true;
    const notifications = mockNotifications(phone);
    expect(await phone.pickUpQueue({currentTarget: {dataset: {entryId: "7"}}})).toBe(
        false
    );
    expect(notifications.shown).toBe(1);
    expect(phone.canPickUpQueue(queues[0].waiting[0])).toBe(false);
    expect.verifySteps(["notify:info"]);
});

test("queue pickup admits its incoming call before dequeue and refresh settle", async () => {
    const queues = queueSnapshot();
    mockPhone({queues});
    let holdQueues = false;
    let refreshStarted = false;
    let releaseQueues = null;
    onRpc("res.users", "voiceml_phone_queues", () => {
        if (!holdQueues) {
            return queues;
        }
        refreshStarted = true;
        return new Promise((resolve) => {
            releaseQueues = () => resolve(queues);
        });
    });
    onRpc("voiceml.call", "action_browser_queue_pick_up", ({args}) => {
        expect.step(`queue pickup:${args[0]}`);
        return {remote: CALLER, queue_id: 3, entry_id: 7, state: "ringing"};
    });
    let dequeueStarted = false;
    let releaseDequeue = null;
    onRpc("voiceml.call", "action_browser_queue_dequeue", ({args}) => {
        expect.step(`queue dequeue:${args[0]}`);
        dequeueStarted = true;
        return new Promise((resolve) => {
            releaseDequeue = () =>
                resolve({
                    remote: CALLER,
                    queue_id: 3,
                    entry_id: 7,
                    state: "ringing",
                });
        });
    });
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='queues']`).click();
    await waitFor(`${MENU} .o_voiceml_queue_entry`);
    holdQueues = true;
    const picking = phone.pickUpQueue({
        currentTarget: {dataset: {entryId: "7"}},
    });
    await until(() => dequeueStarted);

    // An unrelated incoming call is ignored while the expected call is pending.
    const extra = new FakeCall(
        {From: CALLER, CallSid: `CA${"2".repeat(32)}`},
        new Map([["QueueEntry", "8"]])
    );
    created[0].emit("incoming", extra);
    // The provider rings the picked caller before the RPCs settle.
    const incoming = new FakeCall(
        {From: CALLER, CallSid: LEG},
        new Map([["QueueEntry", "7"]])
    );
    created[0].emit("incoming", incoming);
    await until(() => phone.session === incoming);
    expect(phone.state.phase).toBe("incoming");
    // Another excess call during the established incoming call is ignored too.
    created[0].emit(
        "incoming",
        new FakeCall({From: "+15005550198", CallSid: `CA${"3".repeat(32)}`})
    );

    await waitFor(ANSWER);
    await contains(ANSWER).click();
    await until(() => phone.state.phase === "active");
    expect(phone.session).toBe(incoming);

    releaseDequeue();
    await until(() => refreshStarted);
    expect(phone.session).toBe(incoming);
    expect(phone.state.phase).toBe("active");

    releaseQueues();
    expect(await picking).toBe(true);
    expect(phone.session).toBe(incoming);
    expect(phone.state.phase).toBe("active");
    expect.verifySteps([
        "queue pickup:7",
        "queue dequeue:7",
        "ignore",
        "ignore",
        "accept",
    ]);
});

test("a retried queue pickup admits its incoming call before the RPCs settle", async () => {
    const queues = queueSnapshot("ringing");
    queues[0].waiting[0].remote = "anonymous";
    queues[0].waiting[0].agent_id = user.userId;
    queues[0].waiting[0].agent_name = "Agent";
    mockPhone({queues});
    let holdQueues = false;
    let refreshStarted = false;
    let releaseQueues = null;
    onRpc("res.users", "voiceml_phone_queues", () => {
        if (!holdQueues) {
            return queues;
        }
        refreshStarted = true;
        return new Promise((resolve) => {
            releaseQueues = () => resolve(queues);
        });
    });
    onRpc("voiceml.call", "action_browser_queue_pick_up", () => {
        expect.step("unexpected queue pickup");
    });
    let dequeueStarted = false;
    let releaseDequeue = null;
    onRpc("voiceml.call", "action_browser_queue_dequeue", ({args}) => {
        expect.step(`queue dequeue:${args[0]}`);
        dequeueStarted = true;
        return new Promise((resolve) => {
            releaseDequeue = () =>
                resolve({
                    remote: CALLER,
                    queue_id: 3,
                    entry_id: 7,
                    state: "ringing",
                });
        });
    });
    const phone = await mountRegistered();
    await contains(`${MENU} button[data-tab='queues']`).click();
    await waitFor(`${MENU} .o_voiceml_queue_entry`);
    holdQueues = true;
    const picking = phone.pickUpQueue({
        currentTarget: {dataset: {entryId: "7"}},
    });
    await until(() => dequeueStarted);
    const incoming = new FakeCall(
        {From: CALLER, CallSid: LEG},
        new Map([["QueueEntry", "7"]])
    );
    created[0].emit("incoming", incoming);
    await until(() => phone.session === incoming);
    await waitFor(ANSWER);
    await contains(ANSWER).click();
    await until(() => phone.state.phase === "active");

    releaseDequeue();
    await until(() => refreshStarted);
    expect(phone.session).toBe(incoming);
    releaseQueues();
    expect(await picking).toBe(true);
    expect(phone.session).toBe(incoming);
    expect(phone.state.phase).toBe("active");
    expect.verifySteps(["queue dequeue:7", "accept"]);
});
