import {SIP_CAPABILITIES, contractSDK, contractToken} from "./rtc_transport.esm";
import {describe, expect, globals, test} from "@odoo/hoot";

describe.current.tags("desktop");

const OPTIONS = {logLevel: "silent", allowIncomingWhileBusy: true};
const NUMBER = "+16313530000";
const CALLER = "+12165285911";

/** A registered device of the real SDK over the contract transport. */
async function registered(capabilities) {
    const {VoiceML, Device, transports} = await contractSDK(capabilities);
    const device = new Device(contractToken(), OPTIONS);
    const [transport] = transports;
    const events = [];
    for (const name of ["registering", "registered", "unregistered", "incoming"]) {
        device.on(name, () => events.push(name));
    }
    device.on("error", (error) => events.push(`error:${error.code}`));
    await device.register();
    return {VoiceML, Device, device, transport, events};
}

/** An outgoing call the far side answered: the SDK's call and its wire. */
async function openCall(device, transport) {
    const call = await device.connect({params: {To: NUMBER, Ticket: "t"}});
    const wire = transport.calls.at(-1);
    wire.open();
    return {call, wire};
}

function record(call) {
    const events = [];
    for (const name of ["accept", "disconnect", "cancel", "reconnected"]) {
        call.on(name, () => events.push(name));
    }
    for (const name of ["reconnecting", "error"]) {
        call.on(name, (error) => events.push(`${name}:${error.code}`));
    }
    call.on("mute", (muted) => events.push(`mute:${muted}`));
    return events;
}

test("the loaded SDK is the release VERSION names", async () => {
    const {VoiceML} = await contractSDK();
    const response = await globals.fetch(
        "/voiceml_connector/static/lib/voiceml-rtc/VERSION"
    );
    const version = (await response.text()).trim();
    expect(version).toMatch(/^\d+\.\d+\.\d+$/);
    expect(VoiceML.VERSION).toBe(version);
    expect(VoiceML.Device.version).toBe(version);
    expect(VoiceML.Device.packageName).toBe("@voicetel.com/voiceml-rtc");
});

test("Device, Call and audio have what the panel uses", async () => {
    const {VoiceML, device} = await registered();
    for (const name of [
        ...["register", "connect", "updateToken", "destroy", "on"],
        ...["connectAdditional", "answerWaiting", "swapCall"],
    ]) {
        expect(typeof device[name]).toBe("function", {message: `Device.${name}`});
    }
    for (const name of [
        ...["accept", "reject", "ignore", "disconnect", "mute", "isMuted"],
        ...["sendDigits", "hold", "isOnHold", "status", "on"],
    ]) {
        expect(typeof VoiceML.Call.prototype[name]).toBe("function", {
            message: `Call.${name}`,
        });
    }
    const {audio} = device;
    for (const name of [
        ...["incoming", "setAudioConstraints", "unsetAudioConstraints"],
        ...["refresh", "on"],
    ]) {
        expect(typeof audio[name]).toBe("function", {message: `audio.${name}`});
    }
    for (const name of ["speakerDevices", "ringtoneDevices"]) {
        expect(typeof audio[name].set).toBe("function");
        expect(typeof audio[name].test).toBe("function");
    }
    expect(audio.availableOutputDevices).toBeInstanceOf(Map);
    expect(typeof audio.isOutputSelectionSupported).toBe("boolean");
});

test("registration, a new token, and signing out", async () => {
    const {device, transport, events} = await registered();
    expect(events).toEqual(["registering", "registered"]);
    expect(device.state).toBe("registered");
    const token = contractToken({lifetime: 7200});
    device.updateToken(token);
    expect(transport.tokens.at(-1)).toBe(token);
    device.destroy();
    expect(device.state).toBe("destroyed");
    expect(transport.destroyed).toBe(true);
});

test("a refused registration rejects, and is an error of the device", async () => {
    const {VoiceML, Device, transports} = await contractSDK();
    const device = new Device(contractToken(), OPTIONS);
    const codes = [];
    device.on("error", (error) => codes.push(error.code));
    transports[0].refusal = VoiceML.voiceMLError(31205, "expired");
    await expect(device.register()).rejects.toThrow();
    expect(codes).toEqual([31205]);
    expect(device.state).toBe("unregistered");
});

test("an outgoing call: parameters, tones, mute, hold, and hanging up", async () => {
    const {device, transport} = await registered();
    const call = await device.connect({params: {To: NUMBER, Ticket: "ticket"}});
    const [wire] = transport.calls;
    const events = record(call);
    expect(Object.fromEntries(wire.customParameters)).toEqual({
        To: NUMBER,
        Ticket: "ticket",
    });
    // The provider names the leg with its answer, not before
    expect(call.parameters.CallSid).toBe(undefined);
    wire.open();
    expect(call.parameters.CallSid).toMatch(/^CA\d{32}$/);
    expect(call.status()).toBe("open");
    call.sendDigits("1");
    call.mute(true);
    expect(call.isMuted()).toBe(true);
    await call.hold(true);
    expect(call.isOnHold()).toBe(true);
    await call.hold(false);
    call.disconnect();
    expect(call.status()).toBe("closed");
    expect(wire.log).toEqual([
        "digits:1",
        "mute:true",
        "hold:true",
        "hold:false",
        "disconnect",
    ]);
    expect(events).toEqual(["accept", "mute:true", "disconnect"]);
});

test("an incoming call is answered; one its caller gives up on is cancelled", async () => {
    const {device, transport, events} = await registered();
    let call = null;
    device.on("incoming", (incoming) => {
        call = incoming;
    });
    const wire = transport.ring(CALLER);
    expect(events.at(-1)).toBe("incoming");
    expect(call.parameters.From).toBe(CALLER);
    expect(call.status()).toBe("pending");
    const answered = record(call);
    call.accept();
    await Promise.resolve();
    expect(answered).toEqual(["accept"]);
    wire.end();
    expect(answered).toEqual(["accept", "disconnect"]);
    const given = transport.ring(CALLER);
    const cancelled = record(call);
    given.emit("closed", {cause: "cancel"});
    expect(cancelled).toEqual(["cancel"]);
});

test("a refused hold rejects and leaves the call off hold", async () => {
    const {device, transport} = await registered();
    const {call, wire} = await openCall(device, transport);
    const events = record(call);
    wire.refuseHold = true;
    await expect(call.hold(true)).rejects.toThrow();
    expect(call.isOnHold()).toBe(false);
    expect(call.status()).toBe("open");
    expect(events).toEqual([]);
});

test("errors: before the end when the far side failed, after it for media", async () => {
    const {VoiceML, device, transport} = await registered();
    let {call, wire} = await openCall(device, transport);
    let events = record(call);
    wire.end(VoiceML.voiceMLError(31486, "busy"));
    expect(events).toEqual(["error:31486", "disconnect"]);
    // The media failing for good ends the call first, and says why after
    ({call, wire} = await openCall(device, transport));
    events = record(call);
    wire.emit("closed", {
        cause: "hangup",
        error: VoiceML.voiceMLError(53405, "media"),
        localMediaFailure: true,
    });
    expect(events).toEqual(["disconnect", "error:53405"]);
});

test("an error that does not end the call leaves it open", async () => {
    const {VoiceML, device, transport} = await registered();
    const {call, wire} = await openCall(device, transport);
    const events = record(call);
    wire.emit("error", VoiceML.voiceMLError(31000, "a tone was not sent"));
    expect(events).toEqual(["error:31000"]);
    expect(call.status()).toBe("open");
});

test("a connection lost and restored keeps the call", async () => {
    const {VoiceML, device, transport} = await registered();
    const {call, wire} = await openCall(device, transport);
    const events = record(call);
    wire.emit("reconnecting", VoiceML.voiceMLError(53405, "media"));
    expect(call.status()).toBe("reconnecting");
    wire.emit("reconnected");
    expect(call.status()).toBe("open");
    expect(events).toEqual(["reconnecting:53405", "reconnected"]);
});

// The rule the two-line panel has to respect: connect() and accept() are for a
// device with one call, and a call on hold is still a call.

test("connect() is refused beside a call on hold; connectAdditional() is not", async () => {
    const {device, transport} = await registered();
    const {call} = await openCall(device, transport);
    await call.hold(true);
    await expect(device.connect({params: {To: CALLER}})).rejects.toThrow(
        /already active/
    );
    const result = await device.connectAdditional({params: {To: CALLER}});
    expect(result.status).toBe("ok");
    transport.calls.at(-1).open();
    expect(device.calls).toHaveLength(2);
    expect(call.isOnHold()).toBe(true);
    expect(call.status()).toBe("open");
});

test("accept() ends the call on hold; answerWaiting() keeps it", async () => {
    const {device, transport} = await registered();
    let waiting = null;
    device.on("incoming", (incoming) => {
        waiting = incoming;
    });
    const first = await openCall(device, transport);
    await first.call.hold(true);
    transport.ring(CALLER);
    waiting.accept();
    expect(first.call.status()).toBe("closed");
    expect(first.wire.log.at(-1)).toBe("disconnect");
    waiting.disconnect();

    const second = await openCall(device, transport);
    await second.call.hold(true);
    transport.ring(CALLER);
    const result = await device.answerWaiting(waiting);
    expect(result.status).toBe("ok");
    await Promise.resolve();
    expect(waiting.status()).toBe("open");
    expect(second.call.status()).toBe("open");
    expect(second.call.isOnHold()).toBe(true);
});

test("swapCall() switches lines, and undoes itself when one refuses", async () => {
    const {device, transport} = await registered();
    const first = await openCall(device, transport);
    const {value: second} = await device.connectAdditional({params: {To: CALLER}});
    const wire = transport.calls.at(-1);
    wire.open();
    expect(first.call.isOnHold()).toBe(true);
    await device.swapCall(first.call);
    expect(first.call.isOnHold()).toBe(false);
    expect(second.isOnHold()).toBe(true);
    wire.refuseHold = true;
    await expect(device.swapCall(second)).rejects.toThrow();
    expect(first.call.isOnHold()).toBe(false);
    expect(second.isOnHold()).toBe(true);
});

test("a transport without second calls says so and changes nothing", async () => {
    const {device, transport} = await registered({});
    expect(device.capabilities.multiCall.supported).toBe(false);
    const {call} = await openCall(device, transport);
    const result = await device.connectAdditional({params: {To: CALLER}});
    expect(result.status).toBe("unsupported");
    expect(call.isOnHold()).toBe(false);
    expect(device.calls).toHaveLength(1);
});

test("the SDK's own transport carries second calls", async () => {
    const {VoiceML} = await contractSDK();
    const device = new VoiceML.Device(contractToken(), OPTIONS);
    for (const name of Object.keys(SIP_CAPABILITIES)) {
        expect(device.capabilities[name].supported).toBe(true, {message: name});
    }
    device.destroy();
});
