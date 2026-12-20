import {Component, onMounted, onWillUnmount, useState} from "@odoo/owl";
import {useBus, useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {phoneSDKs} from "./sdk.esm";
import {registry} from "@web/core/registry";
import {user} from "@web/core/user";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"];
const RETRY_MIN = 2000;
const RETRY_MAX = 60000;
// How long the provider has to end a browser leg whose other party left it
// (put on hold or transferred) before the phone hangs it up itself.
const LEAVE_GRACE = 5000;
const SYSTRAY_KEY = "voiceml_connector.webphone";
const HELD = "voiceml_phone/held";
// Errors after which the device stays signed out until it gets a new token.
const SIGN_IN_REFUSED = new Set([20101, 20104, 31201, 31202, 31203, 31207]);

/**
 * The browser phone in the systray. It runs the provider's RTC SDK: Odoo
 * signs a short-lived access token, authorizes each call with a single-use
 * ticket, and holds or transfers the other party through the provider's
 * REST API. Media and signalling are the SDK's alone.
 */
export class Webphone extends Component {
    static template = "voiceml_connector.Webphone";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.phone = useService("voiceml_webphone");
        this.bus = useService("bus_service");
        this.state = useState({
            status: "loading",
            error: "",
            phase: null,
            remote: "",
            callerName: "",
            callSid: "",
            entry: "",
            directoryOpen: false,
            query: "",
            contacts: [],
            favorites: [],
            colleaguesOpen: false,
            colleagueQuery: "",
            colleagues: [],
            muted: false,
            // The call on screen is on hold in the call itself (the SDK's hold)
            onHold: false,
            held: false,
            pending: false,
            open: false,
        });
        this.session = null;
        this.device = null;
        useBus(this.env.bus, "voiceml:dial", ({detail}) => {
            if (this.state.status !== "registered" && !this.session) {
                return;
            }
            // The click is handled only when the number can be dialed here.
            detail.handled = this.dialFromField(detail.number, detail.leadId);
        });
        this.onHeldChanged = () => this.refreshHeld();
        onMounted(() => {
            this.bus.subscribe(HELD, this.onHeldChanged);
            this.start();
        });
        onWillUnmount(() => {
            this.bus.unsubscribe(HELD, this.onHeldChanged);
            this.stop();
        });
    }

    get keys() {
        return KEYS;
    }

    get canControl() {
        return (
            this.state.phase === "active" &&
            Boolean(this.state.callSid) &&
            !this.state.pending
        );
    }

    get canTransfer() {
        return this.canControl || Boolean(this.state.held && !this.state.phase);
    }

    toggle() {
        this.state.open = !this.state.open;
        if (this.state.open && this.state.error) {
            this.retry();
        }
    }

    // Registration

    async start({refresh = false} = {}) {
        const run = (this.run = (this.run || 0) + 1);
        const current = () => !this.stopped && this.run === run;
        try {
            this.state.status = "loading";
            const registration = refresh
                ? await this.phone.refresh()
                : await this.phone.getRegistration();
            if (!current()) {
                return;
            }
            const load = registration?.token && phoneSDKs.get(registration.sdk, null);
            if (!load) {
                this.state.status = "unconfigured";
                return;
            }
            this.sdk = registration.sdk;
            this.loadFavorites(registration.favorites_from);
            this.state.held = registration.held || false;
            this.state.status = "registering";
            const {Device} = await load();
            if (!current()) {
                return;
            }
            const device = new Device(registration.token, {
                logLevel: "error",
                closeProtection: true,
            });
            this.device = device;
            const live = () => current() && this.device === device;
            device.on("registered", () => {
                if (live()) {
                    this.state.error = "";
                    this.state.status = "registered";
                }
            });
            device.on("unregistered", () => live() && this.setOffline());
            device.on("error", (error) => live() && this.onDeviceError(error));
            device.on("tokenWillExpire", () => live() && this.refreshToken(device));
            device.on("incoming", (call) => this.incoming(device, call));
            await device.register();
        } catch {
            if (current()) {
                this.setOffline();
            }
        }
    }

    setOffline() {
        if (this.state.status === "registered") {
            this.notification.add(
                _t("The phone went offline. It reconnects by itself."),
                {
                    type: "warning",
                }
            );
        }
        this.state.status = "failed";
    }

    onDeviceError(error) {
        if (error?.code === 20104) {
            // Expired, for example while the computer slept: sign in again.
            this.refreshToken(this.device);
            return;
        }
        if (SIGN_IN_REFUSED.has(error?.code)) {
            this.state.status = "failed";
            this.state.error = _t(
                "The phone server refused this browser's sign-in. Ask an administrator to check the browser phone settings, then retry."
            );
            return;
        }
        this.setOffline();
    }

    async refreshToken(device) {
        try {
            const registration = await this.phone.refresh();
            if (this.stopped || this.device !== device) {
                return;
            }
            if (!registration?.token) {
                this.releaseDevice();
                this.state.status = "unconfigured";
                return;
            }
            device.updateToken(registration.token);
        } catch {
            if (!this.stopped && this.device === device) {
                this.setOffline();
            }
        }
    }

    retry() {
        if (this.stopped || !this.state.error) {
            return;
        }
        this.state.error = "";
        this.releaseDevice();
        this.start({refresh: true});
    }

    releaseDevice() {
        const device = this.device;
        this.device = null;
        if (this.session) {
            this.clearCall(this.session);
        }
        // Destroying ends any call, releases the microphone and signs out.
        device?.destroy();
    }

    stop() {
        this.stopped = true;
        clearTimeout(this.leaveTimer);
        this.releaseDevice();
    }

    // Calls

    incoming(device, call) {
        if (this.stopped || device !== this.device || this.session || this.dialing) {
            // Leave other tabs, and the user's own phone, ringing.
            call.ignore();
            return;
        }
        this.track(call, "incoming", call.parameters?.From || "");
        this.identifyCaller(call);
    }

    async identifyCaller(call) {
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
            if (this.session === call) {
                this.state.callerName = contact?.display_name || "";
            }
        } catch {
            // The number is still shown if contact lookup is unavailable.
        }
    }

    track(call, phase, remote) {
        this.session = call;
        Object.assign(this.state, {
            phase,
            remote,
            open: true,
            callSid: call.parameters?.CallSid || "",
        });
        call.on("accept", () => {
            if (this.session === call) {
                this.state.callSid = call.parameters?.CallSid || "";
                if (this.state.phase !== "ending") {
                    this.state.phase = "active";
                }
            }
        });
        // An outgoing call's leg is named once the provider answers it.
        call.on("ringing", () => {
            if (this.session === call && call.parameters?.CallSid) {
                this.state.callSid = call.parameters.CallSid;
            }
        });
        call.on("disconnect", () => this.clearCall(call));
        call.on("cancel", () => this.clearCall(call));
        call.on("reject", () => this.clearCall(call));
        call.on("error", () => {
            if (this.session === call && this.state.phase !== "ending") {
                this.notification.add(_t("The phone could not complete the call."), {
                    type: "warning",
                });
            }
            this.clearCall(call);
        });
    }

    clearCall(call) {
        if (!call || this.session !== call) {
            return;
        }
        clearTimeout(this.leaveTimer);
        this.session = null;
        Object.assign(this.state, {
            phase: null,
            remote: "",
            callerName: "",
            callSid: "",
            muted: false,
            onHold: false,
        });
    }

    /**
     * The other party has left this browser leg: the provider ends it, and
     * the phone hangs up itself should the provider be slow.
     */
    leave(call) {
        if (this.session !== call) {
            return;
        }
        this.state.phase = "ending";
        clearTimeout(this.leaveTimer);
        this.leaveTimer = setTimeout(() => {
            if (this.session === call) {
                call.disconnect();
                this.clearCall(call);
            }
        }, LEAVE_GRACE);
    }

    // The keypad, the directory and favorites

    get favoritesKey() {
        return `voiceml.phone.favorites:${this.sdk}:${user.userId}`;
    }

    readFavorites(key) {
        try {
            const favorites = JSON.parse(browser.localStorage.getItem(key));
            return Array.isArray(favorites)
                ? favorites.filter((number) => typeof number === "string")
                : [];
        } catch {
            // The phone can still work with an empty list.
            return [];
        }
    }

    saveFavorites() {
        try {
            browser.localStorage.setItem(
                this.favoritesKey,
                JSON.stringify(this.state.favorites)
            );
        } catch {
            // Favorites remain available for this page when storage is disabled.
        }
    }

    /**
     * The favorites of this browser, and once, those the SIP phone of an
     * earlier version kept under its own key (`legacyKey`).
     */
    loadFavorites(legacyKey) {
        this.state.favorites = this.readFavorites(this.favoritesKey);
        if (!legacyKey || legacyKey === this.favoritesKey) {
            return;
        }
        const legacy = this.readFavorites(legacyKey);
        if (legacy.length) {
            this.state.favorites = [
                ...new Set([...this.state.favorites, ...legacy]),
            ].slice(-50);
            this.saveFavorites();
        }
        // Odoo keeps naming the old key: each of the user's browsers moves its
        // own copy once, and forgets it.
        try {
            browser.localStorage.removeItem(legacyKey);
        } catch {
            // Moved again next time, which changes nothing.
        }
    }

    toggleFavorite(ev) {
        const number = ev.currentTarget.dataset.number;
        const favorites = this.state.favorites;
        this.state.favorites = favorites.includes(number)
            ? favorites.filter((favorite) => favorite !== number)
            : [...favorites, number].slice(-50);
        this.saveFavorites();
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
            this.session.sendDigits(digit);
        } else if (!this.session) {
            this.state.entry += digit;
        }
    }

    backspace() {
        this.state.entry = this.state.entry.slice(0, -1);
    }

    /**
     * Ask the server for the number to dial, in E.164 form, or false.
     *
     * @param {String} value
     * @returns {Promise<String|Boolean>}
     */
    async normalize(value) {
        if (!String(value || "").trim()) {
            return false;
        }
        const dialable = await this.orm.silent.call(
            "res.users",
            "voiceml_dial_number",
            [String(value)]
        );
        return typeof dialable === "string" && dialable ? dialable : false;
    }

    async dialFromField(value, leadId = false) {
        let number = false;
        try {
            number = await this.normalize(value);
        } catch {
            // The callback can still place the call.
        }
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

    async dial(value, leadId = false) {
        if (this.session || this.dialing) {
            this.notification.add(_t("Finish the current call before dialing again."));
            return;
        }
        const device = this.device;
        if (this.state.status !== "registered" || !device) {
            return;
        }
        if (!value) {
            this.notification.add(_t("Enter a phone number."));
            return;
        }
        this.dialing = true;
        try {
            // Odoo checks the number, the record and the caller ID, and answers
            // with a ticket; a refusal shows its own message.
            const authorized = await this.orm.call(
                "voiceml.call",
                "action_browser_call",
                [String(value).trim(), leadId || false]
            );
            if (!authorized) {
                this.notification.add(_t("The browser phone is not set up."), {
                    type: "warning",
                });
                return;
            }
            await this.connect(device, authorized.ticket, authorized.to);
            this.state.entry = "";
        } finally {
            this.dialing = false;
        }
    }

    async connect(device, ticket, remote) {
        if (this.stopped || this.device !== device) {
            return;
        }
        let call = null;
        try {
            call = await device.connect({params: {To: remote, Ticket: ticket}});
        } catch {
            if (!this.stopped) {
                this.notification.add(_t("The phone could not complete the call."), {
                    type: "warning",
                });
            }
            return;
        }
        if (this.stopped || this.device !== device || this.session) {
            call.disconnect();
            return;
        }
        this.track(call, "outgoing", remote);
    }

    answer() {
        if (this.state.phase === "incoming") {
            this.state.phase = "answering";
            this.session.accept();
        }
    }

    reject() {
        if (this.state.phase === "incoming") {
            const call = this.session;
            call.reject();
            this.clearCall(call);
        }
    }

    hangup() {
        const call = this.session;
        if (!call || this.state.phase === "ending") {
            return;
        }
        if (this.state.phase === "incoming") {
            this.reject();
            return;
        }
        this.state.phase = "ending";
        call.disconnect();
    }

    toggleMute() {
        if (this.state.phase !== "active") {
            return;
        }
        this.state.muted = !this.state.muted;
        this.session.mute(this.state.muted);
    }

    // Hold and transfer: the other party's leg is moved by Odoo

    /**
     * Hold the call on screen. An SDK that can hold a call (the VoiceML RTC
     * SDK, from 0.4.1) holds it in the call: the platform plays its hold music
     * and the same call resumes. Otherwise Odoo moves the other party to a
     * hold queue through the REST API, and Resume brings them back on a new
     * browser call.
     */
    async toggleHold() {
        if (!this.canControl) {
            return;
        }
        const call = this.session;
        if (typeof call.hold === "function") {
            await this.holdInCall(call);
            return;
        }
        this.state.pending = true;
        try {
            const held = await this.orm.call("voiceml.call", "action_browser_hold", [
                this.state.callSid,
            ]);
            this.state.held = held;
            this.leave(call);
        } finally {
            this.state.pending = false;
        }
    }

    async holdInCall(call) {
        const hold = !this.state.onHold;
        this.state.pending = true;
        try {
            await call.hold(hold);
            if (this.session === call) {
                this.state.onHold = hold;
            }
        } catch {
            if (this.session === call) {
                this.notification.add(
                    _t("The other party did not accept the hold change."),
                    {type: "warning"}
                );
            }
        } finally {
            this.state.pending = false;
        }
    }

    async resume() {
        const held = this.state.held;
        const device = this.device;
        if (!held || this.session || this.dialing || !device) {
            return;
        }
        this.dialing = true;
        try {
            const {ticket} = await this.orm.call(
                "voiceml.call",
                "action_browser_resume",
                [held.id]
            );
            this.state.held = false;
            await this.connect(device, ticket, held.remote);
        } catch (error) {
            this.refreshHeld();
            throw error;
        } finally {
            this.dialing = false;
        }
    }

    async hangupHeld() {
        const held = this.state.held;
        if (!held || this.state.pending) {
            return;
        }
        this.state.pending = true;
        try {
            await this.orm.call("voiceml.call", "action_browser_hangup_held", [
                held.id,
            ]);
            this.state.held = false;
        } catch (error) {
            this.refreshHeld();
            throw error;
        } finally {
            this.state.pending = false;
        }
    }

    /** Transfer to the number typed in the panel. */
    async transfer() {
        if (!this.canTransfer || this.state.pending) {
            return;
        }
        this.state.pending = true;
        let number = false;
        try {
            number = await this.normalize(this.state.entry);
        } finally {
            this.state.pending = false;
        }
        if (!number) {
            this.notification.add(_t("Enter the number to transfer to."));
            return;
        }
        await this.transferTo({number});
        this.state.entry = "";
    }

    /** Transfer to a colleague picked in the list. */
    async transferToColleague(ev) {
        await this.transferTo({userId: Number(ev.currentTarget.dataset.userId)});
    }

    /**
     * Send the other party, live or on hold, to a phone number or to a
     * colleague, who is rung like any call to them. The browser leg ends.
     */
    async transferTo({number = false, userId = false}) {
        if (!this.canTransfer || this.state.pending) {
            return;
        }
        const call = this.session;
        const held = call ? false : this.state.held;
        this.state.pending = true;
        try {
            await this.orm.call("voiceml.call", "action_browser_transfer", [
                number,
                held ? false : this.state.callSid,
                held ? held.id : false,
                userId,
            ]);
            this.state.colleaguesOpen = false;
            this.notification.add(_t("The call was transferred."));
            if (held) {
                this.state.held = false;
            } else {
                this.leave(call);
            }
        } finally {
            this.state.pending = false;
        }
    }

    toggleColleagues() {
        this.state.colleaguesOpen = !this.state.colleaguesOpen;
        if (this.state.colleaguesOpen) {
            this.searchColleagues();
        }
    }

    async searchColleagues() {
        const query = this.state.colleagueQuery.trim();
        try {
            const colleagues = await this.orm.call(
                "res.users",
                "voiceml_phone_colleagues",
                [query]
            );
            if (!this.stopped && query === this.state.colleagueQuery.trim()) {
                this.state.colleagues = colleagues;
            }
        } catch {
            this.notification.add(_t("Could not load colleagues."), {type: "warning"});
        }
    }

    async refreshHeld() {
        try {
            const held = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_held",
                []
            );
            if (!this.stopped) {
                this.state.held = held || false;
            }
        } catch {
            // The next change, or the next page, shows it.
        }
    }
}

/**
 * Loads the user's phone registration once per page and shows the phone in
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
                        // A newer request owns the registration.
                        resolve(pending);
                        return;
                    }
                    try {
                        resolve(
                            await orm.silent.call(
                                "res.users",
                                "voiceml_phone_registration",
                                []
                            )
                        );
                    } catch {
                        timer = setTimeout(attempt, delay);
                        delay = Math.min(RETRY_MAX, delay * 2);
                    }
                };
                attempt();
            });
        }

        function getRegistration() {
            if (!pending) {
                // Portal and public users never have a phone: ask nothing.
                pending =
                    user.isInternalUser === false ? Promise.resolve(false) : load();
            }
            return pending;
        }

        function refresh() {
            pending = null;
            return getRegistration();
        }

        getRegistration().then((registration) => {
            if (registration?.token) {
                registry
                    .category("systray")
                    .add(
                        SYSTRAY_KEY,
                        {Component: Webphone},
                        {sequence: 60, force: true}
                    );
            }
        });

        return {getRegistration, refresh};
    },
};

registry.category("services").add("voiceml_webphone", webphoneService);
