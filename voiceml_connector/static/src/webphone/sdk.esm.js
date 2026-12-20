import {loadJS} from "@web/core/assets";
import {registry} from "@web/core/registry";

/**
 * The browser phone's RTC SDKs, by provider. Each entry loads the provider's
 * own SDK and resolves with its namespace, whose `Device` the phone registers.
 * The connector carries the VoiceML RTC SDK; `voiceml_twilio_phone` adds
 * Twilio's Voice JavaScript SDK. A provider without an entry has no browser
 * phone.
 */
export const phoneSDKs = registry.category("voiceml_phone_sdk");

// The bundled VoiceML RTC SDK (static/lib/voiceml-rtc/voiceml-rtc.min.js,
// sip.js included) assigns to `globalThis.VoiceML`.
const VOICEML_URL = "/voiceml_connector/static/lib/voiceml-rtc/voiceml-rtc.min.js";
let loading = null;

export function loadVoiceML() {
    loading ??= globalThis.VoiceML
        ? Promise.resolve(globalThis.VoiceML)
        : loadJS(VOICEML_URL).then(
              () => globalThis.VoiceML,
              (error) => {
                  // A failed download is tried again on the next registration.
                  loading = null;
                  throw error;
              }
          );
    return loading;
}

phoneSDKs.add("voiceml", loadVoiceML);
