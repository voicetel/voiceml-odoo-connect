import {phoneSDKs} from "./sdk.esm";

/**
 * A phone for practice: a Device and Calls that behave as the providers' SDKs
 * do for the panel, in this page only. Nothing reaches a provider or Odoo's
 * server; a practice call is never in the call log.
 */
const PRACTICE_CALLER = "+15005550006";
// How long a practice call rings before the other party answers
const ANSWER_AFTER = 1500;
let calls = 0;

function practiceSid() {
    calls++;
    return `CApractice${String(calls).padStart(22, "0")}`;
}

class Emitter {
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

export class PracticeCall extends Emitter {
    constructor(parameters, customParameters = {}) {
        super();
        this.parameters = parameters;
        this.customParameters = customParameters;
        this.muted = false;
        this.ended = false;
    }
    accept() {
        this.emit("accept", this);
    }
    reject() {
        this.end("reject");
    }
    ignore() {
        // Left to ring elsewhere, as an SDK does: nothing else rings here.
    }
    disconnect() {
        this.end("disconnect");
    }
    end(event) {
        if (!this.ended) {
            this.ended = true;
            clearTimeout(this.timer);
            this.emit(event, this);
        }
    }
    mute(muted = true) {
        this.muted = muted;
    }
    isMuted() {
        return this.muted;
    }
    sendDigits() {
        // Tones reach nobody in practice.
    }
    async hold(onHold) {
        this.onHold = onHold;
    }
}

export class PracticeDevice extends Emitter {
    static practice = true;
    constructor(token, options) {
        super();
        this.token = token;
        this.options = options;
    }
    async register() {
        this.emit("registered");
    }
    /** An outgoing practice call: it rings, then the other party answers. */
    async connect({params}) {
        const call = new PracticeCall({}, params);
        call.timer = setTimeout(() => {
            if (!call.ended) {
                call.parameters = {CallSid: practiceSid()};
                call.emit("ringing", false);
                call.timer = setTimeout(
                    () => !call.ended && call.accept(),
                    ANSWER_AFTER
                );
            }
        }, 200);
        return call;
    }
    /** A practice caller rings this device. */
    simulateIncoming(from = PRACTICE_CALLER) {
        const call = new PracticeCall({From: from, CallSid: practiceSid()});
        this.emit("incoming", call);
        return call;
    }
    updateToken(token) {
        this.token = token;
    }
    destroy() {
        this.destroyed = true;
    }
}

phoneSDKs.add("practice", async () => ({Device: PracticeDevice}));

/** What the panel registers with in practice: no token Odoo signed, no slots. */
export const PRACTICE_REGISTRATION = {
    sdk: "practice",
    token: "practice",
    held: false,
    recording: "off",
    park_slots: 0,
    own_phone: false,
};
export const PRACTICE_TICKET = "practice";
