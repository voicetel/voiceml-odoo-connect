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
// Kept in sync with static/lib/voiceml-rtc/VERSION by the updater script and
// the module tests; the query string defeats Odoo's seven-day static-file
// cache after an upgrade.
export const SDK_VERSION = "0.10.6";
export const SDK_URL = `/voiceml_connector/static/lib/voiceml-rtc/voiceml-rtc.min.js?v=${SDK_VERSION}`;
let loading = null;
// Scripts that ran on this page without leaving a usable SDK.
let unusable = 0;

function isVoiceML(value) {
    return typeof value?.Device === "function";
}

export function loadVoiceML() {
    if (loading) {
        return loading;
    }
    if (isVoiceML(globalThis.VoiceML)) {
        loading = Promise.resolve(globalThis.VoiceML);
        return loading;
    }
    // Odoo runs a script once per URL, and the browser may have kept the
    // response: a retry needs a URL of its own to be downloaded and run again.
    // An unrelated or incomplete namespace is overwritten by the script.
    const url = unusable ? `${SDK_URL}&retry=${unusable}` : SDK_URL;
    loading = loadJS(url).then(
        () => {
            if (!isVoiceML(globalThis.VoiceML)) {
                // Tried again on the next registration, as a failed download is.
                loading = null;
                unusable++;
                throw new Error("The VoiceML RTC SDK did not load correctly.");
            }
            return globalThis.VoiceML;
        },
        (error) => {
            loading = null;
            throw error;
        }
    );
    return loading;
}

phoneSDKs.add("voiceml", loadVoiceML);
