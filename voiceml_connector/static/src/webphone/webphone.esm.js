import {Component, onMounted, onWillUnmount, useRef, useState} from "@odoo/owl";
import {codecModifier, getSIP, makeTarget, makeUserAgent, sendDtmf} from "./sip.esm";
import {useBus, useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {registry} from "@web/core/registry";
import {user} from "@web/core/user";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"];
const MEDIA = {
    sessionDescriptionHandlerModifiers: [codecModifier],
    sessionDescriptionHandlerOptions: {constraints: {audio: true, video: false}},
};
const RETRY_MIN = 2000;
const RETRY_MAX = 60000;
const SYSTRAY_KEY = "voiceml_connector.webphone";

function isConfigured(config) {
    return Boolean(config && config.domain && config.username && config.password);
}

export class Webphone extends Component {
    static template = "voiceml_connector.Webphone";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.phone = useService("voiceml_webphone");
        this.audio = useRef("audio");
        this.state = useState({
            status: "loading",
            error: "",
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
        this.retryDelay = RETRY_MIN;
        this.session = null;
        useBus(this.env.bus, "voiceml:dial", ({detail}) => {
            if (this.state.status !== "registered" && !this.session) {
                return;
            }
            // The click is handled only when the number can be dialed here.
            detail.handled = this.dialFromField(detail.number, detail.leadId);
        });
        onMounted(() => this.start());
        onWillUnmount(() => this.stop());
    }

    get keys() {
        return KEYS;
    }

    toggle() {
        this.state.open = !this.state.open;
        if (this.state.open && this.state.error) {
            this.retry();
        }
    }

    async start({refresh = false} = {}) {
        const run = (this.run = (this.run || 0) + 1);
        const current = () => !this.stopped && this.run === run;
        try {
            this.state.status = "loading";
            const config = await (refresh
                ? this.phone.refreshConfig()
                : this.phone.getConfig());
            if (!current()) {
                return;
            }
            if (!isConfigured(config)) {
                this.state.status = "unconfigured";
                return;
            }
            this.config = config;
            this.loadFavorites();
            const {Registerer, RegistererState} = getSIP();
            const agent = makeUserAgent(config);
            const live = () => current() && this.agent === agent;
            this.agent = agent;
            this.registerer = new Registerer(agent);
            this.registerer.stateChange.addListener((state) => {
                if (!live()) {
                    return;
                }
                if (state === RegistererState.Registered) {
                    this.markRegistered();
                } else if (state === RegistererState.Unregistered) {
                    this.retryRegistration();
                }
            });
            agent.delegate = {
                onConnect: () => live() && this.register(),
                onDisconnect: () => live() && this.retryRegistration(),
                onInvite: (invitation) => this.incoming(invitation),
            };
            this.state.status = "registering";
            await agent.start();
        } catch {
            if (current()) {
                this.retryRegistration();
            }
        }
    }

    async register() {
        if (this.stopped || this.state.error) {
            return;
        }
        const agent = this.agent;
        const live = () => !this.stopped && this.agent === agent;
        this.state.status = "registering";
        try {
            await this.registerer.register({
                requestDelegate: {
                    onAccept: () => live() && this.markRegistered(),
                    onReject: (response) =>
                        live() && this.registrationRejected(response),
                },
            });
        } catch {
            if (live()) {
                this.retryRegistration();
            }
        }
    }

    markRegistered() {
        if (!this.stopped && this.agent.isConnected()) {
            this.clearRetry();
            this.retryDelay = RETRY_MIN;
            this.credentialsRefreshed = false;
            this.state.error = "";
            this.state.status = "registered";
        }
    }

    registrationRejected(response) {
        const code = response?.message?.statusCode;
        if ((code !== 401 && code !== 403) || this.session) {
            // Not a credentials problem, or a call is up: try again later.
            this.retryRegistration();
            return;
        }
        this.clearRetry();
        this.releaseAgent();
        if (this.credentialsRefreshed) {
            // The server refused the current credentials as well: retrying on a
            // timer would only repeat the failure in every tab.
            this.state.status = "failed";
            this.state.error = _t(
                "The phone server refused your extension's password. Ask an administrator to check the extension, then retry."
            );
            return;
        }
        // The password may have been rotated since this page was loaded.
        this.credentialsRefreshed = true;
        this.start({refresh: true});
    }

    retry() {
        if (this.stopped || !this.state.error) {
            return;
        }
        this.state.error = "";
        this.credentialsRefreshed = false;
        this.retryDelay = RETRY_MIN;
        this.clearRetry();
        this.releaseAgent();
        this.start({refresh: true});
    }

    clearRetry() {
        clearTimeout(this.retryTimer);
        this.retryTimer = null;
    }

    retryRegistration() {
        if (this.stopped || this.state.error) {
            return;
        }
        this.state.status = "failed";
        if (this.retryTimer) {
            return;
        }
        this.retryTimer = setTimeout(async () => {
            this.retryTimer = null;
            const agent = this.agent;
            if (!agent) {
                await this.start();
                return;
            }
            if (agent.isConnected()) {
                await this.register();
                return;
            }
            try {
                this.state.status = "registering";
                await agent.reconnect();
            } catch {
                if (this.agent === agent) {
                    this.retryRegistration();
                }
            }
        }, this.retryDelay);
        this.retryDelay = Math.min(RETRY_MAX, this.retryDelay * 2);
    }

    releaseAgent() {
        const agent = this.agent;
        this.agent = null;
        this.registerer = null;
        if (this.session) {
            this.clearCall(this.session);
        }
        // Stopping unregisters, ends any call (which releases the microphone)
        // and closes the transport.
        agent?.stop().catch(() => {
            // The transport may already be disconnected.
        });
    }

    stop() {
        this.stopped = true;
        this.clearRetry();
        this.releaseAgent();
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

    clean(value) {
        return String(value || "")
            .trim()
            .replace(/[\s().-]/g, "");
    }

    target(value) {
        const number = this.clean(value);
        return /^\+?[\d*#]+$/.test(number)
            ? makeTarget(number, this.config.domain)
            : null;
    }

    /**
     * Ask the server for the number to dial: E.164 for a phone number, the
     * digits for an internal extension, false when it is neither.
     *
     * @param {String} value
     * @returns {Promise<String|Boolean>}
     */
    async normalize(value) {
        const number = this.clean(value);
        if (!number) {
            return false;
        }
        if (/^[\d*#]*[*#][\d*#]*$/.test(number)) {
            // Feature codes are dialed as typed.
            return number;
        }
        try {
            const dialable = await this.orm.silent.call(
                "res.users",
                "voiceml_dial_number",
                [String(value || "")]
            );
            return typeof dialable === "string" && dialable ? dialable : false;
        } catch {
            // A server without the method: dial what was entered.
            return number;
        }
    }

    async dialFromField(value, leadId = false) {
        const number = await this.normalize(value);
        if (number === false || this.stopped) {
            return false;
        }
        if (this.state.status !== "registered" && !this.session) {
            return false;
        }
        this.dial(number, leadId);
        return true;
    }

    async dialEntry() {
        if (this.resolving) {
            return;
        }
        this.resolving = true;
        try {
            const number = await this.normalize(this.state.entry);
            if (!this.stopped) {
                this.dial(number || "", false);
            }
        } finally {
            this.resolving = false;
        }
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
        this.runCallCommand(
            session,
            async () => {
                await session.invite();
                // Only a call that was really sent is queued for logging.
                this.trackBrowserCall(session, target.user, leadId);
            },
            {clearOnFailure: true}
        );
    }

    trackBrowserCall(session, number, leadId) {
        if (!session.request?.callId || !/^\+[1-9]\d{1,14}$/.test(number)) {
            return;
        }
        this.orm
            .call("voiceml.call", "action_track_browser_call", [
                session.request.callId,
                number,
                leadId || false,
            ])
            .catch(() => {
                this.notification.add(
                    _t("The browser call could not be queued for logging."),
                    {type: "warning"}
                );
            });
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

    async transfer() {
        const session = this.session;
        if (!session || this.transferring) {
            return;
        }
        this.transferring = true;
        let target = null;
        try {
            target = this.target((await this.normalize(this.state.entry)) || "");
        } finally {
            this.transferring = false;
        }
        if (session !== this.session || this.state.phase !== "active") {
            return;
        }
        if (!target) {
            this.notification.add(_t("Enter the number or extension to transfer to."));
            return;
        }
        this.state.entry = "";
        this.runCallCommand(session, () =>
            session.refer(target, {
                requestDelegate: {
                    onAccept: () => {
                        if (this.session === session) {
                            // The other party now calls the target: leave.
                            this.notification.add(_t("The call was transferred."));
                            this.hangup();
                        }
                    },
                    onReject: () =>
                        this.notification.add(_t("The transfer was refused."), {
                            type: "warning",
                        }),
                },
            })
        );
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
            audio.pause();
            audio.srcObject = null;
            audio.controls = false;
        }
    }
}

/**
 * Loads the user's phone configuration once per page and shows the phone in
 * the systray only to users who have one.
 */
export const webphoneService = {
    dependencies: ["orm"],
    start(env, {orm}) {
        let pending = null;
        let timer = null;
        let generation = 0;

        function load() {
            const current = ++generation;
            clearTimeout(timer);
            let delay = RETRY_MIN;
            return new Promise((resolve) => {
                const attempt = async () => {
                    if (current !== generation) {
                        // A newer request owns the configuration.
                        resolve(pending);
                        return;
                    }
                    try {
                        resolve(
                            await orm.silent.call("res.users", "voiceml_webphone", [])
                        );
                    } catch {
                        timer = setTimeout(attempt, delay);
                        delay = Math.min(RETRY_MAX, delay * 2);
                    }
                };
                attempt();
            });
        }

        function getConfig() {
            if (!pending) {
                // Portal and public users never have a phone: ask nothing.
                pending =
                    user.isInternalUser === false ? Promise.resolve(false) : load();
            }
            return pending;
        }

        function refreshConfig() {
            pending = null;
            return getConfig();
        }

        getConfig().then((config) => {
            if (isConfigured(config)) {
                registry
                    .category("systray")
                    .add(
                        SYSTRAY_KEY,
                        {Component: Webphone},
                        {sequence: 60, force: true}
                    );
            }
        });

        return {getConfig, refreshConfig};
    },
};

registry.category("services").add("voiceml_webphone", webphoneService);
