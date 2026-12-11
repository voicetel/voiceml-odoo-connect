/** @odoo-module **/
import {Component, onWillStart, onWillUnmount, useState} from "@odoo/owl";
import {registry} from "@web/core/registry";
import {useService} from "@web/core/utils/hooks";
import {makeTarget, makeUserAgent, codecModifier, sendDtmf} from "./sip.esm";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"];

export class Webphone extends Component {
    static template = "voiceml_connector.Webphone";
    static props = ["*"];
    static components = {Dropdown};

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            status: "loading", // loading | unconfigured | registering | registered | failed
            direction: null, // "incoming" | "outgoing" when a call is live
            remote: "",
            entry: "",
            muted: false,
            open: false,
        });
        this.agent = null;
        this.session = null;
        this.invitation = null;
        onWillStart(() => this._start());
        onWillUnmount(() => this._stop());
    }

    get keys() {
        return KEYS;
    }

    get inCall() {
        return Boolean(this.session);
    }

    toggle() {
        this.state.open = !this.state.open;
    }

    async _start() {
        const config = await this.orm.call("res.users", "voiceml_webphone", []);
        if (!config.domain || !config.username || !config.password) {
            this.state.status = "unconfigured";
            return;
        }
        this.config = config;
        try {
            const agent = makeUserAgent(config);
            agent.delegate = {
                onConnect: () => (this.state.status = "registered"),
                onDisconnect: () => (this.state.status = "failed"),
                onInvite: (invitation) => this._incoming(invitation),
            };
            agent
                .start()
                .then(() => agent.register())
                .catch(() => (this.state.status = "failed"));
            this.agent = agent;
            this.state.status = "registering";
        } catch (error) {
            this.state.status = "failed";
        }
    }

    _stop() {
        if (this.session) {
            this.session.bye && this.session.bye();
        }
        if (this.agent) {
            this.agent.stop && this.agent.stop();
        }
    }

    _incoming(invitation) {
        this.invitation = invitation;
        this.state.direction = "incoming";
        this.state.remote = invitation.remoteIdentity?.uri?.user || "";
    }

    onEntry(ev) {
        this.state.entry = ev.target.value;
    }

    press(ev) {
        const digit = ev.currentTarget.dataset.digit;
        if (this.inCall) {
            sendDtmf(this.session, digit);
        } else {
            this.state.entry += digit;
        }
    }

    backspace() {
        this.state.entry = this.state.entry.slice(0, -1);
    }

    dial() {
        const number = this.state.entry.replace(/[^\d+*#]/g, "");
        if (!number) {
            return;
        }
        const target = makeTarget(number, this.config.domain);
        const session = this.agent.invite(target, {
            sessionDescriptionHandlerModifiers: [codecModifier],
            sessionDescriptionHandlerOptions: {
                constraints: {audio: true, video: false},
            },
        });
        this._track(session, "outgoing");
        this.state.remote = number;
        this.state.entry = "";
    }

    answer() {
        if (this.invitation) {
            this._track(
                this.invitation.accept({
                    sessionDescriptionHandlerModifiers: [codecModifier],
                }),
                "incoming"
            );
            this.invitation = null;
        }
    }

    reject() {
        if (this.invitation) {
            this.invitation.reject();
            this.invitation = null;
            this.state.direction = null;
            this.state.remote = "";
        }
    }

    hangup() {
        if (this.session) {
            this.session.bye && this.session.bye();
        }
        this.session = null;
        this.state.direction = null;
        this.state.remote = "";
        this.state.muted = false;
    }

    toggleMute() {
        if (!this.session) {
            return;
        }
        this.state.muted = !this.state.muted;
        this.session[this.state.muted ? "mute" : "unmute"]?.();
    }

    transfer() {
        const number = this.state.entry.replace(/[^\d+*#]/g, "");
        if (!this.session || !number) {
            return;
        }
        this.session.refer(makeTarget(number, this.config.domain));
        this.state.entry = "";
    }

    _track(session, direction) {
        this.session = session;
        this.state.direction = direction;
        session.delegate = {
            onAccepted: () => (this.state.status = "registered"),
            onTerminated: () => this.hangup(),
        };
    }
}

registry
    .category("systray")
    .add("voiceml_connector.webphone", {Component: Webphone}, {sequence: 60});
