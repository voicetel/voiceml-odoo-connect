import {contains, onRpc} from "@web/../tests/web_test_helpers";
import {contractSDK, contractToken} from "./rtc_transport.esm";
import {describe, expect, test, waitFor} from "@odoo/hoot";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";
import {phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";

// The panel's two lines on the real, bundled SDK over an offline transport. A
// stand-in Device has none of the SDK's rules about a second call.
describe.current.tags("desktop");
defineMailModels();

const MENU = ".o_voiceml_webphone";
const NUMBER = "+16313530000";
const CALLER = "+12165285911";
const HOLD_AND_ANSWER = `${MENU} button[title='Hold this call and answer the other']`;
const SWITCH = `${MENU} button[title='Hold this call and go back to the other']`;
const OTHER = `${MENU} .o_voiceml_other_line`;

/** Waits for a change that has no selector to wait for. */
async function until(condition) {
    for (let attempt = 0; attempt < 100 && !condition(); attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
    expect(condition()).toBe(true);
}

/** The panel, registered through the SDK, with one answered call. */
async function mountWithCall(capabilities) {
    const {Device, transports} = await contractSDK(capabilities);
    phoneSDKs.add("contract", async () => ({Device}), {force: true});
    onRpc("res.users", "voiceml_phone_registration", () => ({
        sdk: "contract",
        token: contractToken(),
        held: false,
    }));
    onRpc("res.users", "voiceml_dial_number", ({args}) => args[0]);
    onRpc("res.users", "voiceml_phone_unread", () => 0);
    onRpc("res.users", "voiceml_phone_queues", () => []);
    onRpc("voiceml.call", "action_browser_call", ({args}) => ({
        ticket: "t".repeat(32),
        to: args[0],
    }));
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    const [transport] = transports;
    await phone.dial(NUMBER);
    const first = {call: phone.session, wire: transport.calls[0]};
    first.wire.open();
    await until(() => phone.canControl);
    return {phone, transport, first};
}

test("hold and answer keeps the first caller on hold", async () => {
    const {phone, transport, first} = await mountWithCall();
    const wire = transport.ring(CALLER);
    await contains(HOLD_AND_ANSWER).click();
    await until(() => phone.state.phase === "active" && phone.session !== first.call);
    const second = phone.session;
    await waitFor(`${OTHER}:contains(${NUMBER})`);
    expect(first.call.status()).toBe("open");
    expect(first.call.isOnHold()).toBe(true);
    expect(first.wire.log).toEqual(["hold:true"]);
    // And back again: one party hears the user at a time
    await contains(SWITCH).click();
    await until(() => phone.session === first.call && !phone.state.pending);
    expect(first.call.isOnHold()).toBe(false);
    expect(second.isOnHold()).toBe(true);
    expect(phone.state.onHold).toBe(false);
    // The line on screen ends: the other is still there, on hold
    first.wire.end();
    await until(() => phone.session === second);
    expect(phone.state.onHold).toBe(true);
    expect(wire.log).toEqual(["accept", "hold:true"]);
});

test("hold and dial places a second call beside the first", async () => {
    const {phone, transport, first} = await mountWithCall();
    await contains(`${MENU} button[title='Hold and dial another call']`).click();
    await waitFor(OTHER);
    await phone.dial(CALLER);
    expect(transport.calls).toHaveLength(2);
    expect(phone.state.remote).toBe(CALLER);
    transport.calls[1].open();
    await until(() => phone.canControl);
    expect(first.call.isOnHold()).toBe(true);
    expect(first.call.status()).toBe("open");
});

test("a consultation is placed, and hanging it up brings the caller back", async () => {
    const {phone, transport, first} = await mountWithCall();
    await phone.consultWith({number: CALLER});
    expect(transport.calls).toHaveLength(2);
    transport.calls[1].open();
    await until(() => phone.canControl);
    expect(phone.consultCall).toBe(phone.session);
    await contains(`${MENU} button[title='Hang up']`).click();
    await until(() => phone.session === first.call && !phone.state.onHold);
    expect(first.call.isOnHold()).toBe(false);
    expect(first.call.status()).toBe("open");
});

test("a consultation that cannot be placed brings the caller back", async () => {
    const {phone, transport, first} = await mountWithCall();
    transport.refusal = new Error("no microphone");
    await phone.consultWith({number: CALLER});
    await until(() => phone.session === first.call && !phone.state.onHold);
    expect(first.call.isOnHold()).toBe(false);
    expect(OTHER).toHaveCount(0);
});

test("a refused switch leaves both lines, and what is shown, as they were", async () => {
    const {phone, transport, first} = await mountWithCall();
    transport.ring(CALLER);
    await contains(HOLD_AND_ANSWER).click();
    await waitFor(SWITCH);
    await until(() => phone.canControl);
    const second = phone.session;
    first.wire.refuseHold = true;
    await contains(SWITCH).click();
    await until(() => !phone.state.pending);
    expect(phone.session).toBe(second);
    expect(second.isOnHold()).toBe(false);
    expect(phone.state.onHold).toBe(false);
    expect(first.call.isOnHold()).toBe(true);
});

test("a refused hold leaves the waiting call ringing and the first call up", async () => {
    const {phone, transport, first} = await mountWithCall();
    transport.ring(CALLER);
    first.wire.refuseHold = true;
    await contains(HOLD_AND_ANSWER).click();
    await until(() => !phone.state.pending);
    expect(phone.session).toBe(first.call);
    expect(first.call.status()).toBe("open");
    expect(Boolean(phone.waiting)).toBe(true);
    expect(transport.calls[1].log).toEqual([]);
});

test("a caller who gives up as they are answered brings the first back", async () => {
    const {phone, transport, first} = await mountWithCall();
    const wire = transport.ring(CALLER);
    // They hang up while the first call is being held
    const hold = first.wire.hold.bind(first.wire);
    first.wire.hold = async (onHold) => {
        await hold(onHold);
        wire.emit("closed", {cause: "cancel"});
    };
    await contains(HOLD_AND_ANSWER).click();
    await until(() => phone.session === first.call && !phone.state.pending);
    // Nobody is left ringing, and the first caller is back off hold
    expect(wire.log).toEqual([]);
    expect(phone.waiting).toBe(null);
    expect(OTHER).toHaveCount(0);
    expect(first.call.status()).toBe("open");
    expect(first.call.isOnHold()).toBe(false);
    expect(phone.state.onHold).toBe(false);
});
