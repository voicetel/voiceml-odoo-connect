import {describe, expect, test} from "@odoo/hoot";
import {loadTwilio} from "@voiceml_twilio_phone/sdk.esm";
import {phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";

describe.current.tags("desktop");

test("a Twilio company's phone loads the bundled Voice SDK", async () => {
    expect(phoneSDKs.get("twilio")).toBe(loadTwilio);
    const Twilio = await loadTwilio();
    expect(typeof Twilio.Device).toBe("function");
    // The API the phone drives
    for (const method of ["register", "connect", "updateToken", "destroy", "on"]) {
        expect(typeof Twilio.Device.prototype[method]).toBe("function");
    }
});
