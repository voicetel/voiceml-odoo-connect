import {Component, onMounted, onWillUnmount, useRef, useState} from "@odoo/owl";
import {codecModifier, getSIP, makeTarget, makeUserAgent, sendDtmf} from "./sip.esm";
import {useBus, useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {registry} from "@web/core/registry";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"];
const MEDIA = {
    sessionDescriptionHandlerModifiers: [codecModifier],
    sessionDescriptionHandlerOptions: {constraints: {audio: true, video: false}},
};

export class Webphone extends Component {
    static template = "voiceml_connector.Webphone";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.audio = useRef("audio");
        this.state = useState({
            status: "loading",
            phase: null,
            remote: "",
            callerName: "",
            entry: "",
            directoryOpen: false,
            query: "",
            contacts: [],
            favorites: [],
            muted: false,
            held: false,
            holdPending: false,
            open: false,
        });
        this.retryDelay = 1000;
        this.session = null;
        useBus(this.env.bus, "voiceml:dial", ({detail}) => {
            if (this.state.status !== "registered" && !this.session) {
                return;
            }
            detail.handled = true;
            this.dial(detail.number, detail.leadId);
        });
        onMounted(() => this.start());
        onWillUnmount(() => this.stop());
    }

    get keys() {
        return KEYS;
    }

    toggle() {
        this.state.open = !this.state.open;
    }

    async start() {
        try {
            const config = await this.orm.call("res.users", "voiceml_webphone", []);
            if (this.stopped) {
                return;
            }
            if (!config.domain || !config.username || !config.password) {
                this.state.status = "unconfigured";
                return;
            }
            this.config = config;
            this.loadFavorites();
            const {Registerer, RegistererState} = getSIP();
            this.agent = makeUserAgent(config);
            this.registerer = new Registerer(this.agent);
            this.registerer.stateChange.addListener((state) => {
                if (state === RegistererState.Registered) {
                    this.markRegistered();
                } else if (state === RegistererState.Unregistered) {
                    this.retryRegistration();
                }
            });
            this.agent.delegate = {
                onConnect: () => this.register(),
                onDisconnect: () => this.retryRegistration(),
                onInvite: (invitation) => this.incoming(invitation),
            };
            this.state.status = "registering";
            await this.agent.start();
        } catch {
            this.retryRegistration();
        }
    }

    async register() {
        if (this.stopped) {
            return;
        }
        this.state.status = "registering";
        try {
            await this.registerer.register({
                requestDelegate: {
                    onAccept: () => this.markRegistered(),
                    onReject: () => this.retryRegistration(),
                },
            });
        } catch {
            this.retryRegistration();
        }
    }

    markRegistered() {
        if (!this.stopped && this.agent.isConnected()) {
            clearTimeout(this.retryTimer);
            this.retryTimer = null;
            this.retryDelay = 1000;
            this.state.status = "registered";
        }
    }

    retryRegistration() {
        if (this.stopped) {
            return;
        }
        this.state.status = "failed";
        if (!this.registerer || this.retryTimer) {
            return;
        }
        this.retryTimer = setTimeout(async () => {
            this.retryTimer = null;
            if (this.agent.isConnected()) {
                await this.register();
                return;
            }
            try {
                this.state.status = "registering";
                await this.agent.reconnect();
            } catch {
                this.retryRegistration();
            }
        }, this.retryDelay);
        this.retryDelay = Math.min(30000, this.retryDelay * 2);
    }

    stop() {
        this.stopped = true;
        clearTimeout(this.retryTimer);
        this.agent?.stop().catch(() => {
            // The transport may already be disconnected.
        });
    }

    incoming(invitation) {
        if (this.session || this.stopped) {
            invitation.reject({statusCode: 486}).catch(() => {
                // The caller may have already canceled.
            });
            return;
        }
        this.track(invitation, "incoming", invitation.remoteIdentity?.uri?.user || "");
        this.identifyCaller(invitation);
    }

    async identifyCaller(invitation) {
        if (!/^\+\d+$/.test(this.state.remote)) {
            return;
        }
        try {
            const [contact] = await this.orm.searchRead(
                "res.partner",
                [["phone_sanitized", "=", this.state.remote]],
                ["display_name"],
                {limit: 1}
            );
            if (this.session === invitation) {
                this.state.callerName = contact?.display_name || "";
            }
        } catch {
            // The number is still shown if contact lookup is unavailable.
        }
    }

    get favoritesKey() {
        return `voiceml.phone.favorites:${this.config.domain}:${this.config.username}`;
    }

    loadFavorites() {
        try {
            const favorites = JSON.parse(
                browser.localStorage.getItem(this.favoritesKey)
            );
            if (Array.isArray(favorites)) {
                this.state.favorites = favorites.filter(
                    (number) => typeof number === "string"
                );
            }
        } catch {
            // The phone can still work with an empty list.
        }
    }

    toggleFavorite(ev) {
        const number = ev.currentTarget.dataset.number;
        const favorites = this.state.favorites;
        this.state.favorites = favorites.includes(number)
            ? favorites.filter((favorite) => favorite !== number)
            : [...favorites, number].slice(-50);
        try {
            browser.localStorage.setItem(
                this.favoritesKey,
                JSON.stringify(this.state.favorites)
            );
        } catch {
            // Favorites remain available for this page when storage is disabled.
        }
    }

    toggleDirectory() {
        this.state.directoryOpen = !this.state.directoryOpen;
    }

    async searchDirectory() {
        const query = this.state.query.trim();
        this.state.contacts = [];
        if (query.length < 2) {
            return;
        }
        try {
            const contacts = await this.orm.searchRead(
                "res.partner",
                [
                    ["phone_sanitized", "!=", false],
                    "|",
                    ["name", "ilike", query],
                    ["phone_sanitized", "ilike", query],
                ],
                ["display_name", "phone_sanitized"],
                {limit: 15, order: "name, id"}
            );
            if (!this.stopped && query === this.state.query.trim()) {
                this.state.contacts = contacts;
            }
        } catch {
            this.notification.add(_t("Could not load contacts."), {type: "warning"});
        }
    }

    dialDirectoryNumber(ev) {
        this.dial(ev.currentTarget.dataset.number);
    }

    onEntry(ev) {
        this.state.entry = ev.target.value;
    }

    press(ev) {
        const digit = ev.currentTarget.dataset.digit;
        if (this.state.phase === "active") {
            this.runCallCommand(this.session, () => sendDtmf(this.session, digit));
        } else if (!this.session) {
            this.state.entry += digit;
        }
    }

    backspace() {
        this.state.entry = this.state.entry.slice(0, -1);
    }

    target(value) {
        const number = String(value || "")
            .trim()
            .replace(/[\s().-]/g, "");
        return /^\+?[\d*#]+$/.test(number)
            ? makeTarget(number, this.config.domain)
            : null;
    }

    dialEntry() {
        this.dial(this.state.entry);
    }

    dial(value, leadId = false) {
        if (this.session) {
            this.notification.add(_t("Finish the current call before dialing again."));
            return;
        }
        if (this.state.status !== "registered") {
            return;
        }
        const target = this.target(value);
        if (!target) {
            this.notification.add(_t("Enter a phone number or extension."));
            return;
        }
        const {Inviter} = getSIP();
        const session = new Inviter(this.agent, target, MEDIA);
        this.track(session, "outgoing", target.user);
        this.state.entry = "";
        this.runCallCommand(session, () => session.invite(), {clearOnFailure: true});
        if (session.request?.callId && /^\+[1-9]\d{1,14}$/.test(target.user)) {
            this.orm
                .call("voiceml.call", "action_track_browser_call", [
                    session.request.callId,
                    target.user,
                    leadId || false,
                ])
                .catch(() => {
                    this.notification.add(
                        _t("The browser call could not be queued for logging."),
                        {
                            type: "warning",
                        }
                    );
                });
        }
    }

    answer() {
        const session = this.session;
        if (this.state.phase === "incoming") {
            this.state.phase = "connecting";
            this.runCallCommand(session, () => session.accept(MEDIA), {
                clearOnFailure: true,
            });
        }
    }

    reject() {
        if (this.state.phase === "incoming") {
            const session = this.session;
            this.state.phase = "ending";
            this.runCallCommand(session, () => session.reject(), {
                clearOnFailure: true,
            });
        }
    }

    hangup() {
        const session = this.session;
        if (!session || this.state.phase === "ending") {
            return;
        }
        const {SessionState, Inviter} = getSIP();
        this.state.phase = "ending";
        this.runCallCommand(
            session,
            () => {
                if (session.state === SessionState.Established) {
                    return session.bye();
                }
                if (session instanceof Inviter) {
                    return session.cancel();
                }
                return session.dispose();
            },
            {clearOnFailure: true}
        );
    }

    toggleMute() {
        const handler = this.session.sessionDescriptionHandler;
        this.state.muted = !this.state.muted;
        handler.enableSenderTracks(!this.state.muted && !this.state.held);
    }

    async toggleHold() {
        if (this.state.holdPending) {
            return;
        }
        const session = this.session;
        const hold = !this.state.held;
        this.state.holdPending = true;
        const finish = (accepted) => {
            if (session !== this.session) {
                return;
            }
            this.state.holdPending = false;
            if (accepted) {
                this.state.held = hold;
                session.sessionDescriptionHandler.enableSenderTracks(
                    !hold && !this.state.muted
                );
            } else {
                this.notification.add(
                    _t("The other party did not accept the hold change.")
                );
            }
        };
        try {
            await session.invite({
                sessionDescriptionHandlerOptions: {
                    ...MEDIA.sessionDescriptionHandlerOptions,
                    hold,
                },
                sessionDescriptionHandlerModifiers:
                    MEDIA.sessionDescriptionHandlerModifiers,
                requestDelegate: {
                    onAccept: () => finish(true),
                    onReject: () => finish(false),
                },
            });
        } catch {
            finish(false);
        }
    }

    transfer() {
        const target = this.target(this.state.entry);
        if (!target) {
            this.notification.add(_t("Enter the number or extension to transfer to."));
            return;
        }
        const session = this.session;
        this.runCallCommand(session, () =>
            session.refer(target, {
                requestDelegate: {
                    onReject: () =>
                        this.notification.add(_t("The transfer was rejected.")),
                },
            })
        );
        this.state.entry = "";
    }

    async runCallCommand(session, command, {clearOnFailure = false} = {}) {
        try {
            await command();
        } catch {
            if (this.session === session) {
                this.notification.add(
                    _t("The phone could not complete the call action."),
                    {
                        type: "warning",
                    }
                );
                if (clearOnFailure) {
                    await session.dispose().catch(() => {
                        // Clear the phone even if the transport cannot send a final request.
                    });
                    this.clearCall(session);
                }
            }
        }
    }

    track(session, phase, remote) {
        const {SessionState} = getSIP();
        this.session = session;
        Object.assign(this.state, {phase, remote, open: true});
        session.stateChange.addListener((state) => {
            if (this.session !== session) {
                return;
            }
            if (state === SessionState.Established) {
                if (this.state.phase === "ending") {
                    this.runCallCommand(session, () => session.bye());
                    return;
                }
                this.state.phase = "active";
                const audio = this.audio.el;
                audio.srcObject = session.sessionDescriptionHandler.remoteMediaStream;
                audio.play().catch(() => {
                    if (this.session === session) {
                        audio.controls = true;
                    }
                });
            } else if (state === SessionState.Terminated) {
                this.clearCall(session);
            }
        });
    }

    clearCall(session) {
        if (this.session !== session) {
            return;
        }
        this.session = null;
        Object.assign(this.state, {
            phase: null,
            remote: "",
            callerName: "",
            muted: false,
            held: false,
            holdPending: false,
        });
        const audio = this.audio.el;
        if (audio) {
            audio.srcObject = null;
            audio.controls = false;
        }
    }
}

registry
    .category("systray")
    .add("voiceml_connector.webphone", {Component: Webphone}, {sequence: 60});
