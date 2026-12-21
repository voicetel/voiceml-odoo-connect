import {
    Component,
    onWillUnmount,
    onWillUpdateProps,
    proxy,
    t,
    useProps,
} from "@odoo/owl";
import {CALL_ERRORS} from "./call_errors.esm";
import {_t} from "@web/core/l10n/translation";
import {useService} from "@web/core/utils/hooks";

// The SDK ends its check after about 20 seconds; one that says nothing more is
// given up.
const CHECK_LIMIT = 45000;
const SIGN_IN_REFUSED = new Set([20101, 20104, 31201, 31202, 31203, 31205, 31207]);

/**
 * A test call, placed when the user asks: the SDK registers a device of its
 * own, calls the company's TwiML App with a ticket for this only, and measures
 * the call. A tone takes the microphone's place, nobody is rung, and the call
 * is in no call log. Any real call stops it.
 */
export class CallCheck extends Component {
    static template = "voiceml_connector.CallCheck";
    props = useProps({Device: t.function(), inCall: t.boolean()});

    setup() {
        this.orm = useService("orm");
        this.state = proxy({running: false, connected: false, result: false});
        onWillUpdateProps((next) => {
            if (next.inCall && this.state.running) {
                this.end();
                this.report(false, _t("Stopped for a call. Check again after it."));
            }
        });
        onWillUnmount(() => this.end());
    }

    report(ok, text, details = []) {
        this.state.result = {ok, text: String(text), details};
    }

    async start() {
        if (this.state.running || this.props.inCall) {
            return;
        }
        // Each run is its own: what an earlier one still says is not this one's
        const run = (this.run = {});
        const live = () => this.run === run;
        Object.assign(this.state, {running: true, connected: false, result: false});
        this.timer = setTimeout(() => {
            this.end();
            this.report(false, CALL_ERRORS[31003]);
        }, CHECK_LIMIT);
        let authorized = false;
        try {
            authorized = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_check",
                []
            );
        } catch {
            // Reported below: Odoo could not be asked, or refused.
        }
        if (!live()) {
            return;
        }
        if (!authorized) {
            this.end();
            this.report(false, _t("Odoo could not prepare the test call. Try again."));
            return;
        }
        run.test = this.props.Device.runPreflight(authorized.token, {
            fakeMicInput: true,
            logLevel: "error",
        });
        run.test.on("connected", () => {
            if (live()) {
                this.state.connected = true;
            }
        });
        run.test.on("completed", (report) => {
            if (live()) {
                const {connected} = this.state;
                this.end();
                this.onCompleted(report, connected);
            }
        });
        run.test.on("failed", (error) => {
            if (live()) {
                this.end();
                this.report(
                    false,
                    SIGN_IN_REFUSED.has(error?.code)
                        ? _t(
                              "The phone server refused the sign-in. Ask an administrator to check the browser phone settings."
                          )
                        : CALL_ERRORS[error?.code] ||
                              _t(
                                  "The test call failed. Check the network or the firewall."
                              )
                );
            }
        });
    }

    cancel() {
        this.end();
        this.report(false, _t("The test call was stopped."));
    }

    /** Leave the run, whatever its state; the SDK takes its device down. */
    end() {
        const run = this.run;
        this.run = null;
        clearTimeout(this.timer);
        this.state.running = false;
        this.state.connected = false;
        run?.test?.stop();
    }

    onCompleted(report, connected) {
        if (!connected) {
            // The SDK completes a check whose call was declined, with no measure
            this.report(
                false,
                _t(
                    "The phone server did not answer the test call. Ask an administrator to check the TwiML App."
                )
            );
            return;
        }
        const {stats, totals} = report;
        const quality = {
            excellent: _t("Excellent"),
            great: _t("Very good"),
            good: _t("Good"),
            fair: _t("Fair"),
            degraded: _t("Poor"),
        }[report.callQuality];
        const details = [];
        const add = (name, value) => details.push({name, value: String(value)});
        if (stats) {
            add(_t("Delay (round trip)"), `${Math.round(stats.rtt.average)} ms`);
            add(_t("Jitter"), `${Math.round(stats.jitter.average)} ms`);
        }
        if (totals) {
            add(_t("Lost packets"), `${Math.round(totals.packetsLostFraction)} %`);
        }
        if (!quality) {
            this.report(
                true,
                _t("The test call connected. Its sound could not be measured."),
                details
            );
            return;
        }
        const poor = ["fair", "degraded"].includes(report.callQuality);
        add(_t("Sound quality"), quality);
        this.report(
            !poor,
            poor
                ? _t("The test call connected, but the network is poor for calls.")
                : _t("Calls work from this browser."),
            details
        );
    }
}
