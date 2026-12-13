import "@voiceml_twilio_phone/webphone.esm";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {patch} from "@web/core/utils/patch";

patch(Webphone.prototype, {
    setTwilioStatus(device, status) {
        super.setTwilioStatus(device, status);
        if (
            status === "registered" &&
            !this.stopped &&
            device === this.twilioDevice &&
            device !== this.incomingDevice
        ) {
            this.incomingDevice = device;
            device.on("incoming", (call) => {
                if (this.stopped || device !== this.twilioDevice || this.session) {
                    // Leave other registered tabs and the forwarding leg ringing.
                    call.ignore();
                    return;
                }
                this.trackTwilio(call, "incoming", call.parameters.From || "");
                call.on("cancel", () => this.clearCall(call));
                call.on("reject", () => this.clearCall(call));
                call.on("error", (error) => this.onTwilioError(device, error, call));
                this.identifyCaller(call);
            });
        }
    },

    answer() {
        if (!this.state.twilio) {
            return super.answer();
        }
        if (this.state.phase === "incoming") {
            this.state.phase = "answering";
            this.session.accept();
        }
    },

    reject() {
        if (!this.state.twilio) {
            return super.reject();
        }
        if (this.state.phase === "incoming") {
            this.session.reject();
        }
    },
});
