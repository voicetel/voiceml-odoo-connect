import {
    Component,
    onMounted,
    onWillStart,
    onWillUnmount,
    proxy,
    t,
    useProps,
} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {useService} from "@web/core/utils/hooks";
import {user} from "@web/core/user";

// How long the microphone test listens, in milliseconds.
const MIC_TEST = 3000;
const DENIED = _t(
    "The browser blocks the microphone for this site. Allow it in the browser's site settings, then try again."
);
const NO_MICROPHONE = _t(
    "No microphone could be used. Check that one is connected and not used by another application."
);
const UNSUPPORTED = _t("This browser cannot test a microphone.");

function audioContext() {
    const AudioContext = browser.AudioContext || window.AudioContext;
    return new AudioContext();
}

function storageKey() {
    return `voiceml.phone.audio:${user.userId}`;
}

/** The devices chosen in this browser: microphone, speaker, ringtone. */
export function readAudioChoices() {
    try {
        const saved = JSON.parse(browser.localStorage.getItem(storageKey()));
        return saved && typeof saved === "object" ? saved : {};
    } catch {
        return {};
    }
}

function saveAudioChoices(choices) {
    try {
        browser.localStorage.setItem(storageKey(), JSON.stringify(choices));
    } catch {
        // Kept for this page when storage is disabled.
    }
}

/**
 * Applies the devices chosen in this browser to an SDK device. The
 * microphone is a preferred capture constraint, so it opens only for calls
 * and gives way to the default when it is gone; a speaker or ringtone device
 * the browser no longer has is left at the default.
 */
export async function applyAudioChoices(device) {
    const audio = device?.audio;
    if (!audio) {
        return;
    }
    const {input, speaker, ringtone} = readAudioChoices();
    try {
        if (input) {
            // Preferred, not required: a microphone that is gone gives way to
            // the default instead of failing every call
            await audio.setAudioConstraints?.({deviceId: {ideal: input}});
        }
        if (!audio.isOutputSelectionSupported) {
            return;
        }
        await audio.refresh?.();
        const outputs = audio.availableOutputDevices;
        if (speaker && outputs?.has(speaker)) {
            await audio.speakerDevices.set(speaker);
        }
        if (ringtone && outputs?.has(ringtone)) {
            await audio.ringtoneDevices.set(ringtone);
        }
    } catch {
        // The browser's defaults stay.
    }
}

/**
 * The phone's audio: the state of the connection with a reconnect button,
 * the microphone, speaker and ringtone devices, a microphone level test
 * measured here (nothing is recorded or sent) and a speaker test tone.
 *
 * An SDK with its own checks (the VoiceML RTC SDK, from 0.5.0) runs them: it
 * tests the microphone and the speaker its calls would use. Otherwise the
 * browser's own API does. Nothing is captured unless the user asks for it.
 */
export class AudioSettings extends Component {
    static template = "voiceml_connector.AudioSettings";
    props = useProps({
        device: t.any().optional(),
        status: t.string(),
        inCall: t.boolean(),
        onReconnect: t.function(),
        // A sound the device's SDK plays on its speakers as their test
        testSound: t.string().optional(),
    });

    setup() {
        this.notification = useService("notification");
        this.state = proxy({
            inputs: [],
            outputs: [],
            named: true,
            choices: readAudioChoices(),
            testing: false,
            level: 0,
            // What the last test found: {ok, text}
            result: false,
            // Microphone access is blocked for this site
            denied: false,
            checks: false,
        });
        const onDeviceChange = () => this.list();
        const {mediaDevices} = browser.navigator;
        onWillStart(() => this.list());
        onMounted(() =>
            mediaDevices?.addEventListener?.("devicechange", onDeviceChange)
        );
        onWillUnmount(() => {
            this.gone = true;
            mediaDevices?.removeEventListener?.("devicechange", onDeviceChange);
            this.stopTest();
        });
    }

    /** Whether the SDK has audio checks of its own. */
    get sdkChecks() {
        return typeof this.audio?.testMicrophone === "function";
    }

    /** Plugged-in devices only: a choice whose device is gone is not in use. */
    isMissing(kind) {
        const id = this.state.choices[kind];
        const devices = kind === "input" ? this.state.inputs : this.state.outputs;
        // Without names the browser hides the identifiers too: nothing is known
        return Boolean(
            id && this.state.named && !devices.some((device) => device.id === id)
        );
    }
    get inputMissing() {
        return this.isMissing("input");
    }
    get speakerMissing() {
        return this.isMissing("speaker");
    }
    get ringtoneMissing() {
        return this.isMissing("ringtone");
    }

    report(ok, text) {
        if (!this.gone) {
            this.state.result = {ok, text: String(text)};
        }
    }

    /** Why the microphone could not be opened, and what to do about it. */
    reportMicrophone(status, error) {
        const denied =
            status === "denied" ||
            error?.code === 31401 ||
            ["NotAllowedError", "SecurityError"].includes(error?.name);
        this.state.denied = denied;
        this.report(
            false,
            denied ? DENIED : status === "unsupported" ? UNSUPPORTED : NO_MICROPHONE
        );
    }

    get audio() {
        return this.props.device?.audio || null;
    }

    get canChooseOutput() {
        return Boolean(this.audio?.isOutputSelectionSupported);
    }

    get levelPercent() {
        return Math.round(Math.min(1, this.state.level) * 100);
    }

    async list() {
        let devices = [];
        try {
            devices = await browser.navigator.mediaDevices.enumerateDevices();
        } catch {
            // No devices to list: the defaults are used.
        }
        if (this.gone) {
            return;
        }
        this.readPermission();
        const label = (device, index, fallback) =>
            device.label || `${fallback} ${index + 1}`;
        const inputs = devices.filter((device) => device.kind === "audioinput");
        const outputs = devices.filter((device) => device.kind === "audiooutput");
        // A browser names its devices only once the page may use the microphone
        this.state.named = devices.some((device) => device.label);
        this.state.inputs = inputs.map((device, index) => ({
            id: device.deviceId,
            label: label(device, index, _t("Microphone")),
        }));
        this.state.outputs = outputs.map((device, index) => ({
            id: device.deviceId,
            label: label(device, index, _t("Speaker")),
        }));
    }

    /** Whether access is blocked, where the browser says so without asking. */
    async readPermission() {
        const report = await this.audio?.checkMicrophonePermission?.();
        if (report && !this.gone) {
            this.state.denied = report.state === "denied";
        }
    }

    /** Asks for the microphone once, so that the browser names the devices. */
    async allow() {
        if (typeof this.audio?.requestMicrophonePermission === "function") {
            const {status, error} = await this.audio.requestMicrophonePermission();
            if (status === "granted") {
                this.state.denied = false;
                this.state.result = false;
                await this.audio.refresh?.();
            } else {
                this.reportMicrophone(status, error);
            }
            await this.list();
            return;
        }
        try {
            const stream = await browser.navigator.mediaDevices.getUserMedia({
                audio: true,
            });
            stream.getTracks().forEach((track) => track.stop());
            await this.audio?.refresh?.();
        } catch {
            this.notification.add(
                _t(
                    "The browser refused the microphone. Allow it for this site, then try again."
                ),
                {type: "warning"}
            );
        }
        await this.list();
    }

    async choose(ev) {
        const kind = ev.currentTarget.dataset.kind;
        const id = ev.currentTarget.value;
        const audio = this.audio;
        try {
            if (kind === "input") {
                if (id) {
                    await audio?.setAudioConstraints?.({deviceId: {ideal: id}});
                } else {
                    await audio?.unsetAudioConstraints?.();
                }
            } else if (audio && this.canChooseOutput) {
                const collection =
                    kind === "speaker" ? audio.speakerDevices : audio.ringtoneDevices;
                await collection.set(id || "default");
            }
        } catch {
            this.notification.add(_t("This device could not be used."), {
                type: "warning",
            });
            return;
        }
        this.state.choices = {...this.state.choices, [kind]: id || undefined};
        saveAudioChoices(this.state.choices);
    }

    async testSpeaker() {
        this.state.result = false;
        if (typeof this.audio?.testOutput === "function") {
            const {status, device} = await this.audio.testOutput();
            if (status === "completed") {
                this.report(
                    true,
                    device === "selected"
                        ? _t("The test sound was played on the chosen speaker.")
                        : _t("The test sound was played on the default speaker.")
                );
            } else {
                this.report(
                    false,
                    status === "unsupported"
                        ? _t("This browser cannot play a sound on that speaker.")
                        : _t("The test sound could not be played.")
                );
            }
            return;
        }
        try {
            if (this.canChooseOutput && this.props.testSound) {
                await this.audio.speakerDevices.test(this.props.testSound);
                return;
            }
            const speaker = this.canChooseOutput && !this.speakerMissing;
            await this.beep(speaker ? this.state.choices.speaker : "");
        } catch {
            this.notification.add(_t("The test sound could not be played."), {
                type: "warning",
            });
        }
    }

    /**
     * A short tone made in the browser, on the chosen speaker when one is
     * given: the test for an SDK that has neither a speaker test nor a sound
     * of its own. It needs no sound file, so no other module.
     */
    async beep(speaker) {
        const context = audioContext();
        try {
            const oscillator = context.createOscillator();
            const gain = context.createGain();
            gain.gain.value = 0.1;
            oscillator.connect(gain);
            if (speaker) {
                // Web Audio plays on the default speaker: an element is routed
                const routed = context.createMediaStreamDestination();
                gain.connect(routed);
                const player = new Audio();
                player.srcObject = routed.stream;
                await player.setSinkId(speaker);
                await player.play();
            } else {
                gain.connect(context.destination);
            }
            oscillator.start();
            await new Promise((resolve) => setTimeout(resolve, 400));
            oscillator.stop();
        } finally {
            await context.close();
        }
    }

    /** Three seconds of the microphone's level, measured in this browser. */
    async testMicrophone() {
        if (this.state.testing) {
            return;
        }
        this.state.result = false;
        const input = this.inputMissing ? false : this.state.choices.input;
        if (this.sdkChecks) {
            await this.testWithSDK(input);
            return;
        }
        let stream = null;
        try {
            stream = await browser.navigator.mediaDevices.getUserMedia({
                audio: input ? {deviceId: {exact: input}} : true,
            });
        } catch (error) {
            this.reportMicrophone("failed", error);
            return;
        }
        if (this.gone) {
            stream.getTracks().forEach((track) => track.stop());
            return;
        }
        this.state.testing = true;
        this.stream = stream;
        const context = (this.context = audioContext());
        const analyser = context.createAnalyser();
        analyser.fftSize = 512;
        context.createMediaStreamSource(stream).connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        this.meter = setInterval(() => {
            analyser.getByteTimeDomainData(samples);
            let peak = 0;
            for (const sample of samples) {
                peak = Math.max(peak, Math.abs(sample - 128) / 128);
            }
            this.state.level = peak;
        }, 100);
        this.testTimer = setTimeout(() => this.stopTest(), MIC_TEST);
        await this.list();
    }

    /** The SDK measures the microphone calls would use, and closes it again. */
    async testWithSDK(input) {
        this.state.testing = true;
        try {
            const {status, detected, error} = await this.audio.testMicrophone({
                durationMs: MIC_TEST,
                ...(input ? {deviceId: input} : {}),
            });
            if (status !== "completed") {
                this.reportMicrophone(status, error);
            } else if (detected) {
                this.report(true, _t("The microphone works: it heard a sound."));
            } else {
                this.report(
                    false,
                    _t(
                        "The microphone is open but heard nothing. Speak during the test, and check that it is not muted or turned down."
                    )
                );
            }
        } catch {
            this.report(false, NO_MICROPHONE);
        } finally {
            this.state.testing = false;
        }
        await this.list();
    }

    get canCheck() {
        return typeof this.audio?.runDiagnostics === "function";
    }

    /** What the browser lets the phone do. No sound is captured or played. */
    async toggleChecks() {
        if (this.state.checks) {
            this.state.checks = false;
            return;
        }
        const report = await this.audio.runDiagnostics();
        if (this.gone) {
            return;
        }
        const {capabilities, permission, devices} = report;
        const can = (name) => capabilities[name] === "supported";
        const access = {
            granted: _t("Allowed"),
            denied: _t("Blocked"),
            prompt: _t("The browser will ask"),
        };
        const yes = (value) => (value ? _t("Yes") : _t("No"));
        this.state.checks = [
            {
                name: _t("Microphone access"),
                value: access[permission.state] || _t("Not reported by this browser"),
                ok: permission.state !== "denied",
            },
            {
                name: _t("Microphones found"),
                value: String(devices.microphones.length),
                ok: devices.microphones.length > 0,
            },
            {
                name: _t("Speakers found"),
                value: can("outputSelection")
                    ? String(devices.speakers.length)
                    : _t("Not reported by this browser"),
                ok: true,
            },
            {
                name: _t("A speaker can be chosen"),
                value: yes(can("outputSelection")),
                ok: true,
            },
            {
                name: _t("Mute and hang-up keys can be used"),
                value: yes(can("mediaSession")),
                ok: true,
            },
        ];
    }

    stopTest() {
        clearInterval(this.meter);
        clearTimeout(this.testTimer);
        this.stream?.getTracks().forEach((track) => track.stop());
        this.stream = null;
        this.context?.close().catch(() => {
            // Already closed.
        });
        this.context = null;
        this.state.testing = false;
        this.state.level = 0;
    }
}
