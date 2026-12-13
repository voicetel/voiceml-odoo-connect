import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {_t} from "@web/core/l10n/translation";
import {user} from "@web/core/user";
import {patch} from "@web/core/utils/patch";

import {loadTwilio} from "./sdk.esm";

patch(Webphone.prototype, {
    setup() {
        super.setup();
        // True while the call on screen goes through Twilio instead of SIP
        this.state.twilio = false;
    },

    // Hold and blind transfer are SIP requests, which a Twilio call cannot send
    get canHold() {
        return (
            this.state.phase === "active" &&
            !this.state.holdPending &&
            !this.state.twilio
        );
    },

    get canTransfer() {
        return this.state.phase === "active" && !this.state.twilio;
    },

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
            const {Device} = await loadTwilio();
            if (this.stopped) {
                return;
            }
            // Favorites are kept per transport and per user, as on SIP
            this.config = {domain: provider, username: String(user.id)};
            this.loadFavorites();
            const device = new Device(token, {logLevel: "silent"});
            this.twilioDevice = device;
            device.on("registered", () => this.setTwilioStatus(device, "registered"));
            device.on("unregistered", () =>
                this.setTwilioStatus(device, "registering")
            );
            device.on("error", (error, call) =>
                this.onTwilioError(device, error, call)
            );
            device.on("tokenWillExpire", () => this.refreshTwilioRegistration(device));
            await device.register();
        } catch {
            this.setTwilioStatus(this.twilioDevice, "failed");
        }
    },

    setTwilioStatus(device, status) {
        if (!this.stopped && this.twilioDevice === device) {
            this.state.status = status;
        }
    },

    onTwilioError(device, error, call) {
        if (this.stopped || this.twilioDevice !== device) {
            return;
        }
        if (call) {
            if (this.session === call) {
                this.notification.add(
                    _t("The phone could not complete the call action."),
                    {type: "warning"}
                );
                this.clearCall(call);
            }
            return;
        }
        this.state.status = "failed";
        this.notification.add(_t("The Twilio phone went offline: %s", error.message), {
            type: "warning",
        });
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

    dial(value, leadId = false) {
        if (this.twilioDevice) {
            this.dialTwilio(value, leadId);
            return;
        }
        return super.dial(value, leadId);
    },

    async dialTwilio(value, leadId) {
        if (this.session) {
            this.notification.add(_t("Finish the current call before dialing again."));
            return;
        }
        const device = this.twilioDevice;
        // Odoo checks the number, the record and the caller ID, and answers
        // with a ticket; a refusal shows its own message
        const {ticket, to} = await this.orm.call(
            "voiceml.call",
            "action_twilio_browser_call",
            [String(value || "").trim(), leadId || false]
        );
        if (!ticket || this.stopped || this.twilioDevice !== device) {
            return;
        }
        try {
            const call = await device.connect({params: {To: to, Ticket: ticket}});
            if (this.stopped || this.twilioDevice !== device || this.session) {
                call.disconnect();
                return;
            }
            this.trackTwilio(call, "outgoing", to);
            this.state.entry = "";
        } catch {
            if (!this.stopped) {
                this.notification.add(
                    _t("The phone could not complete the call action."),
                    {type: "warning"}
                );
            }
        }
    },

    trackTwilio(call, phase, remote) {
        this.state.twilio = true;
        this.session = call;
        Object.assign(this.state, {phase, remote, open: true});
        call.on("accept", () => {
            if (this.session === call) {
                this.state.phase = "active";
            }
        });
        // A failed dial is reported on the call, then the call disconnects
        call.on("error", (error) => this.onTwilioError(this.twilioDevice, error, call));
        call.on("disconnect", () => this.clearCall(call));
    },

    clearCall(session) {
        super.clearCall(session);
        if (!this.session) {
            this.state.twilio = false;
        }
    },

    hangup() {
        if (!this.state.twilio) {
            return super.hangup();
        }
        const call = this.session;
        if (call && this.state.phase !== "ending") {
            this.state.phase = "ending";
            call.disconnect();
        }
    },

    toggleMute() {
        if (!this.state.twilio) {
            return super.toggleMute();
        }
        this.state.muted = !this.state.muted;
        this.session.mute(this.state.muted);
    },

    press(ev) {
        const digit = ev.currentTarget.dataset.digit;
        if (!this.state.twilio) {
            return super.press(ev);
        }
        if (this.state.phase === "active") {
            this.session.sendDigits(digit);
        } else if (!this.session) {
            this.state.entry += digit;
        }
    },
});
