import {describe, expect, test, waitFor} from "@odoo/hoot";
import {
    contains,
    mountView,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import "@voiceml_twilio_phone/webphone.esm";

describe.current.tags("desktop");
defineMailModels();

const arch = `<form><field name="phone" widget="phone"/></form>`;
const TICKET = "t".repeat(32);
const DESTINATION = "+16313530000";
const MENU = ".o_voiceml_webphone";
const REMOTE = `${MENU} .text-primary`;
const MUTE = `${MENU} button[title='Mute']`;

async function mountPartner() {
    const pyEnv = await startServer();
    const resId = pyEnv["res.partner"].create({
        name: "Dest",
        phone: DESTINATION,
    });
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

function fakeTwilio() {
    const created = [];
    class FakeCall {
        constructor(device, params) {
            this.device = device;
            this.parameters = params;
            this.listeners = {};
        }
        on(event, listener) {
            (this.listeners[event] ??= []).push(listener);
        }
        emit(event, ...args) {
            for (const listener of this.listeners[event] || []) {
                listener(...args);
            }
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
    class FakeDevice {
        constructor(token, options) {
            created.push(this);
            this.token = token;
            this.options = options;
            this.listeners = {};
        }
        on(event, listener) {
            (this.listeners[event] ??= []).push(listener);
        }
        emit(event, ...args) {
            for (const listener of this.listeners[event] || []) {
                listener(...args);
            }
        }
        async register() {
            this.emit("registered");
        }
        async connect({params}) {
            this.call = new FakeCall(this, params);
            return this.call;
        }
        updateToken(token) {
            this.token = token;
        }
        destroy() {
            this.destroyed = true;
        }
    }
    return {created, Device: FakeDevice};
}

// The component loads the SDK once, so every test has to share one stand-in.
const twilio = fakeTwilio();

function mockTwilio(token = "tok") {
    twilio.created.length = 0;
    patchWithCleanup(globalThis, {Twilio: twilio});
    onRpc("res.users", "voiceml_twilio_registration", () => ({
        provider: "twilio",
        token,
    }));
    // The connector asks the server for the number to dial, as for a SIP call
    onRpc("res.users", "voiceml_dial_number", ({args}) =>
        args[0].replace(/[^\d+]/g, "")
    );
    onRpc("voiceml.call", "action_twilio_browser_call", ({args}) => {
        expect.step(`ticket:${args[0]}:${args[1]}`);
        return {ticket: TICKET, to: DESTINATION};
    });
}

/** The phone panel, opened, once Twilio has registered the device. */
async function mountRegistered() {
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    expect(twilio.created).toHaveLength(1);
    return phone;
}

/** Counts the notifications the phone shows, as steps. */
function mockNotifications(phone) {
    const counter = {shown: 0};
    patchWithCleanup(phone.notification, {
        add: (message, options) => {
            counter.shown++;
            expect.step(`notify:${options.type || "info"}`);
        },
    });
    return counter;
}

const gone = (selector) => () => !document.querySelector(selector);
const enabled = (selector) => () => {
    const element = document.querySelector(selector);
    return element && !element.disabled;
};

test("Twilio webphone registers with the token and dials through the device", async () => {
    mockTwilio("signed-token");
    onRpc("voiceml.call", "action_click_to_call", () =>
        expect.step("unexpected callback")
    );
    const phone = await mountRegistered();
    expect(twilio.created[0].token).toBe("signed-token");
    phone.state.entry = "+1 631-353-0000";
    await phone.dialEntry();
    await waitFor(REMOTE);
    const call = phone.session;
    expect(call.parameters).toEqual({To: DESTINATION, Ticket: TICKET});
    expect(phone.state.remote).toBe(DESTINATION);
    expect(phone.state.twilio).toBe(true);
    expect(phone.state.entry).toBe("");
    call.emit("accept");
    expect(phone.state.phase).toBe("active");
    await until(enabled(MUTE));
    await contains(MUTE).click();
    await contains(`${MENU} [data-digit='1']`).click();
    await contains(`${MENU} button[title='Hang up']`).click();
    expect(phone.state.phase).toBe("ending");
    call.emit("disconnect");
    await until(gone(REMOTE));
    expect(phone.state.phase).toBe(null);
    expect(phone.state.twilio).toBe(false);
    // The number is normalized by Odoo before the ticket is asked for
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        "mute:true",
        "digits:1",
        "disconnect",
    ]);
});

test("with a registered device the Call button dials from the browser", async () => {
    mockTwilio();
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", () =>
        expect.step("unexpected callback")
    );
    await mountPartner();
    const phone = await mountRegistered();
    await contains(".o_field_phone_voiceml").click();
    await waitFor(REMOTE);
    expect(phone.state.remote).toBe(DESTINATION);
    phone.session.emit("accept");
    await until(enabled(MUTE));
    // Hold and blind transfer are SIP requests; a Twilio call has neither
    expect(document.querySelector(`${MENU} button[title='Transfer']`)).toBe(null);
    expect(
        document.querySelector(`${MENU} button[title='Hold or resume']`).disabled
    ).toBe(true);
    expect.verifySteps([`ticket:${DESTINATION}:false`]);
});

test("without a Twilio token the Call button falls back to click-to-call", async () => {
    onRpc("res.users", "voiceml_twilio_registration", () => ({
        provider: "twilio",
    }));
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_twilio_browser_call", () =>
        expect.step("unexpected ticket")
    );
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(`callback:${args[0]}`);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner();
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .text-muted`);
    expect(phone.state.status).toBe("unconfigured");
    expect(phone.twilioDevice).toBe(undefined);
    await contains(".o_field_phone_voiceml").click();
    expect.verifySteps([`callback:${DESTINATION}`]);
});

test("a call that cannot start is reported and leaves the phone free", async () => {
    mockTwilio();
    const phone = await mountRegistered();
    const notifications = mockNotifications(phone);
    phone.twilioDevice.connect = async () => {
        throw new Error("no microphone");
    };
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await until(() => notifications.shown === 1);
    expect(phone.session).toBe(null);
    expect(phone.state.status).toBe("registered");
    await until(gone(REMOTE));
    expect.verifySteps([`ticket:${DESTINATION}:false`, "notify:warning"]);
});

test("a Twilio call error clears the call and a device error takes the phone offline", async () => {
    mockTwilio();
    const phone = await mountRegistered();
    const device = phone.twilioDevice;
    const notifications = mockNotifications(phone);
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await waitFor(REMOTE);
    // The SDK reports a call error on the call and again on the device
    const first = phone.session;
    first.emit("error", {message: "error sent from gateway in hangup"});
    await until(gone(REMOTE));
    await until(() => notifications.shown === 1);
    expect(phone.state.twilio).toBe(false);
    expect(phone.state.status).toBe("registered");
    device.emit("error", {message: "error sent from gateway in hangup"}, first);
    expect(notifications.shown).toBe(1);
    // A second call fails the same way: one notification, the phone is free again
    phone.state.entry = DESTINATION;
    await phone.dialEntry();
    await waitFor(REMOTE);
    device.emit("error", {message: "the other side is busy"}, phone.session);
    await until(() => notifications.shown === 2);
    await until(gone(REMOTE));
    expect(phone.session).toBe(null);
    device.emit("error", {message: "token expired"});
    expect(phone.state.status).toBe("failed");
    await until(() => notifications.shown === 3);
    phone.stop();
    expect(device.destroyed).toBe(true);
    expect(phone.twilioDevice).toBe(null);
    expect.verifySteps([
        `ticket:${DESTINATION}:false`,
        "notify:warning",
        `ticket:${DESTINATION}:false`,
        "notify:warning",
        "notify:warning",
    ]);
});
