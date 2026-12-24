import {
    Component,
    onMounted,
    onWillUnmount,
    proxy,
    signal,
    useListener,
} from "@odoo/owl";
import {useBus, useService} from "@web/core/utils/hooks";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {deserializeDateTime} from "@web/core/l10n/dates";
import {AudioSettings, applyAudioChoices} from "./audio.esm";
import {MAX_MEDIA_COUNT, mediaFits} from "./attachments.esm";
import {CALL_ERRORS} from "./call_errors.esm";
import {CallActivities} from "./activities.esm";
import {CallCheck} from "./call_check.esm";
import {NumberCard} from "./card.esm";
import {RecentCalls} from "./recent.esm";
import {PRACTICE_REGISTRATION, PRACTICE_TICKET} from "./practice.esm";
import {PhoneTabs} from "./tabs.esm";
import {CallVideo, isVideoCall} from "./video.esm";
import {phoneSDKs} from "./sdk.esm";
import {registry} from "@web/core/registry";
import {useLayoutEffect} from "@web/owl2/utils";
import {user} from "@web/core/user";

const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"];
const RETRY_MIN = 2000;
const RETRY_MAX = 60000;
// How long the provider has to end a browser leg whose other party left it
// (put on hold or transferred) before the phone hangs it up itself.
const LEAVE_GRACE = 5000;
// How long another tab may take to hand its call over.
const HANDOFF_WAIT = 15000;
// The provider joins the two browsers of a video call right after the answer,
// and refuses a camera meanwhile: the caller's waits, and is tried again.
const CAMERA_WAIT = 1500;
const CAMERA_TRIES = 3;
const SYSTRAY_KEY = "voiceml_connector.webphone";
const HELD = "voiceml_phone/held";
const PARKED = "voiceml_phone/parked";
const QUEUE = "voiceml_phone/queue";
const SMS = "voiceml_phone/sms";
const CONFERENCE = "voiceml_phone/conference";
// Errors after which the device stays signed out until it gets a new token.
const SIGN_IN_REFUSED = new Set([20101, 31201, 31202, 31203, 31207]);
// Twilio and VoiceML respectively.
const TOKEN_EXPIRED = new Set([20104, 31205]);
// Twilio's default call sounds served by Odoo instead of sdk.twilio.com. Every
// Device.SoundName is listed: the SDK preloads all of them when a Device is
// built and falls back to its CDN URL for any key left out.
const TWILIO_SOUNDS_BASE = "/voiceml_twilio_phone/static/lib/twilio-voice/sounds";
const TWILIO_SOUNDS = {
    incoming: `${TWILIO_SOUNDS_BASE}/incoming.mp3`,
    outgoing: `${TWILIO_SOUNDS_BASE}/outgoing.mp3`,
    disconnect: `${TWILIO_SOUNDS_BASE}/disconnect.mp3`,
    dtmf0: `${TWILIO_SOUNDS_BASE}/dtmf-0.mp3`,
    dtmf1: `${TWILIO_SOUNDS_BASE}/dtmf-1.mp3`,
    dtmf2: `${TWILIO_SOUNDS_BASE}/dtmf-2.mp3`,
    dtmf3: `${TWILIO_SOUNDS_BASE}/dtmf-3.mp3`,
    dtmf4: `${TWILIO_SOUNDS_BASE}/dtmf-4.mp3`,
    dtmf5: `${TWILIO_SOUNDS_BASE}/dtmf-5.mp3`,
    dtmf6: `${TWILIO_SOUNDS_BASE}/dtmf-6.mp3`,
    dtmf7: `${TWILIO_SOUNDS_BASE}/dtmf-7.mp3`,
    dtmf8: `${TWILIO_SOUNDS_BASE}/dtmf-8.mp3`,
    dtmf9: `${TWILIO_SOUNDS_BASE}/dtmf-9.mp3`,
    dtmfs: `${TWILIO_SOUNDS_BASE}/dtmf-star.mp3`,
    dtmfh: `${TWILIO_SOUNDS_BASE}/dtmf-hash.mp3`,
};
// How long the dial field waits for more typing before it searches.
const SEARCH_DELAY = 250;
const MATCHES = 8;
// What belongs to the call on screen. A second line keeps its own copy while
// it waits on hold, and takes the screen back when it is switched to.
const LINE_FIELDS = [
    "phase",
    "remote",
    "callerName",
    "callerId",
    "callerChecked",
    "callerShared",
    "callerColleague",
    "callSid",
    "tones",
    "muted",
    "onHold",
    "canHoldInCall",
    "recording",
    "recordingPending",
    "reconnecting",
    "warnings",
    "chat",
    "chatUnread",
    "chatOpen",
    "chatDraft",
    "video",
    "camera",
];
const NO_CALL = {
    phase: null,
    remote: "",
    callerName: "",
    callerId: false,
    callerChecked: false,
    callerShared: false,
    callerColleague: false,
    callSid: "",
    tones: "",
    elapsed: 0,
    muted: false,
    onHold: false,
    canHoldInCall: false,
    recording: false,
    recordingPending: false,
    reconnecting: false,
    warnings: [],
    chat: [],
    chatUnread: 0,
    chatOpen: false,
    chatDraft: "",
    video: false,
    camera: "off",
    parkOpen: false,
    messagesOpen: false,
    mini: false,
    miniKeys: false,
};
// The SDKs' quality warnings that say the user is not heard at all; every other
// one is about the network. The level of the other party's sound is theirs.
const SILENT_MICROPHONE = "constant-audio-input-level";
const IGNORED_WARNINGS = new Set(["constant-audio-output-level"]);
// What a user can say was wrong, by the names both SDKs take.
const SOUND_PROBLEMS = [
    ["choppy-audio", _t("Choppy sound")],
    ["one-way-audio", _t("One side heard nothing")],
    ["audio-latency", _t("Long delay")],
    ["noisy-call", _t("Noise")],
    ["echo", _t("Echo")],
    ["dropped-call", _t("The call dropped")],
];
// How long the panel's Do Not Disturb lasts, in minutes.
const DND_MINUTES = 60;

/**
 * The browser phone in the systray. It runs the provider's RTC SDK: Odoo
 * signs a short-lived access token, authorizes each call with a single-use
 * ticket, and holds or transfers the other party through the provider's
 * REST API. Media and signalling are the SDK's alone.
 */
export class Webphone extends Component {
    static template = "voiceml_connector.Webphone";
    static components = {
        AudioSettings,
        CallActivities,
        CallCheck,
        CallVideo,
        NumberCard,
        RecentCalls,
    };

    miniRef = signal.ref();

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.phone = useService("voiceml_webphone");
        this.bus = useService("bus_service");
        this.action = useService("action");
        this.state = proxy({
            status: "loading",
            error: "",
            phase: null,
            remote: "",
            callerName: "",
            callSid: "",
            entry: "",
            // What the dial field found: contacts by name or number, and
            // colleagues by name, with their status
            matches: [],
            colleagueMatches: [],
            // Favourite colleagues by id, with their name and status
            favoriteColleagues: {},
            // The colleague on the other end of an internal call
            callerColleague: false,
            // Do Not Disturb until this time (UTC, as Odoo writes it), or false
            dndUntil: false,
            // The panel's page while there is no call: keypad, recent, favorites
            tab: "keypad",
            favorites: [],
            // The caller's contact, when exactly one readable contact has the number
            callerId: false,
            callerChecked: false,
            callerShared: false,
            // Tones sent during the call, as typed
            tones: "",
            elapsed: 0,
            ringerMuted: false,
            alerts: false,
            // Where outgoing calls are placed: this browser, or the user's phone
            ownPhone: false,
            // Practice: a simulated phone, in this page only; offered when allowed
            practice: false,
            canPractice: false,
            callFrom: "browser",
            // The audio view: devices, and the phone's checks
            audioOpen: false,
            // The company's recording policy, and the call's recording
            recordingPolicy: "off",
            recording: false,
            recordingPending: false,
            // The call on screen lost its connection, and the SDK restores it
            reconnecting: false,
            // The SDK's quality warnings in force for the call on screen
            warnings: [],
            // Messages with the colleague on this call: they go with the call
            chat: [],
            chatUnread: 0,
            chatOpen: false,
            chatDraft: "",
            // Whether the company has video calls between colleagues
            hasVideo: false,
            // The call on screen was placed as a video call; and this user's
            // camera on it: "off", "starting" or "on"
            video: false,
            camera: "off",
            // The last call can be rated: false, "ask", or "problem"
            feedback: false,
            colleaguesOpen: false,
            colleagueQuery: "",
            colleagues: [],
            muted: false,
            // The call on screen is on hold in the call itself (the SDK's hold)
            onHold: false,
            // Whether the call on screen can be held in the call (VoiceML)
            canHoldInCall: false,
            // A second call ringing during a call: Hold and answer, or Decline
            waiting: false,
            // The other line, on hold in its call while this one is on screen
            otherLine: false,
            held: false,
            // The room this browser hosts or has joined, and a pending invite
            conference: false,
            conferenceHost: false,
            conferenceInvite: false,
            conferencePending: false,
            conferenceRefreshing: false,
            conferenceNumber: "",
            // The company's parking slots, and who is parked in them
            parkSlots: 0,
            parked: [],
            // Inbound queues of which this user is an agent
            queues: [],
            queueElapsed: 0,
            parkOpen: false,
            // Texts: unread in all conversations, the list, the one open
            unread: 0,
            threads: [],
            thread: null,
            draft: "",
            attachments: [],
            sending: false,
            messagesOpen: false,
            // The number whose card is open
            cardNumber: false,
            // The mini phone during a call, and its keypad
            mini: false,
            miniKeys: false,
            // The phone is in another tab: the call as that tab shows it
            elsewhere: false,
            away: false,
            // This tab asked the one with the phone for its call
            taking: false,
            pending: false,
            dialing: false,
            open: false,
        });
        this.session = null;
        // The calls that had a conversation: only those can be rated
        this.answered = new WeakSet();
        // The text of the dial field that the contacts listed were found for
        this.searched = null;
        // The other line: {call, started, fields}; the waiting call
        this.other = null;
        this.waiting = null;
        // The call that consults the colleague or number a call goes to
        this.consultCall = null;
        this.device = null;
        // A call another tab handed over, until this one has resumed it
        this.handoff = null;
        this.conferenceCall = null;
        this.conferenceOperation = null;
        this.conferenceRefresh = null;
        // The latest request to turn the camera on: an older one gives up
        this.cameraRun = null;
        // The mini-window request in flight; a later request or cleanup wins
        this.miniOperation = null;
        // The queue entry whose incoming browser call is expected during pickup
        this.queuePickup = null;
        useBus(this.env.bus, "voiceml:dial", ({detail}) => {
            if (this.state.elsewhere) {
                // The tab with the phone places the call, when it can
                detail.handled = this.dialElsewhere(detail.number, detail.origin);
                return;
            }
            if (this.state.status !== "registered" && !this.session) {
                return;
            }
            // The click is handled only when the number can be dialed here;
            // calls from the user's phone are the Call button's own callback
            if (!this.callsFromPhone) {
                detail.handled = this.dialFromField(detail.number, detail.origin);
            }
        });
        // The mini phone moves into its own window once it is rendered
        useLayoutEffect(
            (el) => el && this.pipWindow && this.floatInWindow(el),
            () => [this.miniRef()]
        );
        this.onHeldChanged = () => this.refreshHeld();
        this.onParkedChanged = () => this.refreshParked();
        this.onQueueChanged = () => this.refreshQueues();
        // Odoo's bus says BUS:RECONNECT after an outage: notices may have been missed
        useBus(this.bus, "BUS:RECONNECT", this.onQueueChanged);
        // One clock for the visible list, measured from the server's snapshot.
        // A background tab can skip ticks, and the client clock may be skewed.
        useLayoutEffect(
            (visible) => {
                if (visible) {
                    const tick = () => {
                        const elapsed = Date.now() - this.queueFetchedAt;
                        this.state.queueElapsed = Math.max(
                            0,
                            Math.floor(elapsed / 1000)
                        );
                    };
                    tick();
                    const timer = setInterval(tick, 1000);
                    return () => clearInterval(timer);
                }
            },
            () => [this.showQueues && this.queueWaitingCount > 0, this.state.queues]
        );
        this.onText = (payload) => this.onTextReceived(payload);
        this.messagesNeedRefresh = false;
        this.textThreadGeneration = 0;
        useLayoutEffect(
            (visible) => {
                if (visible && this.messagesNeedRefresh) {
                    this.refreshVisibleMessages().then(() => this.refreshUnread());
                }
            },
            () => [this.showMessages]
        );
        this.onConferenceChanged = (payload) => this.onConferenceEvent(payload);
        useListener(browser, "keydown", (ev) => this.onKeydown(ev));
        // One tab holds the phone; the others show its call and control it
        this.tabs = new PhoneTabs(`voiceml.phone:${user.userId}`, {
            onLeader: () => this.becomePhone(),
            onFollower: () => this.followPhone(),
            onMessage: (message) => this.onTabMessage(message),
            onAsk: (name, args) => name === "dial" && this.dialForTab(args),
        });
        // The tab with the phone tells the others what its call is doing
        useLayoutEffect(
            () => this.tellTabs(),
            () => [
                this.state.elsewhere,
                this.state.status,
                this.state.phase,
                this.state.remote,
                this.state.callerName,
                this.state.elapsed,
                this.state.muted,
                this.state.onHold,
                this.state.reconnecting,
                this.state.otherLine,
                this.state.waiting,
                this.state.held,
                this.state.conference,
                this.state.conferenceHost,
                this.state.conferencePending,
                this.state.practice,
                this.state.callFrom,
                this.phoneBusy,
            ]
        );
        // A headset's, or the system's, own mute and hang-up keys act on the
        // call on screen, in the tab that has its audio
        useLayoutEffect(
            (active) => active && this.useHardwareKeys(),
            () => [this.hardwareCall]
        );
        useLayoutEffect(
            (active, muted) => active && this.hardware?.setMuted?.(muted),
            () => [this.hardwareCall, this.state.muted]
        );
        onMounted(() => {
            this.bus.subscribe(HELD, this.onHeldChanged);
            this.bus.subscribe(PARKED, this.onParkedChanged);
            this.bus.subscribe(QUEUE, this.onQueueChanged);
            this.bus.subscribe(SMS, this.onText);
            this.bus.subscribe(CONFERENCE, this.onConferenceChanged);
            this.tabs.start();
        });
        onWillUnmount(() => {
            this.bus.unsubscribe(HELD, this.onHeldChanged);
            this.bus.unsubscribe(PARKED, this.onParkedChanged);
            this.bus.unsubscribe(QUEUE, this.onQueueChanged);
            this.bus.unsubscribe(SMS, this.onText);
            this.bus.unsubscribe(CONFERENCE, this.onConferenceChanged);
            this.closeMiniWindow();
            this.tabs.stop();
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
            !this.state.pending &&
            !this.state.reconnecting &&
            !this.state.conferencePending &&
            !this.state.conference
        );
    }

    /** A single active call can become a conference; practice cannot. */
    get showConferenceButton() {
        return (
            this.state.phase === "active" &&
            Boolean(this.state.callSid) &&
            !this.state.conference &&
            !this.state.otherLine &&
            !this.state.held &&
            !this.state.waiting
        );
    }

    get canStartConference() {
        return (
            this.canControl &&
            this.showConferenceButton &&
            !this.state.practice &&
            !this.conferenceOperation
        );
    }

    /** Only the host may refresh, invite, remove, or end the whole room. */
    get canControlConference() {
        return Boolean(
            this.state.conference &&
                this.state.conferenceHost &&
                this.state.conference.state === "active" &&
                !this.state.practice &&
                !this.state.conferencePending &&
                !this.state.conferenceRefreshing
        );
    }

    /** Participant changes require the host's browser leg, not just a room. */
    get conferenceLegActive() {
        return Boolean(
            this.conferenceCall &&
                this.session === this.conferenceCall &&
                this.state.phase &&
                this.state.phase !== "ending"
        );
    }

    get canChangeParticipants() {
        return this.canControlConference && this.conferenceLegActive;
    }

    get showConferenceDisconnected() {
        return Boolean(
            this.state.conference &&
                this.state.conferenceHost &&
                !this.conferenceLegActive &&
                !this.state.conferencePending
        );
    }

    showParticipantRemove(participant) {
        return Boolean(
            this.state.conferenceHost &&
                !participant.is_host &&
                this.conferenceLegActive
        );
    }

    get hasAnotherLine() {
        return Boolean(
            this.session ||
                this.dialing ||
                this.other ||
                this.state.otherLine ||
                this.state.held ||
                this.state.waiting
        );
    }

    get canAcceptConference() {
        return Boolean(
            this.state.conferenceInvite &&
                !this.state.conference &&
                !this.state.elsewhere &&
                !this.state.practice &&
                this.state.status === "registered" &&
                this.device &&
                !this.hasAnotherLine &&
                !this.state.pending &&
                !this.state.conferencePending &&
                !this.conferenceOperation
        );
    }

    get conferenceInviteHost() {
        const host = this.state.conferenceInvite?.host;
        return (
            (typeof host === "object" && (host?.name || host?.display_name)) ||
            (typeof host === "string" && host) ||
            _t("A colleague")
        );
    }

    /** Whether ordinary call controls must stay out of a room operation. */
    get conferencing() {
        return Boolean(this.state.conference || this.state.conferencePending);
    }

    /** What the user should know of the sound of the call on screen, or "". */
    get qualityNotice() {
        const {phase, warnings, reconnecting, onHold} = this.state;
        if (phase !== "active" || reconnecting || onHold || !warnings.length) {
            return "";
        }
        if (warnings.some((name) => name !== SILENT_MICROPHONE)) {
            return _t("The network is poor: the sound may break up.");
        }
        // Muted, the microphone is silent because the user wants it so
        return this.state.muted
            ? ""
            : _t("Your microphone sends no sound. Check that it is not muted.");
    }

    get soundProblems() {
        return SOUND_PROBLEMS.map(([issue, label]) => ({issue, label}));
    }

    /** The SDK can place a test call, and this is a phone that has a provider. */
    get canCheckCalls() {
        return (
            !this.state.practice &&
            this.state.status !== "loading" &&
            typeof this.SDK?.Device?.runPreflight === "function"
        );
    }

    /** A call on screen, whatever its phase: the systray can hang it up. */
    get hasCall() {
        return Boolean(this.state.phase);
    }

    get dialing() {
        return this.state.dialing;
    }

    set dialing(value) {
        this.state.dialing = value;
    }

    /** SDK media and unfinished operations must stay with the current device. */
    get phoneBusy() {
        return Boolean(
            this.state.phase ||
                this.state.otherLine ||
                this.state.waiting ||
                this.other ||
                this.waiting ||
                this.session ||
                this.dialing ||
                this.state.pending ||
                this.state.reconnecting ||
                this.state.conference ||
                this.state.conferencePending
        );
    }

    /** The keypad shows during a call, on its tab, and before the phone is ready. */
    get showKeypad() {
        return (
            Boolean(this.state.phase) ||
            this.state.status !== "registered" ||
            this.state.tab === "keypad"
        );
    }

    get dialDisabled() {
        return this.state.status !== "registered" || this.conferencing;
    }

    get callerAvatar() {
        if (this.state.callerColleague) {
            return `/web/image/res.users/${this.state.callerColleague.id}/avatar_128`;
        }
        return `/web/image/res.partner/${this.state.callerId}/avatar_128`;
    }

    /** The caller card's name: a colleague's or a contact's, else the number. */
    get callerLabel() {
        if (this.state.callerName) {
            return this.state.callerName;
        }
        return this.state.remote.startsWith("client:")
            ? _t("A colleague")
            : this.state.remote;
    }

    get dndActive() {
        return (
            Boolean(this.state.dndUntil) &&
            deserializeDateTime(this.state.dndUntil) > luxon.DateTime.now()
        );
    }

    /** Do Not Disturb for an hour, or off: nothing rings the user meanwhile. */
    async toggleDnd() {
        const until = await this.orm.call("res.users", "voiceml_phone_dnd", [
            this.dndActive ? false : DND_MINUTES,
        ]);
        this.state.dndUntil = until || false;
    }

    /** A number no readable contact has, once the lookup said so. */
    get canCreateCaller() {
        return (
            this.state.callerChecked &&
            !this.state.callerId &&
            !this.state.callerShared &&
            /^\+\d+$/.test(this.state.remote)
        );
    }

    get canTransfer() {
        return (
            !this.state.conference &&
            !this.state.conferencePending &&
            (this.canControl || Boolean(this.state.held && !this.state.phase))
        );
    }

    get secondLineDisabled() {
        return this.state.pending || this.state.reconnecting || this.conferencing;
    }

    get switchLinesDisabled() {
        return (
            this.secondLineDisabled ||
            this.state.phase !== "active" ||
            Boolean(this.state.otherLine.reconnecting)
        );
    }

    /** A consultation takes the second line: it must be free. */
    get canConsult() {
        return (
            this.canControl &&
            !this.state.otherLine &&
            !this.state.held &&
            !this.state.waiting
        );
    }

    /** The call on hold can go to the call on screen. */
    get canJoin() {
        return this.canControl && Boolean(this.state.otherLine || this.state.held);
    }

    /** The slots show on their tab, or during a call once Park is pressed. */
    get showQueues() {
        return (
            !this.state.phase &&
            this.state.status === "registered" &&
            this.state.tab === "queues" &&
            Boolean(this.state.queues.length)
        );
    }

    get queueWaitingCount() {
        return this.state.queues.reduce(
            (total, queue) => total + queue.waiting.length,
            0
        );
    }

    canPickUpQueue(entry) {
        const retry = entry.state === "ringing" && entry.agent_id === user.userId;
        // Another agent's claim that never reached the provider can be taken over
        const takeover = entry.state === "ringing" && entry.claim_stale;
        return Boolean(
            (entry.state === "waiting" || retry || takeover) &&
                !this.session &&
                !this.dialing &&
                !this.state.pending &&
                !this.conferencing &&
                !this.state.practice &&
                this.state.status === "registered" &&
                this.device
        );
    }

    queuePickupLabel(entry) {
        return entry.state === "ringing" && entry.agent_id === user.userId
            ? "Retry"
            : "Pick up";
    }

    get showParking() {
        if (!this.state.parkSlots || this.state.status !== "registered") {
            return false;
        }
        return this.state.phase ? this.state.parkOpen : this.state.tab === "parked";
    }

    /** Conversations show on their tab, or during a call once Messages is pressed. */
    get showMessages() {
        if (!this.state.open || this.state.mini || this.state.status !== "registered") {
            return false;
        }
        return this.state.phase
            ? this.state.messagesOpen
            : this.state.tab === "messages";
    }

    get canTextCaller() {
        return /^\+\d+$/.test(this.state.remote || "");
    }

    get parkedCount() {
        return this.state.parked.filter((slot) => slot.remote).length;
    }

    toggle() {
        if (this.state.mini) {
            // The panel takes the call back from the mini phone
            this.expandMini();
            return;
        }
        this.state.open = !this.state.open;
        if (this.state.open && this.state.error) {
            this.retry();
        }
    }

    // Registration

    /** What the registration says of the user and the company, before the SDK. */
    applyRegistration(registration) {
        this.sdk = registration.sdk;
        this.loadFavorites(registration.favorites_from);
        this.loadPreferences();
        this.state.dndUntil = registration.dnd_until || false;
        this.state.recordingPolicy = registration.recording || "off";
        this.state.hasVideo = Boolean(registration.video);
        this.state.held = registration.held || false;
        this.state.conferenceInvite = registration.conference_invite || false;
        this.state.parkSlots = registration.park_slots || 0;
        this.state.ownPhone = Boolean(registration.own_phone);
        this.setQueues(registration.queues);
        // The Parked tab's count, queues, and unread texts show from the start
        this.refreshParked();
        this.refreshQueues();
        this.refreshUnread();
    }

    async start({refresh = false} = {}) {
        clearTimeout(this.startRetryTimer);
        this.startRetryTimer = null;
        const run = (this.run = (this.run || 0) + 1);
        const current = () => !this.stopped && this.run === run;
        try {
            this.state.status = "loading";
            const served = refresh
                ? await this.phone.refresh()
                : await this.phone.getRegistration();
            if (!current()) {
                return;
            }
            this.state.canPractice = Boolean(served?.practice);
            const practice = this.state.practice && this.state.canPractice;
            // Practice keeps the user's own favourites and Do Not Disturb
            const registration = practice
                ? {
                      ...PRACTICE_REGISTRATION,
                      sdk: served?.sdk || PRACTICE_REGISTRATION.sdk,
                      dnd_until: served?.dnd_until,
                      favorites_from: served?.favorites_from,
                  }
                : served;
            const load =
                registration?.token &&
                phoneSDKs.get(practice ? "practice" : registration.sdk, null);
            if (!load) {
                this.state.status = "unconfigured";
                return;
            }
            this.applyRegistration(registration);
            this.state.status = "registering";
            const {Device} = (this.SDK = await load());
            if (!current()) {
                return;
            }
            const options = {
                logLevel: "error",
                closeProtection: true,
                // A second call may ring during a call: the panel offers it
                allowIncomingWhileBusy: true,
            };
            if (!practice && registration.sdk === "twilio") {
                options.sounds = TWILIO_SOUNDS;
            }
            const device = new Device(registration.token, options);
            this.device = device;
            // The speaker test of a Twilio device plays one of these sounds
            this.testSound = options.sounds?.outgoing;
            this.applyRinger();
            applyAudioChoices(device);
            const live = () => current() && this.device === device;
            device.audio?.on?.(
                "deviceChange",
                (lost) => live() && this.onDeviceChange(lost)
            );
            device.on("registered", () => {
                if (live()) {
                    this.startRetryDelay = 0;
                    this.state.error = "";
                    this.state.status = "registered";
                    this.finishHandoff();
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
                this.scheduleStartRetry();
            }
        }
    }

    /** A start that failed (SDK not loaded, sign-in rejected) is tried again. */
    scheduleStartRetry() {
        clearTimeout(this.startRetryTimer);
        const delay = (this.startRetryDelay = Math.min(
            RETRY_MAX,
            this.startRetryDelay ? this.startRetryDelay * 2 : RETRY_MIN
        ));
        this.startRetryTimer = setTimeout(() => {
            this.startRetryTimer = null;
            if (
                this.stopped ||
                this.state.elsewhere ||
                this.state.error ||
                this.phoneBusy ||
                this.state.status !== "failed"
            ) {
                return;
            }
            this.releaseDevice();
            this.start({refresh: true});
        }, delay);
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
        if (TOKEN_EXPIRED.has(error?.code)) {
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

    refreshToken(device) {
        if (!device || this.stopped || this.device !== device) {
            return;
        }
        if (!this.tokenRefresh) {
            const renewal = this.renewToken(device).finally(() => {
                if (this.tokenRefresh === renewal) {
                    this.tokenRefresh = null;
                }
            });
            this.tokenRefresh = renewal;
        }
        return this.tokenRefresh;
    }

    async renewToken(device) {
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

    /** A device in use was unplugged: the browser falls back to its default. */
    onDeviceChange(lost) {
        if (lost?.length && this.session) {
            this.notification.add(
                _t(
                    "A microphone or speaker in use was disconnected. The phone uses the browser's default device."
                ),
                {type: "warning"}
            );
        }
    }

    toggleAudio() {
        this.state.audioOpen = !this.state.audioOpen;
    }

    /** Sign in again with a new token, when no call is in progress. */
    reconnect() {
        if (this.stopped || this.phoneBusy || this.idleHandoffTimer) {
            return;
        }
        this.state.error = "";
        this.releaseDevice();
        this.start({refresh: true});
    }

    retry() {
        if (
            this.stopped ||
            this.phoneBusy ||
            this.idleHandoffTimer ||
            !this.state.error
        ) {
            return;
        }
        this.state.error = "";
        this.releaseDevice();
        this.start({refresh: true});
    }

    releaseDevice() {
        const device = this.device;
        this.device = null;
        this.tokenRefresh = null;
        this.clearWaiting(this.waiting);
        if (this.other) {
            this.clearCall(this.other.call);
        }
        if (this.session) {
            this.clearCall(this.session);
        }
        // A registration or device change invalidates any room operation that
        // was waiting for this device. Its continuation checks the operation.
        this.conferenceOperation = null;
        this.conferenceRefresh = null;
        this.conferenceCall = null;
        this.state.conferencePending = false;
        this.state.conferenceRefreshing = false;
        // Destroying ends any call, releases the microphone and signs out.
        device?.destroy();
    }

    stop() {
        this.stopped = true;
        clearTimeout(this.startRetryTimer);
        clearTimeout(this.handoffTimer);
        clearTimeout(this.idleHandoffTimer);
        clearTimeout(this.leaveTimer);
        clearTimeout(this.searchTimer);
        this.releaseDevice();
    }

    // Calls

    incoming(device, call) {
        if (this.stopped || device !== this.device) {
            call.ignore();
            return;
        }
        if (this.state.conference || this.state.conferencePending) {
            // A room has no second line. Another call is left to other tabs
            // and to the user's own phone rather than offered as a waiting leg.
            call.ignore();
            return;
        }
        if (this.session || this.dialing) {
            // The provider can ring the picked agent before dequeue resolves.
            // Admit only the caller of the claimed queue entry; excess calls
            // still belong to other tabs or the user's own phone.
            if (!this.session && this._isQueuePickupCall(call)) {
                this.queuePickup = null;
            } else {
                // A second call during a conversation is offered; a third is
                // left to other tabs, and to the user's own phone.
                if (
                    this.session &&
                    this.state.phase === "active" &&
                    !this.other &&
                    !this.waiting
                ) {
                    this.offerWaiting(call);
                } else {
                    call.ignore();
                }
                return;
            }
        }
        this.track(call, "incoming", call.parameters?.From || "");
        this.identifyCaller(call);
        this.alertIncoming(call);
    }

    _isQueuePickupCall(call) {
        // The same number can appear twice and withheld callers use the
        // company's caller ID. Match the parameter from the selected Dial.
        const entryId = call.customParameters?.get?.("QueueEntry");
        return Boolean(
            this.queuePickup && entryId === String(this.queuePickup.entryId)
        );
    }

    /**
     * The contact on the other end: named only when exactly one contact the
     * user can read has the number, so a shared number names nobody.
     */
    async identifyCaller(call) {
        if (this.state.remote.startsWith("client:")) {
            await this.identifyColleague(call);
            return;
        }
        if (!/^\+\d+$/.test(this.state.remote)) {
            return;
        }
        try {
            const contacts = await this.orm.searchRead(
                "res.partner",
                [["phone_sanitized", "=", this.state.remote]],
                ["display_name"],
                {limit: 2}
            );
            if (this.session === call) {
                const [contact] = contacts.length === 1 ? contacts : [];
                this.state.callerName = contact?.display_name || "";
                this.state.callerId = contact?.id || false;
                // A number contacts share names nobody, and gets no new contact
                this.state.callerShared = contacts.length > 1;
                this.state.callerChecked = true;
            }
        } catch {
            // The number is still shown if contact lookup is unavailable.
        }
    }

    /** A colleague calling from their browser phone, named from their identity. */
    async identifyColleague(call) {
        try {
            const colleague = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_identify",
                [this.state.remote]
            );
            if (this.session === call && colleague) {
                this.state.callerColleague = colleague;
                this.state.callerName = colleague.name;
            }
        } catch {
            // The identity is still shown.
        }
    }

    openCaller() {
        if (this.state.callerId) {
            this.action.doAction({
                type: "ir.actions.act_window",
                res_model: "res.partner",
                res_id: this.state.callerId,
                views: [[false, "form"]],
                target: "current",
            });
        }
    }

    createCaller() {
        this.action.doAction(
            {
                type: "ir.actions.act_window",
                res_model: "res.partner",
                views: [[false, "form"]],
                target: "new",
                context: {default_phone: this.state.remote},
            },
            {
                // A contact made during the call names the caller at once.
                onClose: () => this.session && this.identifyCaller(this.session),
            }
        );
    }

    track(call, phase, remote) {
        this.session = call;
        this.forgetFeedback();
        Object.assign(this.state, {
            phase,
            remote,
            open: true,
            callSid: call.parameters?.CallSid || "",
            canHoldInCall: typeof call.hold === "function",
            video: phase === "incoming" && isVideoCall(call),
        });
        call.on("accept", () => {
            this.answered.add(call);
            if (this.session === call) {
                this.closeAlert();
                this.state.callSid = call.parameters?.CallSid || "";
                if (this.state.phase !== "ending") {
                    this.state.phase = "active";
                    this.startTimer(call);
                    this.refreshRecording(call);
                    if (phase === "outgoing") {
                        // The user asked for a video call; one who is called
                        // turns their own camera on
                        this.openCamera(call, true);
                    }
                }
            }
        });
        // An outgoing call's leg is named once the provider answers it.
        call.on("ringing", () => {
            if (this.session === call && call.parameters?.CallSid) {
                this.state.callSid = call.parameters.CallSid;
            }
        });
        call.on("disconnect", () => {
            // An SDK may say why only after the end: when the media failed
            this.unexplained = this.isWanted(call) ? call : null;
            this.clearCall(call);
        });
        call.on("cancel", () => this.clearCall(call));
        call.on("reject", () => this.clearCall(call));
        // Muted elsewhere: by a headset's key, say
        call.on("mute", (muted) => {
            if (this.session === call) {
                this.state.muted = Boolean(muted);
            }
        });
        call.on("messageReceived", (message) => this.onCallMessage(call, message));
        call.on("messageSent", (message) => this.onCallMessageSent(call, message));
        call.on("warning", (name) => this.setWarning(call, name, true));
        call.on("warning-cleared", (name) => this.setWarning(call, name, false));
        call.on("reconnecting", () => this.setReconnecting(call, true));
        call.on("reconnected", () => this.setReconnecting(call, false));
        call.on("error", (error) => this.onCallError(call, error));
    }

    /** One of the panel's calls that the user is not ending. */
    isWanted(call) {
        return Boolean(
            call &&
                (this.other?.call === call ||
                    (this.session === call && this.state.phase !== "ending"))
        );
    }

    /**
     * Not every error ends a call: a tone that was not sent leaves it up, and
     * the call must stay on screen to be hung up. The SDK's status says
     * which, once it has finished telling.
     */
    async onCallError(call, error) {
        const told = this.unexplained === call;
        if (told) {
            this.unexplained = null;
        }
        const wanted = !this.stopped && (told || this.isWanted(call));
        const reports = typeof call.status === "function";
        if (reports) {
            await Promise.resolve();
        }
        const over = !reports || call.status() === "closed";
        if (wanted) {
            this.notification.add(
                CALL_ERRORS[error?.code] ||
                    (over
                        ? _t("The phone could not complete the call.")
                        : _t("The phone reported a problem with the call.")),
                {type: "warning"}
            );
        }
        if (over) {
            this.clearCall(call);
        } else {
            this.failCallMessages(call);
        }
    }

    /** What the panel keeps of a call, on screen or on the other line. */
    lineOf(call) {
        if (call && this.session === call) {
            return this.state;
        }
        return call && this.other?.call === call ? this.other.fields : null;
    }

    /**
     * A quality warning of the SDK starts or ends for one of the calls. Only
     * its name is used: the samples and addresses behind it are not kept.
     */
    setWarning(call, name, inForce) {
        const line = this.lineOf(call);
        if (!line || typeof name !== "string" || IGNORED_WARNINGS.has(name)) {
            return;
        }
        const others = line.warnings.filter((warning) => warning !== name);
        line.warnings = inForce ? [...others, name] : others;
    }

    // Messages with the colleague on the call. The SDK sends one to the provider,
    // which hands it to Odoo, which has it delivered to the other browser's call.

    /** A colleague on a live call, and an SDK that has messages. */
    get canChat() {
        return (
            this.state.phase === "active" &&
            Boolean(this.state.callerColleague && this.state.callSid) &&
            !this.state.conference &&
            !this.state.practice &&
            typeof this.session?.sendMessage === "function"
        );
    }

    get chatDisabled() {
        return !this.state.chatDraft.trim() || this.state.reconnecting;
    }

    toggleChat() {
        this.state.chatOpen = !this.state.chatOpen;
        if (this.state.chatOpen) {
            this.state.chatUnread = 0;
        }
    }

    /** Ask Odoo, once per call, to pass this browser's messages on. */
    openCallMessages(call, callSid) {
        this.chats ??= new WeakMap();
        if (!this.chats.has(call)) {
            const opening = this.orm.call("voiceml.call", "action_browser_messages", [
                callSid,
            ]);
            this.chats.set(call, opening);
            // A refusal is not kept: the next message asks again
            opening.catch(() => this.chats.delete(call));
        }
        return this.chats.get(call);
    }

    setCallMessage(call, id, status) {
        const line = this.lineOf(call);
        if (line) {
            line.chat = line.chat.map((item) =>
                item.id === id ? {...item, status} : item
            );
        }
    }

    async sendCallMessage() {
        const call = this.session;
        const text = this.state.chatDraft.trim().slice(0, 1000);
        if (!text || !this.canChat || this.chatDisabled) {
            return;
        }
        const id = `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
        this.state.chat = [
            ...this.state.chat,
            {id, text, mine: true, status: "sending"},
        ];
        this.state.chatDraft = "";
        try {
            await this.openCallMessages(call, this.state.callSid);
            if (!this.lineOf(call)) {
                return;
            }
            const sid = call.sendMessage({
                content: {id, text},
                contentType: "application/json",
                messageType: "user-defined-message",
            });
            this.sentMessages ??= new Map();
            this.sentMessages.set(sid, id);
        } catch (error) {
            this.setCallMessage(call, id, "failed");
            if (this.lineOf(call)) {
                this.notification.add(
                    error?.data?.message || _t("The message could not be sent."),
                    {type: "warning"}
                );
            }
        }
    }

    /** The provider has it. That is not yet the colleague's browser. */
    onCallMessageSent(call, message) {
        const id = this.sentMessages?.get(message?.voiceEventSid);
        if (id) {
            this.sentMessages.delete(message.voiceEventSid);
            this.setCallMessage(call, id, "sent");
        }
    }

    failCallMessages(call) {
        const line = this.lineOf(call);
        for (const item of line?.chat || []) {
            if (item.status === "sending") {
                this.setCallMessage(call, item.id, "failed");
            }
        }
    }

    onCallMessage(call, message) {
        const line = this.lineOf(call);
        const content = message?.content;
        if (!line || !content || typeof content !== "object") {
            return;
        }
        if (typeof content.failed === "string") {
            this.setCallMessage(call, content.failed, "failed");
            return;
        }
        const {id, text} = content;
        if (
            typeof text !== "string" ||
            typeof id !== "string" ||
            !text ||
            // The provider may deliver one twice
            line.chat.some((item) => item.id === id)
        ) {
            return;
        }
        line.chat = [...line.chat, {id, text: text.slice(0, 1000), mine: false}];
        if (!line.chatOpen || line !== this.state) {
            line.chatUnread += 1;
        }
    }

    /** Rate the last call, when its SDK can take it. Nothing is sent unasked. */
    offerFeedback(call) {
        if (
            this.answered.has(call) &&
            typeof call.postFeedback === "function" &&
            !this.state.conference
        ) {
            this.rated = call;
            this.state.feedback = "ask";
        }
    }

    forgetFeedback() {
        this.rated = null;
        this.state.feedback = false;
    }

    askProblem() {
        this.state.feedback = "problem";
    }

    /** The user's answer: a good call (5), or a bad one (1) and why. */
    async sendFeedback(ev) {
        const issue = ev.currentTarget.dataset.issue;
        const call = this.rated;
        this.forgetFeedback();
        if (!call) {
            return;
        }
        try {
            await (issue ? call.postFeedback(1, issue) : call.postFeedback(5));
            this.notification.add(_t("Thank you."), {type: "success"});
        } catch {
            this.notification.add(_t("The rating could not be sent."), {
                type: "warning",
            });
        }
    }

    /**
     * The connection of a call was lost, or is back. The call stays on its
     * line meanwhile; Mute and Hang up go on working, and what needs the
     * other party waits. A call the panel has let go changes nothing.
     */
    setReconnecting(call, lost) {
        if (this.session === call) {
            this.state.reconnecting = lost;
            if (!lost) {
                this.syncHold();
                if (typeof call.isMuted === "function") {
                    this.state.muted = call.isMuted();
                }
            }
        } else if (this.other?.call === call) {
            this.other.fields.reconnecting = lost;
            this.setOther(this.other);
        }
    }

    /**
     * Whether the call is recorded, as Odoo knows it: by the number, by the
     * company's policy, or by the user. Under a policy that records every
     * call, asking starts the recording of a call answered here.
     */
    async refreshRecording(call) {
        if (
            this.state.recordingPolicy === "off" ||
            !this.state.callSid ||
            this.state.conference
        ) {
            return;
        }
        try {
            const state = await this.orm.silent.call(
                "voiceml.call",
                "action_browser_recording",
                [this.state.callSid]
            );
            if (this.session === call) {
                this.state.recording = state;
            }
        } catch {
            // The button stays disabled until the next call asks again.
        }
    }

    get canRecord() {
        return (
            this.state.phase === "active" &&
            Boolean(this.state.callSid) &&
            !this.state.conference &&
            !this.state.recordingPending &&
            !this.state.reconnecting &&
            Boolean(this.state.recording?.can_record)
        );
    }

    async toggleRecording() {
        if (!this.canRecord) {
            return;
        }
        const call = this.session;
        this.state.recordingPending = true;
        try {
            const state = await this.orm.call("voiceml.call", "action_browser_record", [
                this.state.callSid,
                !this.state.recording.recording,
            ]);
            if (this.session === call) {
                this.state.recording = state;
            }
        } finally {
            this.state.recordingPending = false;
        }
    }

    startTimer(call, started = Date.now()) {
        clearInterval(this.timer);
        this.started = started;
        this.state.elapsed = Math.floor((Date.now() - started) / 1000);
        this.timer = setInterval(() => {
            if (this.session === call) {
                this.state.elapsed = Math.floor((Date.now() - this.started) / 1000);
            }
        }, 1000);
    }

    get elapsedLabel() {
        const seconds = this.state.elapsed;
        const minutes = Math.floor(seconds / 60);
        return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
    }

    clearCall(call, preserveConference = false) {
        if (!call) {
            return;
        }
        this.clearWaiting(call);
        const consulted = this.consultCall === call;
        if (consulted) {
            this.consultCall = null;
        }
        if (this.other?.call === call) {
            // The line on hold ended: the call on screen goes on alone.
            this.other = null;
            this.state.otherLine = false;
            return;
        }
        if (this.session !== call) {
            // In particular, the old leg of a conference can disconnect after
            // its replacement joined. It must not clear that replacement.
            return;
        }
        const conferenceCall = this.conferenceCall === call;
        const conferenceHost = this.state.conferenceHost;
        if (!preserveConference && !this.stopped) {
            this.offerFeedback(call);
        }
        clearTimeout(this.leaveTimer);
        clearInterval(this.timer);
        this.closeAlert();
        this.session = null;
        if (this.state.messagesOpen) {
            // The conversation open beside the call stays, on its tab
            this.state.tab = "messages";
        }
        // The mini phone goes with the call; what is left shows in the panel
        const wasMini = this.state.mini;
        this.closeMiniWindow();
        Object.assign(this.state, NO_CALL);
        if (preserveConference) {
            // Starting or accepting a room replaces this leg, not the room.
            // Most importantly, no held or waiting line is restored here.
            this.state.open = true;
            return;
        }
        if (conferenceCall) {
            this.conferenceCall = null;
            if (conferenceHost) {
                // The host's snapshot remains only for room-level Refresh and
                // Leave until the server says done. With no conferenceCall,
                // conferenceLegActive is false and participant controls hide.
                this.state.conferenceNumber = "";
                this.state.colleaguesOpen = false;
            } else {
                // A guest leaves only their own leg, so their room UI goes now.
                this.clearConference();
            }
        }
        if (wasMini && (this.other || this.waiting || this.state.held)) {
            this.state.open = true;
        }
        if (this.other) {
            // The other line comes back on screen, still on hold.
            const line = this.other;
            this.other = null;
            this.state.otherLine = false;
            this.restoreLine(line);
        } else if (this.waiting) {
            // A call that waited rings on screen now.
            const waiting = this.waiting;
            this.clearWaiting(waiting);
            this.track(waiting, "incoming", waiting.parameters?.From || "");
            this.identifyCaller(waiting);
        }
        if (consulted) {
            this.returnToCaller();
        }
    }

    // Video calls between two colleagues' browsers. The caller chooses one when
    // placing it, for the provider joins the browsers differently: a call that
    // was not placed as a video call cannot become one.

    /** Whether this browser, this SDK and the company can make video calls. */
    get canVideo() {
        const {hasVideo, practice} = this.state;
        return (
            hasVideo &&
            !practice &&
            this.device?.meeting?.capabilities().video.status === "supported"
        );
    }

    canVideoCall(colleague) {
        return Boolean(
            this.canVideo &&
                !this.state.phase &&
                colleague?.video &&
                this.canRing(colleague)
        );
    }

    videoCallColleague(ev) {
        const userId = Number(ev.currentTarget.dataset.userId);
        this.state.matches = [];
        this.state.colleagueMatches = [];
        this.state.entry = "";
        this.dial(false, false, userId, true);
    }

    /** The pictures, and the user's camera, belong to a connected video call. */
    get showVideo() {
        return Boolean(
            this.state.video && this.state.phase === "active" && this.device?.meeting
        );
    }

    get cameraDisabled() {
        return (
            this.state.onHold ||
            this.state.reconnecting ||
            this.state.pending ||
            this.state.camera === "starting"
        );
    }

    toggleCamera() {
        if (this.cameraDisabled) {
            return;
        }
        if (this.state.camera === "on") {
            this.closeCamera(this.session);
        } else {
            this.openCamera(this.session);
        }
    }

    /**
     * Send the user's camera on the call. Whatever happens to the camera, the
     * sound of the call goes on.
     */
    async openCamera(call, wait = false) {
        const meeting = this.device?.meeting;
        if (this.session !== call || !this.showVideo || this.state.camera !== "off") {
            return;
        }
        const run = (this.cameraRun = {});
        const wanted = () => !this.stopped && this.cameraRun === run;
        this.state.camera = "starting";
        let result = null;
        for (let attempt = 0; attempt < CAMERA_TRIES; attempt++) {
            if (wait || attempt) {
                await new Promise((resolve) => setTimeout(resolve, CAMERA_WAIT));
            }
            if (!wanted()) {
                return;
            }
            result = await meeting.startVideo(call).catch(() => null);
            if (!wanted()) {
                // Turned off meanwhile: the SDK stops it after this start
                return;
            }
            if (result && result.status !== "failed") {
                break;
            }
        }
        if (result?.status === "supported") {
            this.state.camera = "on";
            return;
        }
        this.cameraRun = null;
        this.state.camera = "off";
        this.notification.add(
            result?.status === "denied"
                ? _t(
                      "The browser blocks the camera for this site. Allow it in the browser's site settings, then turn the camera on again."
                  )
                : _t("The camera could not be added. The call goes on without it."),
            {type: "warning"}
        );
    }

    /** Stop the user's camera. It is off at once, before the call is told. */
    async closeCamera(call) {
        const line = this.lineOf(call);
        if (!line || line.camera === "off") {
            return;
        }
        const starting = line.camera === "starting";
        this.cameraRun = null;
        line.camera = "off";
        const stopped = this.device?.meeting?.stopVideo(call).catch(() => null);
        if (!starting) {
            // A start still waits for the user, or the other party: not for it
            await stopped;
        }
    }

    // Two lines: a call waiting, and a call on hold beside the one on screen

    /** The call on screen, as it is now, to be put aside. */
    takeLine() {
        const fields = Object.fromEntries(
            LINE_FIELDS.map((name) => [name, this.state[name]])
        );
        const line = {call: this.session, started: this.started, fields};
        clearInterval(this.timer);
        this.session = null;
        Object.assign(this.state, NO_CALL);
        return line;
    }

    restoreLine(line) {
        this.session = line.call;
        Object.assign(this.state, line.fields);
        if (this.state.phase === "active") {
            this.startTimer(line.call, line.started);
        }
    }

    /** Put a line aside as the other line, shown in the banner. */
    setOther(line) {
        this.other = line;
        this.state.otherLine = line && {
            label: line.fields.callerName || line.fields.remote,
            remote: line.fields.remote,
            reconnecting: line.fields.reconnecting,
        };
    }

    offerWaiting(call) {
        this.waiting = call;
        const remote = call.parameters?.From || "";
        this.state.waiting = {remote, label: remote};
        // The panel opens for it, as for any call that rings; the mini phone
        // shows it itself
        if (!this.state.mini) {
            this.state.open = true;
        }
        const gone = () => this.clearWaiting(call);
        call.on("cancel", gone);
        call.on("disconnect", gone);
        call.on("reject", gone);
        call.on("error", gone);
        this.alertIncoming(call);
        this.nameWaiting(call, remote);
    }

    /** The waiting caller's name, as the caller card would show it. */
    async nameWaiting(call, remote) {
        try {
            let name = "";
            if (remote.startsWith("client:")) {
                name =
                    (
                        await this.orm.silent.call(
                            "res.users",
                            "voiceml_phone_identify",
                            [remote]
                        )
                    )?.name || "";
            } else if (/^\+\d+$/.test(remote)) {
                const contacts = await this.orm.searchRead(
                    "res.partner",
                    [["phone_sanitized", "=", remote]],
                    ["display_name"],
                    {limit: 2}
                );
                name = contacts.length === 1 ? contacts[0].display_name : "";
            }
            if (this.waiting === call && name) {
                this.state.waiting = {remote, label: name};
            }
        } catch {
            // The number is still shown.
        }
    }

    clearWaiting(call) {
        if (call && this.waiting === call) {
            this.waiting = null;
            this.state.waiting = false;
            this.closeAlert();
        }
    }

    declineWaiting() {
        const call = this.waiting;
        if (call) {
            call.reject();
            this.clearWaiting(call);
        }
    }

    /**
     * The call on screen goes on hold, and the waiting one is answered. On
     * VoiceML the first stays on its own line; on Twilio its other party
     * goes to the hold queue.
     */
    async holdAndAnswer() {
        const waiting = this.waiting;
        const current = this.session;
        if (!waiting || !current || this.secondLineDisabled) {
            return;
        }
        if (!(await this.holdForSecondLine(current))) {
            return;
        }
        if (this.session !== waiting) {
            if (this.waiting !== waiting) {
                // Its caller gave up meanwhile: back to the one on hold
                await this.returnToCaller();
                return;
            }
            // On Twilio, the first call's end already brought it on screen
            this.clearWaiting(waiting);
            this.track(waiting, "incoming", waiting.parameters?.From || "");
            this.identifyCaller(waiting);
        }
        await this.answer();
    }

    /**
     * Whether the SDK carries a second call. A Device is for one call unless
     * asked otherwise: beside a call on hold, `connect()` refuses, and
     * `accept()` ends the call on hold. An SDK that says it can has controls
     * that keep the other line.
     */
    canCarry(control) {
        return Boolean(this.device?.capabilities?.[control]?.supported);
    }

    /** VoiceML: hold the call on screen in its call, and free the screen. */
    async holdAndDial() {
        const current = this.session;
        if (!current || !this.canControl || this.other) {
            return;
        }
        if (await this.holdForSecondLine(current)) {
            this.state.tab = "keypad";
        }
    }

    /** Hold the call on screen so that another can take it. True when it did. */
    async holdForSecondLine(current) {
        if (this.state.conference || this.state.conferencePending) {
            return false;
        }
        this.state.pending = true;
        try {
            if (typeof current.hold === "function") {
                await this.closeCamera(current);
                await current.hold(true);
                if (this.session !== current) {
                    return false;
                }
                this.state.onHold = true;
                this.setOther(this.takeLine());
                return true;
            }
            // Twilio: Odoo moves the other party to the hold queue; this leg
            // is left at once, for the next call to take the microphone
            const held = await this.orm.call("voiceml.call", "action_browser_hold", [
                this.state.callSid,
            ]);
            this.state.held = held;
            current.disconnect();
            this.clearCall(current);
            return true;
        } catch (error) {
            // Odoo's own refusal says why: a call already on hold, say
            this.notification.add(
                error?.data?.message ||
                    _t("The other party did not accept the hold change."),
                {type: "warning"}
            );
            return false;
        } finally {
            this.state.pending = false;
        }
    }

    /** VoiceML: hold the call on screen, and take the other line off hold. */
    async switchLines() {
        const current = this.session;
        const other = this.other;
        if (!current || !other || this.switchLinesDisabled) {
            return;
        }
        this.state.pending = true;
        let held = false;
        try {
            // Nobody on hold sees the user
            await this.closeCamera(current);
            if (this.canCarry("swap")) {
                // Undoes itself when either party refuses
                await this.device.swapCall(other.call);
            } else {
                await current.hold(true);
                held = true;
                await other.call.hold(false);
            }
            if (this.session !== current || this.other !== other) {
                // One of them ended meanwhile: the line left is as it is
                this.syncHold();
                return;
            }
            this.state.onHold = true;
            const line = this.takeLine();
            this.restoreLine({...other, fields: {...other.fields, onHold: false}});
            this.setOther(line);
        } catch {
            if (held) {
                // The other line stayed on hold: so does nothing else change
                await current.hold(false).catch(() => {
                    this.state.onHold = true;
                });
            }
            this.syncHold();
            this.notification.add(
                _t("The other party did not accept the hold change."),
                {type: "warning"}
            );
        } finally {
            this.state.pending = false;
        }
    }

    /** The hold state of the call on screen, as the SDK has it. */
    syncHold() {
        if (typeof this.session?.isOnHold === "function") {
            this.state.onHold = this.session.isOnHold();
        }
    }

    /** VoiceML: no call on screen, so the other line comes back off hold. */
    async resumeLine() {
        const other = this.other;
        if (
            !other ||
            this.session ||
            this.state.pending ||
            this.state.conference ||
            this.state.conferencePending
        ) {
            return;
        }
        this.state.pending = true;
        try {
            await other.call.hold(false);
            if (this.other !== other) {
                // It ended meanwhile
                return;
            }
            this.setOther(null);
            this.restoreLine({...other, fields: {...other.fields, onHold: false}});
        } catch {
            this.notification.add(
                _t("The other party did not accept the hold change."),
                {type: "warning"}
            );
        } finally {
            this.state.pending = false;
        }
    }

    endOtherLine() {
        this.other?.call.disconnect();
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

    // Attended transfer: consult first, then transfer or come back

    /** Consult the number typed in the panel before transferring to it. */
    async consult() {
        if (!this.canConsult) {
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
            this.notification.add(_t("Enter the number to consult."));
            return;
        }
        await this.consultWith({number});
    }

    async consultColleague(ev) {
        await this.consultWith({userId: Number(ev.currentTarget.dataset.userId)});
    }

    /**
     * The call on screen goes on hold, as for a second line, and the
     * colleague or number is called. Transfer then sends the call on hold to
     * them; hanging up brings the caller back off hold.
     */
    async consultWith({number = false, userId = false}) {
        const current = this.session;
        if (!this.canConsult || !(await this.holdForSecondLine(current))) {
            return;
        }
        this.state.colleaguesOpen = false;
        try {
            await this.dial(number, false, userId);
        } finally {
            if (this.session) {
                this.consultCall = this.session;
            } else {
                // Refused, or ended already: nobody to consult
                this.returnToCaller();
            }
        }
    }

    /** A consultation ended without a transfer: the caller comes back off hold. */
    async returnToCaller() {
        const call = this.session;
        if (!call && this.other) {
            await this.resumeLine();
        } else if (call && this.state.onHold && typeof call.hold === "function") {
            await this.holdInCall(call);
        } else if (!call && this.state.held) {
            await this.resume().catch(() =>
                this.notification.add(
                    _t("The call on hold could not be resumed: press Resume."),
                    {type: "warning"}
                )
            );
        }
    }

    /**
     * The call on hold goes to the call on screen, and the browser leaves
     * both. Should the caller not follow, the other party is told, and the
     * caller comes back once this call ends.
     */
    async completeTransfer() {
        const call = this.session;
        if (!this.canJoin) {
            return;
        }
        const other = this.other;
        const held = other ? false : this.state.held;
        if (this.state.practice) {
            this.consultCall = null;
            this.notification.add(_t("Practice: the two calls would be joined now."));
            this.setOther(null);
            other?.call.disconnect();
            call.disconnect();
            return;
        }
        this.state.pending = true;
        try {
            const joined = await this.orm.call("voiceml.call", "action_browser_join", [
                this.state.callSid,
                other ? other.fields.callSid : false,
                held ? held.id : false,
            ]);
            if (!joined) {
                this.consultCall = call;
                this.notification.add(
                    _t(
                        "The transfer could not be completed: the call on hold comes back."
                    ),
                    {type: "warning"}
                );
                return;
            }
            this.consultCall = null;
            this.notification.add(_t("The call was transferred."));
            if (other) {
                // Its other party is gone: the leg is left at once
                this.setOther(null);
                other.call.disconnect();
            } else {
                this.state.held = false;
            }
            this.leave(call);
        } finally {
            this.state.pending = false;
        }
    }

    // Conferences: a host room, and browser invitations to a colleague

    beginConferenceOperation(kind) {
        if (this.conferenceOperation || this.state.conferencePending) {
            return null;
        }
        const operation = {kind};
        this.conferenceOperation = operation;
        this.state.conferencePending = true;
        return operation;
    }

    finishConferenceOperation(operation) {
        if (this.conferenceOperation !== operation) {
            return false;
        }
        this.conferenceOperation = null;
        this.state.conferencePending = false;
        return true;
    }

    conferenceError(error, fallback) {
        if (!this.stopped) {
            this.notification.add(error?.data?.message || fallback, {
                type: "warning",
            });
        }
    }

    refusePracticeConference() {
        this.notification.add(_t("Practice: conferences are not available."));
    }

    clearConference() {
        this.conferenceCall = null;
        this.state.conference = false;
        this.state.conferenceHost = false;
        this.state.conferenceNumber = "";
        this.state.colleaguesOpen = false;
    }

    /** Forget the room and end its current browser leg, if it has one. */
    endConferenceLocally() {
        const call = this.conferenceCall;
        if (call && this.session === call) {
            this.state.phase = "ending";
            // The leg goes while the room is still known, also when its
            // disconnect is synchronous: a conference leg is not rated.
            call.disconnect();
            this.clearCall(call);
        }
        this.clearConference();
    }

    /** Apply a snapshot only while the same room is still on screen. */
    applyConferenceSnapshot(snapshot) {
        if (!snapshot || this.state.conference?.id !== snapshot.id) {
            return false;
        }
        if (snapshot.state === "done") {
            this.endConferenceLocally();
        } else {
            this.state.conference = snapshot;
        }
        return true;
    }

    /** Bus mail for the host's room, and for a colleague's pending invite. */
    onConferenceEvent(payload) {
        if (!payload?.id) {
            return;
        }
        if (payload.kind === "invite") {
            if (payload.company_id && payload.company_id !== user.activeCompany?.id) {
                // Accepted from here it would be looked for in this company
                return;
            }
            this.state.conferenceInvite = {
                id: payload.id,
                host: payload.host,
            };
            if (!this.state.elsewhere && !this.state.mini) {
                this.state.open = true;
            }
            return;
        }
        if (payload.kind === "invite-end") {
            if (this.state.conferenceInvite?.id === payload.id) {
                this.state.conferenceInvite = false;
            }
            if (
                this.state.conference?.id === payload.id &&
                !this.state.conferenceHost
            ) {
                // A removed guest can receive this before the SDK disconnect.
                this.endConferenceLocally();
            }
            return;
        }
        if (payload.kind === "state" && this.state.conference?.id === payload.id) {
            if (payload.conference) {
                // Newer servers authorize and send the whole snapshot. Guests
                // apply it directly; only hosts may call the state RPC.
                this.applyConferenceSnapshot(payload.conference);
            } else if (payload.state === "done") {
                // Legacy done notifications need no RPC for either role.
                this.endConferenceLocally();
            } else {
                // Legacy active notifications refresh only where allowed;
                // refreshConference itself refuses this host-only RPC for guests.
                this.refreshConference();
            }
        }
    }

    /** Refresh the host's participant list from the provider through Odoo. */
    async refreshConference() {
        if (!this.canControlConference) {
            return false;
        }
        const id = this.state.conference.id;
        const refresh = {};
        this.conferenceRefresh = refresh;
        this.state.conferenceRefreshing = true;
        try {
            const snapshot = await this.orm.silent.call(
                "voiceml.call",
                "action_browser_conference_state",
                [id]
            );
            if (
                this.conferenceRefresh === refresh &&
                this.state.conference?.id === id
            ) {
                return this.applyConferenceSnapshot(snapshot);
            }
        } catch (error) {
            if (
                this.conferenceRefresh === refresh &&
                this.state.conference?.id === id
            ) {
                this.conferenceError(
                    error,
                    _t("The conference state could not be refreshed.")
                );
            }
        } finally {
            if (this.conferenceRefresh === refresh) {
                this.conferenceRefresh = null;
                this.state.conferenceRefreshing = false;
            }
        }
        return false;
    }

    conferenceOperationCurrent(operation, device, inviteId = false) {
        return Boolean(
            !this.stopped &&
                this.device === device &&
                this.conferenceOperation === operation &&
                (!inviteId || this.state.conferenceInvite?.id === inviteId)
        );
    }

    conferenceReconnectFailed(current, authorized) {
        return Boolean(current && authorized && !this.conferenceCall);
    }

    reconnectedConference(current) {
        return Boolean(
            current && this.conferenceCall && this.session === this.conferenceCall
        );
    }

    async leaveCancelledConference(authorized, operation) {
        try {
            await this.orm.call("voiceml.call", "action_browser_conference_leave", [
                authorized.conference.id,
            ]);
        } catch (error) {
            this.conferenceError(
                error,
                _t("The conference could not be ended after hangup.")
            );
        } finally {
            if (this.conferenceOperation === operation) {
                this.clearConference();
            }
        }
    }

    /** Connect a ticket and retain its call only for the same live operation. */
    async reconnectConference(device, authorized, operation) {
        const joined = this.session
            ? null
            : await this.connect(device, authorized.ticket, authorized.remote);
        if (this.conferenceOperation !== operation) {
            if (joined && this.session === joined) {
                joined.disconnect();
                this.clearCall(joined);
            }
            return null;
        }
        if (operation.cancelled) {
            if (joined && this.session === joined) {
                joined.disconnect();
                this.clearCall(joined);
            }
            await this.leaveCancelledConference(authorized, operation);
            return null;
        }
        if (joined && this.session === joined) {
            if (this.state.conference?.id === authorized.conference.id) {
                this.conferenceCall = joined;
            } else {
                // The room ended while the provider was connecting the leg.
                joined.disconnect();
                this.clearCall(joined);
            }
        }
        return this.conferenceCall;
    }

    rejectConferenceJoin(id) {
        if (this.state.conference?.id === id) {
            // Guests cannot refresh or control the host's room. Keep the
            // still-pending invitation so the user can try again.
            this.clearConference();
        }
        this.notification.add(
            this.state.conferenceInvite?.id === id
                ? _t(
                      "The browser could not join the conference. The invitation is still available."
                  )
                : _t("The browser could not join the conference."),
            {type: "warning"}
        );
    }

    /** Start a room, drop only the old leg, and rejoin with its host ticket. */
    async startConference() {
        if (this.state.practice) {
            this.refusePracticeConference();
            return false;
        }
        if (!this.canStartConference) {
            return false;
        }
        const call = this.session;
        const device = this.device;
        const operation = this.beginConferenceOperation("start");
        if (!operation) {
            return false;
        }
        operation.cancelled = false;
        let authorized = null;
        let current = false;
        try {
            authorized = await this.orm.call(
                "voiceml.call",
                "action_browser_conference",
                [this.state.callSid]
            );
            if (!this.conferenceOperationCurrent(operation, device)) {
                return false;
            }
            if (operation.cancelled) {
                this.clearCall(call);
                await this.leaveCancelledConference(authorized, operation);
                return false;
            }
            // Set the room before clearing the old leg: its disconnect can be
            // synchronous, and must not erase the snapshot or restore a line.
            this.state.conference = authorized.conference;
            this.state.conferenceHost = true;
            this.state.parkOpen = false;
            this.state.colleaguesOpen = false;
            this.clearCall(call, true);
            // The local leg is detached first. Even a synchronous disconnect
            // event now fails the session identity check in clearCall and
            // cannot erase the preserved room or its replacement.
            call.disconnect();
            await this.reconnectConference(device, authorized, operation);
        } catch (error) {
            if (!authorized && this.conferenceOperation === operation) {
                this.conferenceError(error, _t("The conference could not be started."));
            }
        } finally {
            current = this.finishConferenceOperation(operation);
        }
        if (
            this.conferenceReconnectFailed(current, authorized) &&
            this.state.conference?.id === authorized.conference.id
        ) {
            this.notification.add(
                _t(
                    "The browser could not rejoin the conference. Its state is kept here; refresh it or leave the conference."
                ),
                {type: "warning"}
            );
            await this.refreshConference();
            return false;
        }
        return this.reconnectedConference(current);
    }

    /** Run one host change and apply its returned participant snapshot. */
    async changeConference(kind, method, args, errorMessage) {
        if (!this.canChangeParticipants) {
            return false;
        }
        const operation = this.beginConferenceOperation(kind);
        if (!operation) {
            return false;
        }
        const id = this.state.conference.id;
        try {
            const snapshot = await this.orm.call("voiceml.call", method, args);
            if (
                this.conferenceOperation !== operation ||
                this.state.conference?.id !== id
            ) {
                return false;
            }
            return this.applyConferenceSnapshot(snapshot);
        } catch (error) {
            if (this.conferenceOperation === operation) {
                this.conferenceError(error, errorMessage);
            }
            return false;
        } finally {
            this.finishConferenceOperation(operation);
        }
    }

    /** Invite a PSTN number, normalized by Odoo to E.164 first. */
    async inviteConferenceNumber() {
        if (!this.canChangeParticipants) {
            return false;
        }
        const operation = this.beginConferenceOperation("invite-number");
        if (!operation) {
            return false;
        }
        const id = this.state.conference.id;
        try {
            const number = await this.normalize(this.state.conferenceNumber);
            if (!number) {
                this.notification.add(_t("Enter the number to invite."));
                return false;
            }
            const snapshot = await this.orm.call(
                "voiceml.call",
                "action_browser_conference_invite",
                [id, number, false]
            );
            if (
                this.conferenceOperation !== operation ||
                this.state.conference?.id !== id
            ) {
                return false;
            }
            const applied = this.applyConferenceSnapshot(snapshot);
            if (applied && this.state.conference?.id === id) {
                this.state.conferenceNumber = "";
            }
            return applied;
        } catch (error) {
            if (this.conferenceOperation === operation) {
                this.conferenceError(
                    error,
                    _t("The number could not be invited to the conference.")
                );
            }
            return false;
        } finally {
            this.finishConferenceOperation(operation);
        }
    }

    /** Invite a colleague from the same searchable list used for transfers. */
    async inviteConferenceColleague(ev) {
        const userId = Number(ev.currentTarget.dataset.userId);
        const colleague = this.state.colleagues.find(
            (candidate) => candidate.id === userId
        );
        if (colleague && !this.canInviteColleague(colleague)) {
            return false;
        }
        const invited = await this.changeConference(
            "invite-colleague",
            "action_browser_conference_invite",
            [this.state.conference?.id, false, userId],
            _t("The colleague could not be invited to the conference.")
        );
        if (invited) {
            this.state.colleaguesOpen = false;
        }
        return invited;
    }

    async removeConferenceParticipant(ev) {
        const participantId = Number(ev.currentTarget.dataset.participantId);
        if (!participantId) {
            return false;
        }
        return this.changeConference(
            "remove",
            "action_browser_conference_remove",
            [this.state.conference?.id, participantId],
            _t("The participant could not be removed from the conference.")
        );
    }

    /** End the room for everybody, including legs which have not joined. */
    async leaveConference() {
        if (!this.canControlConference) {
            return false;
        }
        const operation = this.beginConferenceOperation("leave");
        if (!operation) {
            return false;
        }
        const id = this.state.conference.id;
        try {
            await this.orm.call("voiceml.call", "action_browser_conference_leave", [
                id,
            ]);
            if (
                this.conferenceOperation === operation &&
                this.state.conference?.id === id
            ) {
                this.endConferenceLocally();
                return true;
            }
        } catch (error) {
            if (this.conferenceOperation === operation) {
                this.conferenceError(error, _t("The conference could not be ended."));
            }
        } finally {
            this.finishConferenceOperation(operation);
        }
        return false;
    }

    /** Accept a colleague invitation and join as a guest, never as host. */
    async acceptConference() {
        if (this.state.practice) {
            this.refusePracticeConference();
            return false;
        }
        const invite = this.state.conferenceInvite;
        if (!invite) {
            return false;
        }
        if (!this.canAcceptConference) {
            if (this.hasAnotherLine) {
                this.notification.add(
                    _t("Finish the current call before joining the conference.")
                );
            }
            return false;
        }
        const device = this.device;
        const id = invite.id;
        const operation = this.beginConferenceOperation("accept");
        if (!operation) {
            return false;
        }
        let authorized = null;
        let current = false;
        try {
            authorized = await this.orm.call(
                "voiceml.call",
                "action_browser_conference_accept",
                [id]
            );
            if (!this.conferenceOperationCurrent(operation, device, id)) {
                return false;
            }
            this.state.conference = authorized.conference;
            this.state.conferenceHost = false;
            const joined = await this.reconnectConference(
                device,
                authorized,
                operation
            );
            if (joined && this.state.conferenceInvite?.id === id) {
                this.state.conferenceInvite = false;
            }
        } catch (error) {
            if (!authorized && this.conferenceOperation === operation) {
                this.conferenceError(
                    error,
                    _t("The conference invitation could not be accepted.")
                );
            }
        } finally {
            current = this.finishConferenceOperation(operation);
        }
        if (this.conferenceReconnectFailed(current, authorized)) {
            this.rejectConferenceJoin(id);
            return false;
        }
        return this.reconnectedConference(current);
    }

    async declineConference() {
        if (this.state.practice) {
            this.refusePracticeConference();
            return false;
        }
        const invite = this.state.conferenceInvite;
        if (!invite || this.conferenceOperation || this.state.conferencePending) {
            return false;
        }
        const id = invite.id;
        const operation = this.beginConferenceOperation("decline");
        if (!operation) {
            return false;
        }
        try {
            await this.orm.call("voiceml.call", "action_browser_conference_decline", [
                id,
            ]);
            if (this.state.conferenceInvite?.id === id) {
                this.state.conferenceInvite = false;
            }
            return true;
        } catch (error) {
            this.conferenceError(
                error,
                _t("The conference invitation could not be declined.")
            );
            return false;
        } finally {
            this.finishConferenceOperation(operation);
        }
    }

    // Texts: conversations with a number, through the provider's messaging

    async refreshUnread() {
        try {
            const unread = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_unread",
                []
            );
            if (!this.stopped) {
                this.state.unread = unread || 0;
            }
        } catch {
            // The next text, or the next page, shows it.
        }
    }

    async refreshThreads() {
        try {
            const threads = await this.orm.call(
                "res.users",
                "voiceml_phone_threads",
                []
            );
            if (!this.stopped) {
                this.state.threads = threads || [];
                this.state.unread = this.state.threads.reduce(
                    (total, thread) => total + thread.unread,
                    0
                );
            }
        } catch {
            this.notification.add(_t("Could not load the texts."), {type: "warning"});
        }
    }

    showThread(thread) {
        this.state.thread = {
            ...thread,
            messages: thread.messages.map((message) => ({
                ...message,
                attachments: message.attachments || [],
                when: deserializeDateTime(message.date).toLocaleString(
                    luxon.DateTime.DATETIME_SHORT
                ),
            })),
        };
    }

    resetTextComposer() {
        this.state.thread = null;
        this.state.draft = "";
        this.state.attachments = [];
        this.state.sending = false;
        return ++this.textThreadGeneration;
    }

    isCurrentTextThread(generation) {
        return !this.stopped && generation === this.textThreadGeneration;
    }

    /** Open the conversation with a number: on its tab, or beside the call. */
    async openThread(number) {
        if (!number) {
            return;
        }
        if (this.state.phase) {
            this.state.messagesOpen = true;
        } else {
            this.state.tab = "messages";
        }
        const generation = this.resetTextComposer();
        const thread = await this.orm.call("res.users", "voiceml_phone_thread", [
            number,
        ]);
        if (thread && this.isCurrentTextThread(generation)) {
            this.showThread(thread);
            this.refreshUnread();
        }
    }

    pickThread(ev) {
        return this.openThread(ev.currentTarget.dataset.number);
    }

    closeThread() {
        this.resetTextComposer();
        this.refreshThreads();
    }

    toggleMessages() {
        this.state.messagesOpen = !this.state.messagesOpen;
        if (this.state.messagesOpen && !this.state.thread) {
            this.refreshThreads();
        }
    }

    /** Text the number typed in the dial field. */
    async textEntry() {
        const number = await this.normalize(this.state.entry);
        if (!number) {
            this.notification.add(_t("Enter the number to text."));
            return;
        }
        this.state.entry = "";
        await this.openThread(number);
    }

    textCaller() {
        return this.openThread(this.state.remote);
    }

    callThread() {
        return this.dial(this.state.thread?.number);
    }

    async attachFiles(ev) {
        const input = ev?.target;
        const files = Array.from(input?.files || []);
        if (input) {
            input.value = "";
        }
        if (!files.length || !this.state.thread) {
            return;
        }
        if (this.state.practice) {
            this.notification.add(_t("Practice: files are not uploaded."));
            return;
        }
        // By their sizes, before any of them is read into memory
        if (this.attachmentsTooLarge(files)) {
            return;
        }
        const generation = this.textThreadGeneration;
        for (const file of files) {
            if (this.attachmentsFull()) {
                return;
            }
            try {
                const bytes = new Uint8Array(await file.arrayBuffer());
                if (!this.isCurrentTextThread(generation) || this.attachmentsFull()) {
                    return;
                }
                // Files chosen meanwhile count too
                if (this.attachmentsTooLarge([{size: bytes.length}])) {
                    return;
                }
                this.state.attachments.push(this.textAttachment(file, bytes));
            } catch {
                if (!this.isCurrentTextThread(generation)) {
                    return;
                }
                this.notification.add(_t("Could not read that file."), {
                    type: "warning",
                });
            }
        }
    }

    textAttachment(file, bytes) {
        let binary = "";
        for (let offset = 0; offset < bytes.length; offset += 0x8000) {
            binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
        }
        const mimetype = file.type || "";
        this.attachmentKey = (this.attachmentKey || 0) + 1;
        return {
            id: this.attachmentKey,
            name: file.name || "attachment",
            mimetype,
            image: mimetype.startsWith("image/"),
            size: bytes.length,
            data: btoa(binary),
        };
    }

    attachmentsTooLarge(files) {
        if (mediaFits(this.state.attachments, files)) {
            return false;
        }
        this.notification.add(
            _t("A picture message can carry at most 5 MB of media."),
            {type: "warning"}
        );
        return true;
    }

    attachmentsFull() {
        if (this.state.attachments.length >= MAX_MEDIA_COUNT) {
            this.notification.add(
                _t("A picture message can carry at most %s files.", MAX_MEDIA_COUNT)
            );
            return true;
        }
        return false;
    }

    removeAttachment(ev) {
        const id = Number(ev.currentTarget.dataset.id);
        this.state.attachments = this.state.attachments.filter(
            (attachment) => attachment.id !== id
        );
    }

    async sendText() {
        const thread = this.state.thread;
        const draft = this.state.draft;
        const body = draft.trim();
        const attachments = [...this.state.attachments];
        if (!thread || (!body && !attachments.length) || this.state.sending) {
            return;
        }
        if (this.state.practice) {
            // A practice text reaches nobody either
            this.notification.add(_t("Practice: the text would be sent now."));
            this.state.draft = "";
            this.state.attachments = [];
            return;
        }
        const generation = this.textThreadGeneration;
        const sentIds = new Set(attachments.map(({id}) => id));
        this.state.sending = true;
        try {
            const payload = attachments.map(({name, mimetype, data}) => ({
                name,
                mimetype,
                data,
            }));
            const args = [thread.number, body];
            if (payload.length) {
                args.push(payload);
            }
            const updated = await this.orm.call(
                "res.users",
                "voiceml_phone_text",
                args
            );
            if (this.isCurrentTextThread(generation)) {
                if (this.state.draft === draft) {
                    this.state.draft = "";
                }
                this.state.attachments = this.state.attachments.filter(
                    ({id}) => !sentIds.has(id)
                );
                this.showThread(updated);
            }
        } catch (error) {
            if (!this.stopped) {
                this.notification.add(
                    error?.data?.message || _t("Could not send the text."),
                    {type: "warning"}
                );
            }
        } finally {
            if (this.isCurrentTextThread(generation)) {
                this.state.sending = false;
            }
        }
    }

    async refreshVisibleMessages() {
        this.messagesNeedRefresh = false;
        const number = this.state.thread?.number;
        if (!number) {
            await this.refreshThreads();
            return;
        }
        const generation = this.textThreadGeneration;
        try {
            const thread = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_thread",
                [number]
            );
            if (thread && this.isCurrentTextThread(generation)) {
                this.showThread(thread);
            }
        } catch {
            if (this.isCurrentTextThread(generation)) {
                this.messagesNeedRefresh = true;
            }
        }
    }

    /**
     * Loading a thread marks it read. A hidden conversation stays unread
     * until it is visible again.
     */
    async onTextReceived() {
        const before = this.state.unread;
        if (this.showMessages) {
            await this.refreshVisibleMessages();
        } else {
            this.messagesNeedRefresh = true;
        }
        await this.refreshUnread();
        if (this.state.unread > before) {
            this.notification.add(_t("New text."));
        }
    }

    // Tabs: one holds the phone, the others show its call and control it

    /** This tab holds the phone now: it registers the device. */
    becomePhone() {
        this.state.elsewhere = false;
        this.state.away = false;
        // Taken from another tab, or inherited after following one, the held
        // call, invites and token have to be the server's as of now: the
        // registration of this page's load may be hours old
        const refresh = Boolean(this.takenOver || this.followed);
        this.takenOver = false;
        this.start({refresh});
    }

    /** Another tab holds the phone: this one lets the device go and follows. */
    followPhone() {
        clearTimeout(this.idleHandoffTimer);
        this.idleHandoffTimer = null;
        clearTimeout(this.startRetryTimer);
        this.startRetryTimer = null;
        this.followed = true;
        // A registration still under way is this tab's no longer
        this.run = (this.run || 0) + 1;
        this.releaseDevice();
        this.clearConference();
        // Practice was this tab's phone: it ends with it
        this.state.practice = false;
        this.state.elsewhere = true;
        this.state.status = "elsewhere";
        this.tabs.post({type: "hello"});
        this.refreshUnread();
    }

    /** What the other tabs show of this tab's phone. */
    tellTabs() {
        if (!this.tabs?.leader || this.state.elsewhere) {
            return;
        }
        const {status, phase, remote, callerName, elapsed, muted, onHold} = this.state;
        // A plain copy: a message carries no reactive object
        const copy = (value) => (value ? JSON.parse(JSON.stringify(value)) : false);
        this.tabs.post({
            type: "state",
            state: {
                status,
                phase,
                remote,
                callerName,
                elapsed,
                muted,
                onHold,
                reconnecting: this.state.reconnecting,
                busy: this.phoneBusy,
                canHandOver: this.canHandOver,
                canControl: this.canControl,
                secondLineDisabled: this.secondLineDisabled,
                practice: this.state.practice,
                callsFromPhone: this.callsFromPhone,
                otherLine: copy(this.state.otherLine),
                waiting: copy(this.state.waiting),
                held: copy(this.state.held),
                conference: copy(this.state.conference),
                conferenceHost: this.state.conferenceHost,
                conferencePending: this.state.conferencePending,
            },
        });
    }

    onTabMessage(message) {
        if (this.tabs.leader) {
            if (message?.type === "hello") {
                this.tellTabs();
            } else if (message?.type === "command") {
                this.runCommand(message);
            } else if (message?.type === "handoff") {
                this.handOver(message.id, message.idle, message.until);
            }
            return;
        }
        if (message?.type === "handoff-ready" || message?.type === "handoff-refused") {
            this.onHandoffAnswer(message);
            return;
        }
        if (message?.type === "state") {
            const ringing = message.state.phase === "incoming" || message.state.waiting;
            const wasRinging =
                this.state.away?.phase === "incoming" || this.state.away?.waiting;
            this.state.away = message.state;
            if (ringing && !wasRinging) {
                // A call rings in the other tab: this one shows it too
                this.state.open = true;
            }
        }
    }

    /**
     * A command from another tab, for the call in this one: only from a tab
     * that shows this tab's phone, for while the phone moves, two may hold it.
     */
    runCommand({name, to}) {
        if (to !== this.tabs.id) {
            return;
        }
        const commands = {
            answer: () => this.answer(),
            reject: () => this.reject(),
            hangup: () => this.hangup(),
            toggleMute: () => this.toggleMute(),
            toggleHold: () => this.toggleHold(),
            switchLines: () => this.switchLines(),
            holdAndAnswer: () => this.holdAndAnswer(),
            declineWaiting: () => this.declineWaiting(),
            resume: () => this.resume(),
            hangupHeld: () => this.hangupHeld(),
        };
        commands[name]?.();
    }

    /**
     * A Call button in this tab: the tab with the phone dials it, when it is
     * ready, on no call, not practising and not placing calls from the
     * user's phone; otherwise the button places its own callback. That tab
     * has the last word, for its phone may be busy by the time it is asked.
     */
    async dialElsewhere(value, origin) {
        if (!this.state.away || !this.canDialForTab(this.state.away)) {
            return false;
        }
        let number = false;
        try {
            number = await this.normalize(value, origin);
        } catch {
            // The callback can still place the call.
        }
        if (!number) {
            return false;
        }
        return this.tabs.ask("dial", {number, origin});
    }

    /** Whether a phone, here or as its tab tells it, is free for that call. */
    canDialForTab({status, busy, practice, callsFromPhone}) {
        return status === "registered" && !busy && !practice && !callsFromPhone;
    }

    /** Another tab's Call button: true once this phone takes the call on. */
    dialForTab({number, origin}) {
        const {status, practice} = this.state;
        const {phoneBusy: busy, callsFromPhone} = this;
        if (
            this.stopped ||
            !this.device ||
            this.idleHandoffTimer ||
            !this.canDialForTab({status, busy, practice, callsFromPhone})
        ) {
            return false;
        }
        this.dial(number, origin || false);
        return true;
    }

    /** A button of the call this tab shows, for the tab whose call it is. */
    sendCommand(name) {
        this.tabs.post({type: "command", name, to: this.tabs.phone});
    }

    remote(ev) {
        this.sendCommand(ev.currentTarget.dataset.command);
    }

    /** The phone moves to this tab, between calls. */
    takeOverPhone() {
        if (
            this.state.away?.busy ||
            this.state.away?.phase ||
            this.state.away?.otherLine ||
            this.state.away?.waiting ||
            this.state.away?.conference ||
            this.state.away?.conferencePending
        ) {
            this.notification.add(_t("Finish the current call before switching."));
            return;
        }
        this.requestHandoff(true);
    }

    // Taking a call over: the call on screen in another tab continues in this one.
    //
    // The SDK's own take-over (a call's connectToken) starts a new call and ends
    // the first, other party included. So Odoo moves the other party, as for a
    // hold on Twilio: into the user's hold queue, and out of it to this tab's
    // browser with a resume ticket. No credential goes from tab to tab.

    /** One connected call and nothing beside it. */
    get canHandOver() {
        return (
            this.canControl &&
            !this.state.otherLine &&
            !this.state.waiting &&
            !this.dialing &&
            !this.state.held &&
            !this.state.practice
        );
    }

    /** Ask the tab with the phone for its call. */
    takeCall() {
        if (this.state.away?.canHandOver) {
            this.requestHandoff(false);
        }
    }

    requestHandoff(idle) {
        if (this.state.taking) {
            return;
        }
        const id = `${Date.now()}-${Math.random()}`;
        this.taking = id;
        this.lateHandoff = null;
        this.state.taking = true;
        // Past this, the tab with the phone leaves its call where it is
        const until = Date.now() + HANDOFF_WAIT;
        this.tabs.post({type: "handoff", id, idle, until});
        clearTimeout(this.handoffTimer);
        this.handoffTimer = setTimeout(() => {
            // A call already on its way to the hold queue may still come
            this.lateHandoff = idle ? null : id;
            this.onHandoffAnswer({type: "handoff-refused", id});
        }, HANDOFF_WAIT);
    }

    /** Confirm an idle takeover in the tab that actually owns the phone. */
    handOverIdle(id) {
        if (this.phoneBusy || this.idleHandoffTimer) {
            this.tabs.post({
                type: "handoff-refused",
                id,
                reason: _t("Finish the current call before switching."),
            });
            return;
        }
        // Stop accepting media before the other tab can steal the lock.
        this.run = (this.run || 0) + 1;
        this.state.status = "loading";
        this.releaseDevice();
        this.idleHandoffTimer = setTimeout(() => {
            this.idleHandoffTimer = null;
            if (this.tabs.leader && !this.stopped) {
                this.start({refresh: true});
            }
        }, HANDOFF_WAIT);
        this.tabs.post({type: "handoff-ready", id, idle: true});
    }

    /** The tab with the phone: the other party goes to the hold queue. */
    async handOver(id, idle = false, until = 0) {
        const refuse = (reason) =>
            this.tabs.post({type: "handoff-refused", id, reason});
        if (until && Date.now() > until) {
            // The asking tab has given up: nothing moves
            refuse();
            return;
        }
        if (idle) {
            return this.handOverIdle(id);
        }
        const call = this.session;
        if (!this.canHandOver) {
            // Also a second tab asking while the first is being served
            refuse();
            return;
        }
        const {muted, onHold} = this.state;
        this.state.pending = true;
        let held = false;
        try {
            held = await this.orm.call("voiceml.call", "action_browser_hold", [
                this.state.callSid,
            ]);
        } catch (error) {
            refuse(error?.data?.message);
            return;
        } finally {
            this.state.pending = false;
        }
        this.state.held = held;
        call.disconnect();
        this.clearCall(call);
        this.forgetFeedback?.();
        this.tabs.post({type: "handoff-ready", id, muted, onHold, held});
    }

    onHandoffAnswer({type, id, reason, held, muted, onHold, idle = false}) {
        if (
            id &&
            id === this.lateHandoff &&
            type === "handoff-ready" &&
            !this.taking &&
            !this.tabs.leader
        ) {
            // Handed over after this tab stopped waiting: the caller is in the
            // hold queue for this tab, which takes the call after all
            this.lateHandoff = null;
            this.handoff = {held, muted, onHold};
            this.takenOver = true;
            this.tabs.takeOver();
            return;
        }
        if (!id || this.taking !== id) {
            return;
        }
        clearTimeout(this.handoffTimer);
        this.taking = null;
        this.state.taking = false;
        if (type === "handoff-refused") {
            this.notification.add(
                reason || _t("The other tab did not hand the call over."),
                {type: "warning"}
            );
            return;
        }
        this.handoff = idle ? null : {held, muted, onHold};
        this.takenOver = true;
        this.tabs.takeOver();
    }

    /** This tab has the phone now: bring the other party back to it. */
    async finishHandoff() {
        const handoff = this.handoff;
        if (!handoff) {
            return;
        }
        this.handoff = null;
        this.state.held = handoff.held;
        this.state.open = true;
        let call = null;
        try {
            call = await this.resume();
        } catch {
            // Resume has refreshed the queue entry after an RPC refusal.
        }
        if (!call) {
            this.notification.add(
                this.state.held
                    ? _t("The call on hold could not be resumed: press Resume.")
                    : _t("The call on hold could not be resumed."),
                {type: "warning"}
            );
            return;
        }
        // As it was in the other tab, before the user is heard
        call.on("accept", () => {
            if (this.session !== call) {
                return;
            }
            if (handoff.muted && !this.state.muted) {
                this.toggleMute();
            }
            if (handoff.onHold && typeof call.hold === "function") {
                this.holdInCall(call);
            }
        });
    }

    get awayLabel() {
        const away = this.state.away;
        return (away && (away.callerName || away.remote)) || "";
    }

    get awayElapsed() {
        const seconds = this.state.away?.elapsed || 0;
        return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    }

    // The mini phone: the call in a corner, or in a window above the others

    /**
     * Shrink the panel to the mini phone. A browser with Document
     * Picture-in-Picture (Chromium) gives it a window of its own, above other
     * windows; elsewhere it stays in a corner of the page.
     */
    async shrinkToMini() {
        if (!this.hasCall || this.state.mini) {
            return;
        }
        const call = this.session;
        const operation = (this.miniOperation = {});
        const current = () =>
            this.miniOperation === operation && !this.stopped && this.session === call;
        const pip = globalThis.documentPictureInPicture;
        let miniWindow = null;
        if (pip?.requestWindow) {
            try {
                // Asked at once, while the click still counts as the user's
                miniWindow = await pip.requestWindow({width: 280, height: 160});
            } catch {
                if (!current()) {
                    return;
                }
                miniWindow = null;
            }
            if (!current()) {
                // The call ended, the phone went away, or a newer request won
                miniWindow?.close();
                return;
            }
        }
        if (!current()) {
            return;
        }
        if (miniWindow) {
            this.pipWindow = miniWindow;
            this.pipWindow.addEventListener("pagehide", () =>
                this.onMiniWindowClosed()
            );
        }
        this.state.miniKeys = false;
        this.state.mini = true;
        this.state.open = false;
    }

    /** The page's styles, and then the mini phone, in its window. */
    floatInWindow(el) {
        const target = this.pipWindow?.document;
        if (!target || el.ownerDocument === target) {
            return;
        }
        for (const sheet of document.styleSheets) {
            try {
                const style = target.createElement("style");
                style.textContent = [...sheet.cssRules]
                    .map((rule) => rule.cssText)
                    .join("\n");
                target.head.append(style);
            } catch {
                if (sheet.href) {
                    const link = target.createElement("link");
                    link.rel = "stylesheet";
                    link.href = sheet.href;
                    target.head.append(link);
                }
            }
        }
        el.classList.add("o_voiceml_mini_window");
        target.body.append(el);
    }

    toggleMiniKeys() {
        this.state.miniKeys = !this.state.miniKeys;
    }

    /** Back to the panel; the call goes on. */
    expandMini() {
        this.closeMiniWindow();
        this.state.mini = false;
        this.state.open = true;
    }

    /** The user closed the mini phone's window: the panel shows the call. */
    onMiniWindowClosed() {
        this.pipWindow = null;
        if (this.state.mini) {
            this.state.mini = false;
            this.state.open = Boolean(this.session);
        }
    }

    closeMiniWindow() {
        this.miniOperation = null;
        const pipWindow = this.pipWindow;
        this.pipWindow = null;
        pipWindow?.close();
    }

    // The number card, and calls from activities

    openCard(number) {
        if (number) {
            this.state.cardNumber = number;
        }
    }

    closeCard() {
        this.state.cardNumber = false;
    }

    cardCaller() {
        this.openCard(this.state.remote);
    }

    cardThread() {
        this.openCard(this.state.thread?.number);
    }

    cardMatch(ev) {
        this.openCard(ev.currentTarget.dataset.number);
    }

    callFromCard(number) {
        this.closeCard();
        return this.dial(number);
    }

    /** Call the number of an activity's record; a lead is the call's record. */
    callActivity(number, model, resId) {
        const origin = ["crm.lead", "res.partner"].includes(model) && resId;
        return this.dial(number, origin ? [model, resId] : false);
    }

    // Inbound queues: waiting callers and agent pickup

    setQueues(queues) {
        this.queueFetchedAt = Date.now();
        this.state.queueElapsed = 0;
        this.state.queues = queues || [];
    }

    async refreshQueues() {
        const request = (this.queueRequest = {});
        try {
            const queues = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_queues",
                []
            );
            if (!this.stopped && this.queueRequest === request) {
                this.setQueues(queues);
                if (this.state.tab === "queues" && !this.state.queues.length) {
                    this.state.tab = "keypad";
                }
            }
        } catch {
            // The next notification, or opening the tab, reads them again.
        }
    }

    async pickUpQueue(ev) {
        const entryId = Number(ev.currentTarget.dataset.entryId);
        const entry = this.state.queues
            .flatMap((queue) => queue.waiting)
            .find((candidate) => candidate.id === entryId);
        if (!entry) {
            return false;
        }
        if (this.state.practice) {
            this.notification.add(_t("Practice: queue calls are real."));
            return false;
        }
        if (!this.canPickUpQueue(entry)) {
            return false;
        }
        const expected = {entryId: entry.id};
        this.queuePickup = expected;
        this.dialing = true;
        try {
            if (entry.state === "waiting" || entry.claim_stale) {
                await this.orm.call("voiceml.call", "action_browser_queue_pick_up", [
                    entryId,
                ]);
            }
            const picked = await this.orm.call(
                "voiceml.call",
                "action_browser_queue_dequeue",
                [entryId]
            );
            await this.refreshQueues();
            return ["ringing", "active"].includes(picked.state);
        } catch (error) {
            await this.refreshQueues();
            throw error;
        } finally {
            if (this.queuePickup === expected) {
                this.queuePickup = null;
            }
            this.dialing = false;
        }
    }

    // Parking: a call put in a company slot, for anyone to pick up

    async refreshParked() {
        if (!this.state.parkSlots) {
            return;
        }
        try {
            const parked = await this.orm.silent.call(
                "res.users",
                "voiceml_phone_parked",
                []
            );
            if (!this.stopped) {
                this.state.parked = parked || [];
            }
        } catch {
            // The next change, or the next page, shows it.
        }
    }

    toggleParking() {
        this.state.parkOpen = !this.state.parkOpen;
        if (this.state.parkOpen) {
            this.refreshParked();
        }
    }

    /** Park the other party of the call on screen; the browser leaves the call. */
    async park(ev) {
        const call = this.session;
        const slot = Number(ev.currentTarget.dataset.slot);
        if (!this.canControl) {
            return;
        }
        this.state.pending = true;
        try {
            await this.orm.call("voiceml.call", "action_browser_park", [
                this.state.callSid,
                slot,
            ]);
            this.state.parkOpen = false;
            this.notification.add(_t("The call is parked in slot %s.", slot));
            this.leave(call);
        } catch (error) {
            this.refreshParked();
            throw error;
        } finally {
            this.state.pending = false;
        }
    }

    async releasePickUp(slot, ticket) {
        try {
            await this.orm.silent.call(
                "voiceml.call",
                "action_browser_pick_up_release",
                [slot, ticket]
            );
        } catch {
            // The ticket runs out by itself
        }
        this.refreshParked();
    }

    /** Take the call parked in a slot, on a new browser call. */
    async pickUp(ev) {
        const slot = Number(ev.currentTarget.dataset.slot);
        const device = this.device;
        if (
            this.session ||
            this.dialing ||
            this.state.pending ||
            this.state.conference ||
            this.state.conferencePending ||
            !device
        ) {
            return;
        }
        this.dialing = true;
        try {
            const {ticket, remote} = await this.orm.call(
                "voiceml.call",
                "action_browser_pick_up",
                [slot]
            );
            if (!(await this.connect(device, ticket, remote))) {
                // Not put through: colleagues may pick the call up at once
                this.releasePickUp(slot, ticket);
            }
        } catch (error) {
            this.refreshParked();
            throw error;
        } finally {
            this.dialing = false;
        }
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
     * earlier version kept under a key for each extension (`legacyKeys`).
     */
    loadFavorites(legacyKeys = []) {
        this.state.favorites = this.readFavorites(this.favoritesKey);
        const keys = legacyKeys.filter((key) => key !== this.favoritesKey);
        const legacy = keys.flatMap((key) => this.readFavorites(key));
        if (legacy.length) {
            // Past the limit, the browser phone's own are the ones kept
            this.state.favorites = [
                ...new Set([...this.state.favorites, ...legacy]),
            ].slice(0, 50);
            this.saveFavorites();
        }
        // Odoo keeps naming the old keys: each of the user's browsers moves its
        // own copies once, and forgets them.
        try {
            for (const key of keys) {
                browser.localStorage.removeItem(key);
            }
        } catch {
            // Moved again next time, which changes nothing.
        }
    }

    toggleFavorite(ev) {
        this.toggleFavoriteNumber(ev.currentTarget.dataset.number);
    }

    toggleFavoriteNumber(number) {
        const favorites = this.state.favorites;
        this.state.favorites = favorites.includes(number)
            ? favorites.filter((favorite) => favorite !== number)
            : [...favorites, number].slice(-50);
        this.saveFavorites();
    }

    toggleFavoriteColleague(ev) {
        this.toggleFavoriteNumber(`user:${ev.currentTarget.dataset.userId}`);
    }

    /** A colleague is kept as the person (user:<id>), not as a number. */
    isFavoriteColleague(id) {
        return this.state.favorites.includes(`user:${id}`);
    }

    /** The favourites as the tab lists them: numbers, and colleagues by name. */
    get favoriteEntries() {
        return this.state.favorites.map((key) => {
            const id = key.startsWith("user:") ? Number(key.slice(5)) : false;
            if (!id) {
                return {key, number: key, label: key};
            }
            const colleague = this.state.favoriteColleagues[id];
            return {
                key,
                colleagueId: id,
                label: colleague?.name || _t("A colleague"),
                colleague,
                // A colleague no longer listed (left the company) cannot be called
                callable: this.canRing(colleague),
            };
        });
    }

    async loadFavoriteColleagues() {
        const ids = this.state.favorites
            .filter((key) => key.startsWith("user:"))
            .map((key) => Number(key.slice(5)))
            .filter(Boolean);
        if (!ids.length) {
            return;
        }
        try {
            const colleagues = await this.orm.call(
                "res.users",
                "voiceml_phone_colleagues",
                ["", ids]
            );
            this.state.favoriteColleagues = Object.fromEntries(
                colleagues.map((colleague) => [colleague.id, colleague])
            );
        } catch {
            // Shown without names until the tab opens again.
        }
    }

    setTab(ev) {
        this.state.tab = ev.currentTarget.dataset.tab;
        if (this.state.tab === "favorites") {
            this.loadFavoriteColleagues();
        } else if (this.state.tab === "queues") {
            this.refreshQueues();
        } else if (this.state.tab === "parked") {
            this.refreshParked();
        } else if (this.state.tab === "messages") {
            this.state.thread = null;
            this.refreshThreads();
        }
    }

    /**
     * Contacts for what the dial field holds: by name once it has letters,
     * by number once it has three digits. Clicking one dials it, or during a
     * call, puts its number in the field for a transfer.
     */
    searchEntry() {
        clearTimeout(this.searchTimer);
        const query = this.state.entry.trim();
        const digits = query.replace(/\D/g, "");
        const byName = /\p{L}/u.test(query);
        const byExtension = !byName && digits.length > 0;
        if (!byName && !byExtension) {
            this.state.colleagueMatches = [];
            this.state.matches = [];
            this.searched = query;
            return;
        }
        this.searchTimer = setTimeout(async () => {
            const domain = byName
                ? [["name", "ilike", query]]
                : [["phone_sanitized", "ilike", digits]];
            try {
                const matches =
                    byName || digits.length >= 3
                        ? await this.orm.searchRead(
                              "res.partner",
                              [["phone_sanitized", "!=", false], ...domain],
                              ["display_name", "phone_sanitized"],
                              {limit: MATCHES, order: "name, id"}
                          )
                        : [];
                const colleagues =
                    byName || byExtension ? await this.findColleagues(query) : [];
                if (!this.stopped && query === this.state.entry.trim()) {
                    this.state.matches = matches;
                    this.state.colleagueMatches = colleagues;
                    this.searched = query;
                }
            } catch {
                this.notification.add(_t("Could not load contacts."), {
                    type: "warning",
                });
            }
        }, SEARCH_DELAY);
    }

    /** Colleagues and unassigned extensions; contacts survive a lookup failure. */
    async findColleagues(query) {
        try {
            const [colleagues, extensions] = await Promise.all([
                this.orm.silent.call("res.users", "voiceml_phone_colleagues", [query]),
                this.state.phase
                    ? Promise.resolve([])
                    : this.orm.silent
                          .call("voiceml.sip.credential", "voiceml_phone_extensions", [
                              query,
                          ])
                          .catch(() => []),
            ]);
            return [...colleagues, ...extensions];
        } catch {
            return [];
        }
    }

    /** A colleague or extension found: call it, or transfer to a colleague. */
    pickColleague(ev) {
        const userId = Number(ev.currentTarget.dataset.userId);
        const extensionId = Number(ev.currentTarget.dataset.extensionId) || false;
        this.state.matches = [];
        this.state.colleagueMatches = [];
        this.state.entry = "";
        if (extensionId) {
            this.callExtension(extensionId);
        } else if (this.state.phase) {
            this.transferTo({userId});
        } else {
            this.callColleague(userId);
        }
    }

    callFavoriteColleague(ev) {
        this.callColleague(Number(ev.currentTarget.dataset.userId));
    }

    /** Whether a call can ring this colleague now: not DND, and reachable. */
    canRing(colleague) {
        return ["available", "busy"].includes(colleague?.status);
    }

    canInviteColleague(colleague) {
        return this.canChangeParticipants && this.canRing(colleague);
    }

    pickMatch(ev) {
        const number = ev.currentTarget.dataset.number;
        this.state.matches = [];
        if (this.state.phase) {
            this.state.entry = number;
        } else {
            this.state.entry = "";
            this.dial(number);
        }
    }

    dialDirectoryNumber(ev) {
        this.dial(ev.currentTarget.dataset.number);
    }

    onEntry(ev) {
        this.state.entry = ev.target.value;
        this.searchEntry();
    }

    /** Enter dials: the first contact found by name, else what was typed. */
    onEntryKeydown(ev) {
        if (ev.key !== "Enter" || this.state.phase) {
            return;
        }
        ev.preventDefault();
        // What is listed may still be for the text as it was: the search of
        // an edited field has not answered yet. That is never dialed.
        const found = this.searched === this.state.entry.trim();
        const colleague =
            found && this.state.colleagueMatches.find((c) => this.canRing(c));
        if (colleague && (colleague.extensionId || /\p{L}/u.test(this.state.entry))) {
            this.state.colleagueMatches = [];
            this.state.matches = [];
            this.state.entry = "";
            if (colleague.extensionId) {
                this.callExtension(colleague.extensionId);
            } else {
                this.callColleague(colleague.id);
            }
            return;
        }
        const [first] = found ? this.state.matches : [];
        if (first && /\p{L}/u.test(this.state.entry)) {
            this.state.matches = [];
            this.state.entry = "";
            this.dial(first.phone_sanitized);
            return;
        }
        this.dialEntry();
    }

    sendTone(digit) {
        this.session.sendDigits(digit);
        this.state.tones = `${this.state.tones}${digit}`.slice(-24);
    }

    press(ev) {
        const digit = ev.currentTarget.dataset.digit;
        if (this.state.phase === "active") {
            this.sendTone(digit);
        } else if (!this.session) {
            this.state.entry += digit;
            this.searchEntry();
        }
    }

    /**
     * During a call, the computer keyboard's digits, * and # send tones, one
     * per key, unless a field or an editor has the focus.
     */
    onKeydown(ev) {
        if (
            this.state.phase !== "active" ||
            !this.session ||
            !KEYS.includes(ev.key) ||
            ev.ctrlKey ||
            ev.metaKey ||
            ev.altKey ||
            ev.repeat
        ) {
            return;
        }
        const target = ev.target;
        if (
            target?.isContentEditable ||
            ["INPUT", "TEXTAREA", "SELECT"].includes(target?.tagName)
        ) {
            return;
        }
        ev.preventDefault();
        this.sendTone(ev.key);
    }

    // The ringer and desktop alerts, remembered per user in this browser

    get preferencesKey() {
        return `voiceml.phone.preferences:${user.userId}`;
    }

    loadPreferences() {
        try {
            const saved = JSON.parse(browser.localStorage.getItem(this.preferencesKey));
            this.state.ringerMuted = Boolean(saved?.ringerMuted);
            this.state.alerts = Boolean(saved?.alerts);
            this.state.callFrom = saved?.callFrom === "phone" ? "phone" : "browser";
        } catch {
            // The defaults: the ringer on, no desktop alerts.
        }
    }

    savePreferences() {
        try {
            browser.localStorage.setItem(
                this.preferencesKey,
                JSON.stringify({
                    ringerMuted: this.state.ringerMuted,
                    alerts: this.state.alerts,
                    callFrom: this.state.callFrom,
                })
            );
        } catch {
            // Kept for this page when storage is disabled.
        }
    }

    /** Calls go from the user's phone only while they still have one. */
    get callsFromPhone() {
        return this.state.ownPhone && this.state.callFrom === "phone";
    }

    /** Practice: the panel's phone is swapped for a simulated one, and back. */
    togglePractice() {
        // Also while a call is being dialed or a queue caller picked up: the
        // provider is about to ring the device this would release
        if (this.phoneBusy || this.queuePickup || this.state.held) {
            this.notification.add(_t("Finish the current call before switching."));
            return;
        }
        this.state.practice = !this.state.practice;
        this.releaseDevice();
        this.start({refresh: !this.state.practice});
    }

    simulateIncoming() {
        if (this.state.practice && this.device?.simulateIncoming) {
            this.device.simulateIncoming();
        }
    }

    toggleCallFrom() {
        this.state.callFrom = this.callsFromPhone ? "browser" : "phone";
        this.savePreferences();
    }

    /** The user's phone rings first, then the number: Odoo's callback. */
    async callBack(number, origin = false) {
        if (this.dialing) {
            return;
        }
        this.dialing = true;
        try {
            const action = await this.orm.call("voiceml.call", "action_click_to_call", [
                String(number).trim(),
                origin || false,
            ]);
            this.state.entry = "";
            await this.action.doAction(action);
        } finally {
            this.dialing = false;
        }
    }

    applyRinger() {
        // Both SDKs play their ringtone through device.audio.
        this.device?.audio?.incoming?.(!this.state.ringerMuted);
    }

    toggleRinger() {
        this.state.ringerMuted = !this.state.ringerMuted;
        this.savePreferences();
        this.applyRinger();
    }

    async toggleAlerts() {
        const Notification = browser.Notification;
        if (this.state.alerts) {
            this.state.alerts = false;
            this.savePreferences();
            return;
        }
        if (!Notification) {
            this.notification.add(_t("This browser cannot show desktop alerts."), {
                type: "warning",
            });
            return;
        }
        const permission =
            Notification.permission === "granted"
                ? "granted"
                : await Notification.requestPermission();
        if (permission !== "granted") {
            this.notification.add(
                _t(
                    "The browser does not allow desktop alerts for this site. Allow them in the site settings."
                ),
                {type: "warning"}
            );
            return;
        }
        this.state.alerts = true;
        this.savePreferences();
    }

    /**
     * A desktop alert for a call that rings while the page is hidden. It
     * names nobody: whoever sees the screen does not learn who calls.
     */
    alertIncoming(call) {
        const Notification = browser.Notification;
        if (
            !this.state.alerts ||
            !Notification ||
            Notification.permission !== "granted" ||
            !this.pageHidden()
        ) {
            return;
        }
        try {
            const alert = new Notification(_t("Incoming call"), {
                body: _t("Open Odoo to answer."),
                tag: "voiceml-incoming",
                requireInteraction: true,
            });
            alert.onclick = () => {
                window.focus();
                if (this.session === call || this.waiting === call) {
                    this.state.open = true;
                }
                if (this.alert === alert) {
                    this.closeAlert();
                } else {
                    alert.close();
                }
            };
            this.alert = alert;
        } catch {
            // The panel still opens in the page.
        }
    }

    pageHidden() {
        return document.visibilityState === "hidden";
    }

    closeAlert() {
        this.alert?.close();
        this.alert = null;
    }

    backspace() {
        this.state.entry = this.state.entry.slice(0, -1);
        this.searchEntry();
    }

    /**
     * Ask the server for the number to dial, in E.164 form, or false.
     *
     * @param {String} value
     * @returns {Promise<String|Boolean>}
     */
    async normalize(value, origin = false) {
        if (!String(value || "").trim()) {
            return false;
        }
        // A record's number is read in the record's country
        const dialable = await this.orm.silent.call(
            "res.users",
            "voiceml_dial_number",
            origin ? [String(value), origin] : [String(value)]
        );
        return typeof dialable === "string" && dialable ? dialable : false;
    }

    async dialFromField(value, origin = false) {
        if (this.state.conference || this.state.conferencePending) {
            return false;
        }
        let number = false;
        try {
            number = await this.normalize(value, origin);
        } catch {
            // The callback can still place the call.
        }
        if (number === false || this.stopped) {
            return false;
        }
        if (this.state.status !== "registered" && !this.session) {
            return false;
        }
        this.dial(number, origin);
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

    /** Call a colleague, who is rung like any call to them. */
    callColleague(userId) {
        return this.dial(false, false, userId);
    }

    /** Call an extension without putting its SIP address in the browser. */
    callExtension(extensionId) {
        return this.dial(false, false, false, false, extensionId);
    }

    async dial(
        value,
        origin = false,
        userId = false,
        video = false,
        extensionId = false
    ) {
        if (this.session || this.dialing) {
            this.notification.add(_t("Finish the current call before dialing again."));
            return;
        }
        if (this.state.conference || this.state.conferencePending) {
            this.notification.add(
                _t("Leave the conference before dialing another call.")
            );
            return;
        }
        const device = this.device;
        if (this.state.status !== "registered" || !device) {
            return;
        }
        if (!value && !userId && !extensionId) {
            this.notification.add(_t("Enter a phone number."));
            return;
        }
        if (this.state.practice) {
            // Nothing is asked of Odoo: the practice call rings nobody
            const remote = extensionId
                ? _t("An extension")
                : userId
                  ? _t("A colleague")
                  : String(value).trim();
            await this.connect(device, PRACTICE_TICKET, remote, {
                colleagueId: userId || false,
                extensionId: extensionId || false,
            });
            this.state.entry = "";
            return;
        }
        // A colleague is called from the browser, for the callback dials
        // numbers; so is a second line, consulted or dialed beside a held call
        if (
            this.callsFromPhone &&
            !userId &&
            !extensionId &&
            !this.other &&
            !this.state.held
        ) {
            await this.callBack(value, origin);
            return;
        }
        this.dialing = true;
        try {
            // Odoo checks the number, the record and the caller ID, and answers
            // with a ticket; a refusal shows its own message.
            const authorized = await this.orm.call(
                "voiceml.call",
                "action_browser_call",
                extensionId
                    ? [false, false, false, false, extensionId]
                    : userId
                      ? [false, false, userId, ...(video ? [true] : [])]
                      : [String(value).trim(), origin || false]
            );
            if (!authorized) {
                this.notification.add(_t("The browser phone is not set up."), {
                    type: "warning",
                });
                return;
            }
            await this.connect(device, authorized.ticket, authorized.to, {
                colleagueId: authorized.colleague_id,
                extensionId: authorized.extension_id,
                video: Boolean(authorized.video),
            });
            this.state.entry = "";
        } finally {
            this.dialing = false;
        }
    }

    /**
     * Place the call a ticket authorizes. The platform routes it by the
     * token's application, which reads the ticket: `To` only names it, so an
     * internal call sends "colleague" or "extension".
     */
    async connect(
        device,
        ticket,
        remote,
        {colleagueId = false, extensionId = false, video = false} = {}
    ) {
        if (this.stopped || this.device !== device) {
            return null;
        }
        const options = {
            params: {
                To: extensionId ? "extension" : colleagueId ? "colleague" : remote,
                Ticket: ticket,
            },
        };
        let call = null;
        try {
            if (this.other && this.canCarry("multiCall")) {
                const {status, value} = await device.connectAdditional(options);
                if (status !== "ok") {
                    throw new Error(status);
                }
                call = value;
            } else {
                call = await device.connect(options);
            }
        } catch {
            if (!this.stopped) {
                this.notification.add(_t("The phone could not complete the call."), {
                    type: "warning",
                });
            }
            return null;
        }
        if (this.stopped || this.device !== device || this.session) {
            call.disconnect();
            return null;
        }
        this.track(call, "outgoing", remote);
        this.state.video = video;
        if (colleagueId) {
            this.state.callerColleague = {id: colleagueId, name: remote};
            this.state.callerName = remote;
        } else {
            this.identifyCaller(call);
        }
        return call;
    }

    async answer() {
        if (this.state.phase !== "incoming") {
            return;
        }
        const call = this.session;
        this.state.phase = "answering";
        if (!this.other || !this.canCarry("callWaiting")) {
            call.accept();
            return;
        }
        try {
            const {status} = await this.device.answerWaiting(call);
            if (status !== "ok") {
                throw new Error(status);
            }
        } catch {
            // Its caller gave up meanwhile, or the SDK could not take it: the
            // call on hold is untouched.
            if (this.session === call) {
                this.notification.add(_t("The phone could not complete the call."), {
                    type: "warning",
                });
                if (this.state.phase === "answering") {
                    this.state.phase = "incoming";
                }
            }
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
        const operation = this.conferenceOperation;
        if (operation?.kind === "start") {
            // Only this explicit user action cancels a start. The old leg's
            // redirect disconnect goes through clearCall and leaves it false.
            operation.cancelled = true;
        }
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

    // Hardware keys: the browser's Media Session, through the SDK

    /** Whether a connected call has its audio in this tab. */
    get hardwareCall() {
        return (
            this.state.phase === "active" &&
            !this.state.elsewhere &&
            !this.state.practice
        );
    }

    /**
     * The SDK hands over the keys the browser offers, and none where it offers
     * none: the panel's buttons are always there. A key pressed as the call
     * ends finds no active call, and does nothing.
     */
    useHardwareKeys() {
        const controls = this.device?.audio?.hardwareControls;
        if (typeof controls?.setHandlers !== "function") {
            return;
        }
        this.hardware = controls;
        controls.setHandlers({
            onToggleMute: (muted) => {
                if (this.hardwareCall && muted !== this.state.muted) {
                    this.toggleMute();
                }
            },
            onHangUp: () => this.hardwareCall && this.hangup(),
        });
        return () => {
            controls.clear();
            this.hardware = null;
        };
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
            if (hold) {
                // Nobody on hold sees the user
                await this.closeCamera(call);
            }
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
        if (
            !held ||
            this.session ||
            this.dialing ||
            this.state.conference ||
            this.state.conferencePending ||
            !device
        ) {
            return;
        }
        this.dialing = true;
        try {
            const {ticket} = await this.orm.call(
                "voiceml.call",
                "action_browser_resume",
                [held.id]
            );
            const call = await this.connect(device, ticket, held.remote);
            if (!call || this.session !== call) {
                await this.refreshHeld();
                return null;
            }
            if (this.state.held?.id === held.id) {
                this.state.held = false;
            }
            return call;
        } catch (error) {
            await this.refreshHeld();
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
        if (this.state.practice) {
            this.notification.add(_t("Practice: the call would be transferred now."));
            this.state.colleaguesOpen = false;
            call?.disconnect();
            return;
        }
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
        let generation = 0;

        function load() {
            const current = ++generation;
            let delay = RETRY_MIN;
            return new Promise((resolve) => {
                const attempt = async () => {
                    if (current !== generation) {
                        // A newer request owns the registration.
                        resolve(pending);
                        return;
                    }
                    try {
                        const registration = await orm.silent.call(
                            "res.users",
                            "voiceml_phone_registration",
                            []
                        );
                        resolve(current === generation ? registration : pending);
                    } catch {
                        if (current !== generation) {
                            resolve(pending);
                            return;
                        }
                        setTimeout(attempt, delay);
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
            // A company without a browser phone still offers practice
            if (registration?.token || registration?.practice) {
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
