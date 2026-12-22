import {loadJS} from "@web/core/assets";
import {phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";

// The bundled Twilio Voice SDK (static/lib/twilio-voice/twilio.min.js) assigns
// to `globalThis.Twilio`. Its Device and Call are the API the phone drives, so
// a Twilio company's phone needs nothing more than this loader.
// Kept in sync with static/lib/twilio-voice/VERSION by the module tests; the
// query string defeats Odoo's seven-day static-file cache after an upgrade.
export const SDK_VERSION = "2.19.1";
export const SDK_URL = `/voiceml_twilio_phone/static/lib/twilio-voice/twilio.min.js?v=${SDK_VERSION}`;
let loading = null;

export function loadTwilio() {
    loading ??= globalThis.Twilio
        ? Promise.resolve(globalThis.Twilio)
        : loadJS(SDK_URL).then(
              () => globalThis.Twilio,
              (error) => {
                  loading = null;
                  throw error;
              }
          );
    return loading;
}

phoneSDKs.add("twilio", loadTwilio);
