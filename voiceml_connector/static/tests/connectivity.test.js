import {CALLER, MENU, NUMBER, gone, mountWithCall, ready, until} from "./rtc_panel.esm";
import {describe, expect, test, waitFor} from "@odoo/hoot";
import {contains} from "@web/../tests/web_test_helpers";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

// A call whose connection is lost, on the real SDK over an offline transport.
describe.current.tags("desktop");
defineMailModels();

const BANNER = `${MENU} .o_voiceml_reconnecting`;
const OTHER = `${MENU} .o_voiceml_other_line`;
const button = (title) => `${MENU} button[title='${title}']`;

function lose(VoiceML, wire) {
    wire.emit("reconnecting", VoiceML.voiceMLError(53405, "media"));
}

test("a lost connection shows, and the call comes back as it was", async () => {
    const {VoiceML, phone, first} = await mountWithCall();
    await contains(button("Mute")).click();
    lose(VoiceML, first.wire);
    await waitFor(BANNER);
    expect(phone.session).toBe(first.call);
    // What needs the other party waits; Mute and Hang up do not
    expect(button("Hold")).not.toBeEnabled();
    expect(button("Mute")).toBeEnabled();
    expect(button("Hang up")).toBeEnabled();
    // Told again for each failed attempt: still one call, one banner
    lose(VoiceML, first.wire);
    expect(BANNER).toHaveCount(1);
    // Unmuted meanwhile, by a headset say: the panel follows the call
    first.wire.muted = false;
    first.wire.emit("reconnected");
    await ready(phone);
    await gone(BANNER);
    expect(phone.state.muted).toBe(false);
    expect(phone.state.phase).toBe("active");
});

test("a call on hold is still on hold once its connection is back", async () => {
    const {VoiceML, phone, first} = await mountWithCall();
    await contains(button("Hold")).click();
    await until(() => phone.state.onHold);
    lose(VoiceML, first.wire);
    await waitFor(BANNER);
    first.wire.emit("reconnected");
    await ready(phone);
    expect(phone.state.onHold).toBe(true);
    await contains(button("Hold")).click();
    await until(() => !phone.state.onHold);
    expect(first.wire.log).toEqual(["hold:true", "hold:false"]);
});

test("a connection lost for good ends the call, and says why", async () => {
    const {VoiceML, phone, first, notices} = await mountWithCall();
    lose(VoiceML, first.wire);
    await waitFor(BANNER);
    first.wire.emit("closed", {
        cause: "hangup",
        error: VoiceML.voiceMLError(53405, "media"),
        localMediaFailure: true,
    });
    await until(() => !phone.session);
    await gone(BANNER);
    expect(notices).toHaveLength(1);
    expect(notices[0]).toMatch(/audio could not be connected/);
});

test("an error that does not end the call leaves it on screen", async () => {
    const {VoiceML, phone, first, notices} = await mountWithCall();
    first.wire.emit("error", VoiceML.voiceMLError(31000, "a tone was not sent"));
    await until(() => notices.length === 1);
    expect(notices[0]).toMatch(/reported a problem/);
    expect(phone.session).toBe(first.call);
    expect(phone.canControl).toBe(true);
    // The far side's refusal does end it, told once
    first.wire.end(VoiceML.voiceMLError(31486, "busy"));
    await until(() => !phone.session && notices.length === 2);
    expect(notices[1]).toMatch(/could not complete/);
});

test("the line on hold reconnects on its own banner", async () => {
    const {VoiceML, phone, transport, first} = await mountWithCall();
    transport.ring(CALLER);
    await contains(button("Hold this call and answer the other")).click();
    await until(() => phone.canControl && phone.session !== first.call);
    const second = phone.session;
    lose(VoiceML, first.wire);
    await waitFor(`${OTHER} .o_voiceml_other_reconnecting`);
    expect(BANNER).toHaveCount(0);
    expect(button("Hold this call and go back to the other")).not.toBeEnabled();
    expect(phone.canControl).toBe(true);
    first.wire.emit("reconnected");
    await gone(`${OTHER} .o_voiceml_other_reconnecting`);
    expect(phone.session).toBe(second);
    // Lost for good: the line goes, the call on screen does not
    first.wire.end();
    await until(() => !phone.other);
    expect(phone.session).toBe(second);
});

test("late events of an earlier call change nothing", async () => {
    const {VoiceML, phone, transport, first, notices} = await mountWithCall();
    await contains(button("Hang up")).click();
    await until(() => !phone.session);
    await phone.dial(NUMBER);
    transport.calls[1].open();
    await until(() => phone.canControl);
    const second = phone.session;
    lose(VoiceML, first.wire);
    first.wire.emit("reconnected");
    first.wire.emit("error", VoiceML.voiceMLError(53405, "late"));
    // Even had the SDK passed them on
    phone.setReconnecting(first.call, true);
    await phone.onCallError(first.call, {code: 53405});
    expect(phone.session).toBe(second);
    expect(phone.state.reconnecting).toBe(false);
    expect(notices).toEqual([]);
});
