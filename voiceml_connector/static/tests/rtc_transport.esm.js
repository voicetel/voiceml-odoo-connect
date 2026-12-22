import {after} from "@odoo/hoot";
import {loadVoiceML} from "@voiceml_connector/webphone/sdk.esm";

/**
 * A deterministic transport under the real, bundled VoiceML RTC SDK. The
 * SDK's Device and Call run as they ship; only the wire is replaced, so a test
 * here checks the SDK's own rules, offline. Tests with a stand-in Device
 * (webphone.test.js) check the panel alone, and neither replaces a live call.
 */

let calls = 0;

/**
 * The bundle, once per page. Odoo's test runner removes the global it sets
 * after each test, while the browser does not run the script again.
 */
export async function realSDK() {
    const page = document.documentElement;
    globalThis.VoiceML ??= page.voicemlSDK;
    page.voicemlSDK = await loadVoiceML();
    return page.voicemlSDK;
}

/** A token the SDK can read. It is not signed: nothing here verifies it. */
export function contractToken({identity = "odoo_test_1_2", lifetime = 3600} = {}) {
    const part = (value) => btoa(JSON.stringify(value)).replace(/[=]+$/, "");
    const claims = {
        sub: `AC${"0".repeat(32)}`,
        exp: Math.floor(Date.now() / 1000) + lifetime,
        grants: {identity},
    };
    return `${part({alg: "HS256"})}.${part(claims)}.unsigned`;
}

/**
 * The two classes, made once the bundle is loaded: they extend its Emitter.
 *
 * @param {Object} VoiceML the bundle's namespace
 */
function makeClasses(VoiceML) {
    class ContractCall extends VoiceML.Emitter {
        codec = undefined;
        callerInfo = null;
        muted = false;
        held = false;
        log = [];

        constructor(parameters, customParameters = {}) {
            super();
            this.parameters = parameters;
            this.customParameters = new Map(Object.entries(customParameters));
        }
        /** The far side answers: the leg has its CallSid and its media. */
        open(sid = `CA${String(++calls).padStart(32, "0")}`) {
            this.parameters = {...this.parameters, CallSid: sid};
            this.emit("open");
        }
        /** The far side ends the call, with an error when it failed. */
        end(error) {
            this.emit("closed", {cause: "hangup", error});
        }
        async accept() {
            this.log.push("accept");
            this.emit("open");
        }
        reject() {
            this.log.push("reject");
        }
        ignore() {
            this.log.push("ignore");
        }
        disconnect() {
            this.log.push("disconnect");
        }
        mute(muted = true) {
            this.log.push(`mute:${muted}`);
            this.muted = muted;
        }
        isMuted() {
            return this.muted;
        }
        async sendDigits(digits) {
            this.log.push(`digits:${digits}`);
        }
        async hold(onHold = true) {
            this.log.push(`hold:${onHold}`);
            if (this.refuseHold) {
                throw new Error("491 Request Pending");
            }
            this.held = onHold;
        }
        isOnHold() {
            return this.held;
        }
        async sendMessage(message) {
            this.log.push(`message:${message.messageType}`);
        }
        getLocalStream() {
            return undefined;
        }
        getRemoteStream() {
            return undefined;
        }
    }

    class ContractTransport extends VoiceML.Emitter {
        calls = [];
        tokens = [];

        constructor(capabilities) {
            super();
            this.capabilities = capabilities;
        }
        updateToken(token) {
            this.tokens.push(token);
        }
        async register() {
            if (this.refusal) {
                throw this.refusal;
            }
            this.emit("connected");
            this.emit("registered");
        }
        async unregister() {
            this.emit("unregistered");
        }
        async connect(params) {
            if (this.refusal) {
                throw this.refusal;
            }
            const call = new ContractCall({}, params);
            this.calls.push(call);
            return call;
        }
        /** A call arrives at the device. */
        ring(from, customParameters) {
            const sid = `CA${String(++calls).padStart(32, "0")}`;
            const call = new ContractCall({From: from, CallSid: sid}, customParameters);
            this.calls.push(call);
            this.emit("incoming", call);
            return call;
        }
        async useInput(constraints) {
            this.input = constraints;
        }
        async useOutput(deviceId) {
            this.output = deviceId;
        }
        destroy() {
            this.destroyed = true;
        }
    }
    return {ContractCall, ContractTransport};
}

/** What the SDK's own SIP transport says it can carry. */
export const SIP_CAPABILITIES = {
    hold: true,
    multiCall: true,
    mediaHandoff: true,
    deviceHandoff: true,
};

/**
 * The bundle, and a Device class that builds the real Device over a new
 * contract transport. `transports` lists them, one per device.
 */
export async function contractSDK(capabilities = SIP_CAPABILITIES) {
    const VoiceML = await realSDK();
    const {ContractTransport} = makeClasses(VoiceML);
    const transports = [];
    const devices = [];
    class Device extends VoiceML.Device {
        constructor(token, options = {}) {
            const transport = new ContractTransport(capabilities);
            super(token, {...options, transport});
            transports.push(transport);
            devices.push(this);
            // The sounds are the browser's: nothing plays in a test
            for (const sound of ["incoming", "outgoing", "disconnect", "digits"]) {
                this.audio?.[sound](false);
            }
        }
    }
    after(() => devices.forEach((device) => device.destroy()));
    return {VoiceML, Device, transports, devices};
}
