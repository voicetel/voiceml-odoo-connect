import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {loadJS} from "@web/core/assets";
import {patch} from "@web/core/utils/patch";

const SDK = "/voiceml_twilio_phone/static/lib/twilio-voice/twilio.min.js";

patch(Webphone.prototype, {
    async start() {
        try {
            const {provider, token} = await this.orm.call(
                "res.users",
                "voiceml_twilio_registration",
                []
            );
            if (this.stopped) {
                return;
            }
            if (provider !== "twilio") {
                return super.start();
            }
            if (!token) {
                this.state.status = "unconfigured";
                return;
            }
            this.state.status = "registering";
            await loadJS(SDK);
            if (this.stopped) {
                return;
            }
            const device = new globalThis.Twilio.Device(token, {logLevel: "silent"});
            this.twilioDevice = device;
            device.on("registered", () => this.setTwilioStatus(device, "twilio_ready"));
            device.on("unregistered", () =>
                this.setTwilioStatus(device, "registering")
            );
            device.on("error", () => this.setTwilioStatus(device, "failed"));
            device.on("tokenWillExpire", () => this.refreshTwilioRegistration(device));
            await device.register();
        } catch {
            if (!this.stopped) {
                this.state.status = "failed";
            }
        }
    },

    setTwilioStatus(device, status) {
        if (!this.stopped && this.twilioDevice === device) {
            this.state.status = status;
        }
    },

    async refreshTwilioRegistration(device) {
        try {
            const {token} = await this.orm.call(
                "res.users",
                "voiceml_twilio_registration",
                []
            );
            if (this.stopped || this.twilioDevice !== device) {
                return;
            }
            if (!token) {
                this.stopTwilioRegistration();
                this.state.status = "unconfigured";
                return;
            }
            device.updateToken(token);
        } catch {
            this.setTwilioStatus(device, "failed");
        }
    },

    stopTwilioRegistration() {
        const device = this.twilioDevice;
        this.twilioDevice = null;
        device?.destroy();
    },

    stop() {
        try {
            this.stopTwilioRegistration();
        } finally {
            super.stop();
        }
    },
});
