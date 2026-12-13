import {loadJS} from "@web/core/assets";

// The bundled Twilio Voice SDK (static/lib/twilio-voice/twilio.min.js) assigns to
// `globalThis.Twilio`. Kept apart so the component can be tested with a stand-in.
const URL = "/voiceml_twilio_phone/static/lib/twilio-voice/twilio.min.js";
let loading = null;

export function loadTwilio() {
    loading ??= globalThis.Twilio
        ? Promise.resolve(globalThis.Twilio)
        : loadJS(URL).then(() => globalThis.Twilio);
    return loading;
}
