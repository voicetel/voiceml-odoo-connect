import {advanceTime, describe, expect, test, waitFor, waitUntil} from "@odoo/hoot";
import {codecModifier, makeUserAgent} from "@voiceml_connector/webphone/sip.esm";
import {
    contains,
    mountView,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {loadJS} from "@web/core/assets";
import {makeMockEnv} from "@web/../tests/_framework/env_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";
import {registry} from "@web/core/registry";
import {user} from "@web/core/user";

describe.current.tags("desktop");
defineMailModels();

const SYSTRAY = "voiceml_connector.webphone";
const arch = `<form><field name="phone" widget="phone"/></form>`;

// The same test number as stored by a user in national format, and with an
// extension suffix the browser phone cannot dial.
const NATIONAL = "(631) 353-0000";
const WITH_EXTENSION = "+16313530000 ext. 12";
const DIALABLE = {
    "+16313530000": "+16313530000",
    [NATIONAL]: "+16313530000",
    101: "101",
};

async function mountPartner(phone = "+16313530000", readonly = true) {
    const pyEnv = await startServer();
    const resId = pyEnv["res.partner"].create({name: "Dest", phone});
    await mountView({
        type: "form",
        resModel: "res.partner",
        resId,
        readonly,
        arch,
    });
}

test("VoiceML call button places a click-to-call", async () => {
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(args[0]);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner();
    expect(".o_field_phone_voiceml").toHaveCount(1);
    await contains(".o_field_phone_voiceml").click();
    expect.verifySteps(["+16313530000"]);
});

test("VoiceML call button renders once in an editable form", async () => {
    onRpc("has_group", () => true);
    await mountPartner("+16313530000", false);
    expect(".o_field_phone_voiceml").toHaveCount(1);
});

test("VoiceML call button renders once per row in a list", async () => {
    onRpc("has_group", () => true);
    const pyEnv = await startServer();
    pyEnv["res.partner"].create({name: "Dest", phone: "+16313530000"});
    await mountView({
        type: "list",
        resModel: "res.partner",
        domain: [["name", "=", "Dest"]],
        arch: `<list><field name="phone" widget="phone"/></list>`,
    });
    expect(".o_data_row").toHaveCount(1);
    expect(".o_data_row .o_field_phone_voiceml").toHaveCount(1);
});

test("VoiceML call button is hidden without the VoiceML User group", async () => {
    onRpc("has_group", () => false);
    await mountPartner();
    expect(".o_field_phone a.o_form_uri").toHaveCount(1);
    expect(".o_field_phone_voiceml").toHaveCount(0);
});

function fakeSIP() {
    const created = [];
    // Tests flip these to drive the fake stack.
    const behavior = {
        microphoneDenied: false,
        referRefused: false,
        rejectPasswords: [],
        stopped: 0,
    };
    const SessionState = {
        Initial: "Initial",
        Established: "Established",
        Terminated: "Terminated",
    };
    const RegistererState = {Unregistered: "Unregistered"};
    class FakeSession {
        constructor(agent, target) {
            this.state = SessionState.Initial;
            this.request = {callId: "call-id-1"};
            this.stateChange = {
                addListener: (listener) => (this.onStateChange = listener),
            };
            this.remoteIdentity = {uri: target};
            this.sessionDescriptionHandler = {
                remoteMediaStream: new MediaStream(),
                enableSenderTracks: (enable) => expect.step(`mic:${enable}`),
                sendDtmf: (digits) => {
                    expect.step(`dtmf:${digits}`);
                    return true;
                },
            };
        }
        async invite(options) {
            if (options) {
                expect.step(`hold:${options.sessionDescriptionHandlerOptions.hold}`);
                options.requestDelegate.onAccept();
            } else if (behavior.microphoneDenied) {
                throw new Error("Permission denied");
            } else {
                expect.step(`dial:${this.remoteIdentity.uri.user}`);
            }
        }
        async refer(target, {requestDelegate}) {
            expect.step(`refer:${target.user}`);
            if (behavior.referRefused) {
                requestDelegate.onReject({message: {statusCode: 603}});
            } else {
                requestDelegate.onAccept({message: {statusCode: 202}});
            }
        }
        async dispose() {
            this.change(SessionState.Terminated);
        }
        change(state) {
            this.state = state;
            this.onStateChange?.(state);
        }
        async accept() {
            this.change(SessionState.Established);
        }
        async reject({statusCode} = {}) {
            expect.step(`reject:${statusCode || 480}`);
            this.change(SessionState.Terminated);
        }
        async cancel() {
            this.change(SessionState.Terminated);
        }
        async bye() {
            this.change(SessionState.Terminated);
        }
    }
    class FakeUserAgent {
        static makeURI(uri) {
            return {uri, user: uri.slice(4).split("@")[0]};
        }
        constructor(config) {
            this.config = config;
            created.push(config);
        }
        async start() {
            this.connected = true;
            await this.delegate.onConnect();
        }
        isConnected() {
            return this.connected;
        }
        async reconnect() {
            expect.step("reconnect");
            await this.start();
        }
        async stop() {
            behavior.stopped++;
            this.connected = false;
        }
    }
    class FakeRegisterer {
        stateChange = {addListener: (listener) => (this.onStateChange = listener)};
        constructor(agent) {
            this.agent = agent;
        }
        async register({requestDelegate}) {
            const password = this.agent.config.authorizationPassword;
            if (behavior.rejectPasswords.includes(password)) {
                expect.step(`register refused:${password}`);
                requestDelegate.onReject({message: {statusCode: 403}});
            } else {
                requestDelegate.onAccept();
            }
        }
    }
    return {
        behavior,
        created,
        UserAgent: FakeUserAgent,
        Registerer: FakeRegisterer,
        Inviter: FakeSession,
        RegistererState,
        SessionState,
    };
}

const CONFIG = {
    username: "101",
    password: "pw",
    domain: "sip.example.com",
    wss_url: "wss://sip.example.com:8443",
};

function mockPhoneConfig() {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    onRpc("res.users", "voiceml_webphone", () => CONFIG);
    onRpc("res.users", "voiceml_dial_number", ({args}) => DIALABLE[args[0]] || false);
    onRpc("voiceml.call", "action_track_browser_call", ({args}) => {
        expect.step(`track:${args.join(",")}`);
        return true;
    });
    return SIP;
}

async function mountPhone() {
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_status_dot.registered");
    return phone;
}

test("the bundled SIP.js exposes the phone's registration and call APIs", async () => {
    await loadJS("/voiceml_connector/static/lib/sip.js/sip.min.js");
    const agent = makeUserAgent({
        username: "101",
        password: "pw",
        domain: "sip.example.com",
        wss_url: "wss://sip.example.com:8443",
    });
    const {Inviter, Registerer, UserAgent} = globalThis.SIP;
    expect(new Registerer(agent)).toBeInstanceOf(Registerer);
    const target = UserAgent.makeURI("sip:101@sip.example.com");
    expect(new Inviter(agent, target)).toBeInstanceOf(Inviter);
    await agent.stop();
});

test("registered webphone takes phone-field calls and runs call controls", async () => {
    const SIP = mockPhoneConfig();
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", () =>
        expect.step("unexpected callback")
    );
    await mountPartner();
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_status_dot.registered");
    expect(SIP.created).toHaveLength(1);
    expect(SIP.created[0].uri.uri).toBe("sip:101@sip.example.com");
    expect(SIP.created[0].transportOptions.server).toBe("wss://sip.example.com:8443");
    await contains(".o_field_phone_voiceml").click();
    await waitFor(".o_voiceml_webphone .btn-danger[title='Hang up']");
    const session = phone.session;
    expect(phone.state.remote).toBe("+16313530000");
    session.change(SIP.SessionState.Established);
    expect(phone.audio.el.srcObject).toBe(
        session.sessionDescriptionHandler.remoteMediaStream
    );
    phone.toggleMute();
    await phone.toggleHold();
    await phone.toggleHold();
    phone.toggleMute();
    phone.press({currentTarget: {dataset: {digit: "1"}}});
    phone.hangup();
    expect(phone.session).toBe(null);
    expect(phone.audio.el.srcObject).toBe(null);
    expect.verifySteps([
        "dial:+16313530000",
        "track:call-id-1,+16313530000,false",
        "mic:false",
        "hold:true",
        "mic:false",
        "hold:false",
        "mic:false",
        "mic:true",
        "dtmf:1",
    ]);
});

test("webphone opens for an incoming call and rejects a second caller", async () => {
    const SIP = mockPhoneConfig();
    const phone = await mountWithCleanup(Webphone);
    const invitation = new SIP.Inviter(phone.agent, {user: "+16313530000"});
    phone.incoming(invitation);
    expect(phone.state.open).toBe(true);
    phone.incoming(new SIP.Inviter(phone.agent, {user: "101"}));
    await contains(".o_voiceml_webphone .btn-success").click();
    expect(phone.state.phase).toBe("active");
    invitation.change(SIP.SessionState.Terminated);
    expect(phone.state.phase).toBe(null);
    expect.verifySteps(["reject:486"]);
});

test("webphone recovers registration after the SIP transport drops", async () => {
    mockPhoneConfig();
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_status_dot.registered");
    phone.agent.connected = false;
    phone.agent.delegate.onDisconnect();
    expect(phone.state.status).toBe("failed");
    await advanceTime(2000);
    await waitFor(".o_voiceml_status_dot.registered");
    expect.verifySteps(["reconnect"]);
});

test("a national number is dialed and tracked in E.164", async () => {
    mockPhoneConfig();
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", () =>
        expect.step("unexpected callback")
    );
    await mountPartner(NATIONAL);
    const phone = await mountPhone();
    await contains(".o_field_phone_voiceml").click();
    await waitFor(".o_voiceml_webphone .btn-danger[title='Hang up']");
    expect(phone.state.remote).toBe("+16313530000");
    await expect.waitForSteps([
        "dial:+16313530000",
        "track:call-id-1,+16313530000,false",
    ]);
});

test("a number the browser phone cannot dial falls back to the callback", async () => {
    mockPhoneConfig();
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(`callback:${args[0]}`);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner(WITH_EXTENSION);
    const phone = await mountPhone();
    await contains(".o_field_phone_voiceml").click();
    await expect.waitForSteps([`callback:${WITH_EXTENSION}`]);
    expect(phone.session).toBe(null);
});

test("the keypad normalizes a number and refuses an unusable one", async () => {
    mockPhoneConfig();
    const phone = await mountPhone();
    await contains(".o_voiceml_webphone input").edit(WITH_EXTENSION);
    await contains(".o_voiceml_webphone button[title='Dial']").click();
    await waitFor(".o_notification:contains(Enter a phone number or extension.)");
    expect(phone.session).toBe(null);
    await contains(".o_voiceml_webphone input").edit(NATIONAL);
    await contains(".o_voiceml_webphone button[title='Dial']").click();
    await expect.waitForSteps([
        "dial:+16313530000",
        "track:call-id-1,+16313530000,false",
    ]);
});

test("an older server without number normalization still dials", async () => {
    mockPhoneConfig();
    onRpc("res.users", "voiceml_dial_number", () => {
        throw new Error("no such method");
    });
    const phone = await mountPhone();
    await phone.dialFromField("+1 631-353-0000");
    await expect.waitForSteps([
        "dial:+16313530000",
        "track:call-id-1,+16313530000,false",
    ]);
});

test("a call that never starts is not queued for logging", async () => {
    const SIP = mockPhoneConfig();
    SIP.behavior.microphoneDenied = true;
    const phone = await mountPhone();
    expect(await phone.dialFromField("+16313530000")).toBe(true);
    await waitFor(
        ".o_notification:contains(The phone could not complete the call action.)"
    );
    expect(phone.session).toBe(null);
    expect.verifySteps([]);
});

test("a rotated password is fetched again and registration recovers", async () => {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    SIP.behavior.rejectPasswords = ["old"];
    let password = "old";
    onRpc("res.users", "voiceml_webphone", () => {
        expect.step(`config:${password}`);
        const config = {...CONFIG, password};
        password = "pw";
        return config;
    });
    await mountPhone();
    expect(SIP.created).toHaveLength(2);
    expect(SIP.behavior.stopped).toBe(1);
    expect.verifySteps(["config:old", "register refused:old", "config:pw"]);
});

test("a password refused twice stops retrying until the user retries", async () => {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    SIP.behavior.rejectPasswords = ["pw"];
    onRpc("res.users", "voiceml_webphone", () => {
        expect.step("config");
        return CONFIG;
    });
    const refusedTwice = [
        "config",
        "register refused:pw",
        "config",
        "register refused:pw",
    ];
    const phone = await mountWithCleanup(Webphone);
    await expect.waitForSteps(refusedTwice);
    expect(phone.state.error).toBe(
        "The phone server refused your extension's password. Ask an administrator to check the extension, then retry."
    );
    await advanceTime(300000);
    expect.verifySteps([]);
    // Opening the phone is a deliberate action: it tries once more.
    await contains(".o_voiceml_webphone > button").click();
    await expect.waitForSteps(refusedTwice);
    await waitFor(".o_voiceml_webphone .alert-danger");
    expect(".o_voiceml_status_dot").toHaveClass("failed");
    await advanceTime(300000);
    expect.verifySteps([]);
    SIP.behavior.rejectPasswords = [];
    await contains(".o_voiceml_webphone .alert-danger button").click();
    await waitFor(".o_voiceml_status_dot.registered");
    expect(".o_voiceml_webphone .alert-danger").toHaveCount(0);
    expect.verifySteps(["config"]);
});

test("a failed configuration request is retried with backoff", async () => {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    let failures = 2;
    onRpc("res.users", "voiceml_webphone", () => {
        if (failures-- > 0) {
            expect.step("config failed");
            throw new Error("server restarting");
        }
        expect.step("config");
        return CONFIG;
    });
    const phone = await mountWithCleanup(Webphone);
    await expect.waitForSteps(["config failed"]);
    expect(phone.state.status).toBe("loading");
    await advanceTime(2000);
    await expect.waitForSteps(["config failed"]);
    await advanceTime(2000);
    expect.verifySteps([]);
    await advanceTime(2000);
    await expect.waitForSteps(["config"]);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_status_dot.registered");
});

async function activeCall(SIP) {
    const phone = await mountPhone();
    await phone.dialFromField("+16313530000");
    phone.session.change(SIP.SessionState.Established);
    await expect.waitForSteps([
        "dial:+16313530000",
        "track:call-id-1,+16313530000,false",
    ]);
    await contains(".o_voiceml_webphone input").edit("101");
    return phone;
}

test("an accepted blind transfer ends our leg and resets the phone", async () => {
    const SIP = mockPhoneConfig();
    const phone = await activeCall(SIP);
    await contains(".o_voiceml_webphone button[title='Transfer']").click();
    await expect.waitForSteps(["refer:101"]);
    expect(phone.session).toBe(null);
    expect(phone.state.phase).toBe(null);
    expect(phone.state.entry).toBe("");
});

test("a refused blind transfer keeps the call", async () => {
    const SIP = mockPhoneConfig();
    SIP.behavior.referRefused = true;
    const phone = await activeCall(SIP);
    await contains(".o_voiceml_webphone button[title='Transfer']").click();
    await expect.waitForSteps(["refer:101"]);
    await waitFor(".o_notification:contains(The transfer was refused.)");
    expect(phone.state.phase).toBe("active");
    expect(phone.session).not.toBe(null);
});

test("closing the phone stops the agent, the call and the retry timer", async () => {
    const SIP = mockPhoneConfig();
    const phone = await activeCall(SIP);
    const agent = phone.agent;
    agent.delegate.onDisconnect();
    expect(phone.retryTimer).not.toBe(null);
    phone.stop();
    expect(SIP.behavior.stopped).toBe(1);
    expect(agent.connected).toBe(false);
    expect(phone.session).toBe(null);
    expect(phone.audio.el.srcObject).toBe(null);
    expect(phone.retryTimer).toBe(null);
    await advanceTime(120000);
    expect.verifySteps([]);
});

test("the phone icon is registered only for a user with an extension", async () => {
    mockPhoneConfig();
    await makeMockEnv();
    await waitUntil(() => registry.category("systray").contains(SYSTRAY));
    expect(registry.category("systray").contains(SYSTRAY)).toBe(true);
});

test("a user without an extension gets no phone icon", async () => {
    patchWithCleanup(globalThis, {SIP: fakeSIP()});
    onRpc("res.users", "voiceml_webphone", () => {
        expect.step("config");
        return {};
    });
    const env = await makeMockEnv();
    await env.services.voiceml_webphone.getConfig();
    expect(registry.category("systray").contains(SYSTRAY)).toBe(false);
    expect.verifySteps(["config"]);
});

test("a portal user is never asked for a phone configuration", async () => {
    patchWithCleanup(globalThis, {SIP: fakeSIP()});
    patchWithCleanup(user, {isInternalUser: false});
    onRpc("res.users", "voiceml_webphone", () => expect.step("config"));
    const env = await makeMockEnv();
    expect(await env.services.voiceml_webphone.getConfig()).toBe(false);
    expect(registry.category("systray").contains(SYSTRAY)).toBe(false);
    expect.verifySteps([]);
});

test("webphone can find a contact and dial from favorites", async () => {
    mockPhoneConfig();
    onRpc("res.partner", "search_read", () => [
        {id: 1, display_name: "Test Contact", phone_sanitized: "+16313530000"},
    ]);
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await contains("button:contains(Contacts and favorites)").click();
    await contains("input[aria-label='Find a contact']").edit("Test");
    await contains("button:contains(Search)").click();
    await contains("button[title='Toggle favorite']").click();
    await contains("button:contains(+16313530000)").click();
    expect(phone.state.remote).toBe("+16313530000");
    await expect.waitForSteps([
        "dial:+16313530000",
        "track:call-id-1,+16313530000,false",
    ]);
});

test("webphone is unconfigured without an extension", async () => {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    onRpc("res.users", "voiceml_webphone", () => ({}));
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_webphone .text-muted");
    expect(phone.state.status).toBe("unconfigured");
    expect(SIP.created).toHaveLength(0);
});

test("webphone codec modifier prefers opus, PCMU, PCMA and CN", async () => {
    const sdp = [
        "v=0",
        "m=audio 9 UDP/TLS/RTP/SAVPF 111 0 8 9 13 101",
        "a=rtpmap:111 opus/48000/2",
        "a=fmtp:111 minptime=10",
        "a=rtpmap:0 PCMU/8000",
        "a=rtpmap:8 PCMA/8000",
        "a=rtpmap:9 G722/8000",
        "a=rtpmap:13 CN/8000",
        "a=rtpmap:101 telephone-event/8000",
    ].join("\r\n");
    const result = await codecModifier({sdp, type: "offer"});
    expect(result.sdp.includes("m=audio 9 UDP/TLS/RTP/SAVPF 111 0 8 13 101")).toBe(
        true
    );
    expect(result.sdp.includes("G722")).toBe(false);
    expect(result.sdp.includes("minptime=10;useinbandfec=1")).toBe(true);
});
