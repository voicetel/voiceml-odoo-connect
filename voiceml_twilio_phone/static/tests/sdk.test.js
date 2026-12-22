import {describe, expect, test} from "@odoo/hoot";
import {SDK_URL, SDK_VERSION, loadTwilio} from "@voiceml_twilio_phone/sdk.esm";
import {phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";

describe.current.tags("desktop");

test("the SDK URL is versioned to bypass the static cache", () => {
    expect(SDK_VERSION).toMatch(/^\d+\.\d+\.\d+$/);
    expect(SDK_URL).toBe(
        `/voiceml_twilio_phone/static/lib/twilio-voice/twilio.min.js?v=${SDK_VERSION}`
    );
});

test("a Twilio company's phone loads the bundled Voice SDK", async () => {
    expect(phoneSDKs.get("twilio")).toBe(loadTwilio);
    const Twilio = await loadTwilio();
    expect(typeof Twilio.Device).toBe("function");
    // The API the phone drives
    for (const method of ["register", "connect", "updateToken", "destroy", "on"]) {
        expect(typeof Twilio.Device.prototype[method]).toBe("function");
    }
});
