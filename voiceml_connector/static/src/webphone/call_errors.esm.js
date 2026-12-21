import {_t} from "@web/core/l10n/translation";

// What went wrong with a call, said so that the user knows what to do.
export const CALL_ERRORS = {
    31401: _t(
        "The browser refused the microphone. Allow it for this site, then call again."
    ),
    31402: _t(
        "No microphone could be used. Check that one is connected and not used by another application."
    ),
    31003: _t(
        "The connection to the phone server timed out. Check the network or the firewall."
    ),
    31005: _t(
        "The connection to the phone server was lost. Check the network or the firewall."
    ),
    53405: _t(
        "The call's audio could not be connected. The network may block it: check the firewall."
    ),
};
