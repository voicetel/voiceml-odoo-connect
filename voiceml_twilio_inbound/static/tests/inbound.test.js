import "@voiceml_twilio_inbound/inbound.esm";
import {contains, patchWithCleanup} from "@web/../tests/web_test_helpers";
import {expect, test, waitFor} from "@odoo/hoot";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";

defineMailModels();

class Endpoint extends EventTarget {
    on(name, listener) {
        this.addEventListener(name, (event) => listener(event.detail));
    }
    emit(name, detail) {
        this.dispatchEvent(new CustomEvent(name, {detail}));
    }
}

class Call extends Endpoint {
    parameters = {From: "client:caller"};
    accept() {
        expect.step("answer");
        this.emit("accept");
    }
    disconnect() {
        expect.step("hangup");
        this.emit("disconnect");
    }
    ignore() {
        expect.step("ignore");
    }
    reject() {
        expect.step("reject");
        this.emit("reject");
    }
}

test("incoming popup follows the current call across re-registration", async () => {
    const device = new Endpoint();
    device.destroy = () => device.emit("destroyed");
    patchWithCleanup(Webphone.prototype, {
        start() {
            this.twilioDevice = device;
            this.setTwilioStatus(device, "registered");
            this.setTwilioStatus(device, "registered");
        },
    });
    await mountWithCleanup(Webphone);
    const first = new Call();
    device.emit("incoming", first);
    const answer = ".o_voiceml_webphone button:contains(Answer)";
    await waitFor(answer);
    await contains(answer).click();
    device.emit("incoming", new Call());
    await contains(".o_voiceml_webphone button[title='Hang up']").click();
    const second = new Call();
    device.emit("incoming", second);
    first.emit("cancel");
    await contains(".o_voiceml_webphone button:contains(Reject)").click();
    const last = new Call();
    device.emit("incoming", last);
    await waitFor(answer);
    last.emit("cancel");
    await waitFor(".o_voiceml_webphone button[title='Dial']");
    expect.verifySteps(["answer", "ignore", "hangup", "reject"]);
});
