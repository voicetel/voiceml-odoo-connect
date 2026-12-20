import {Component, onWillStart, onWillUnmount, useState} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {browser} from "@web/core/browser/browser";
import {useService} from "@web/core/utils/hooks";
import {user} from "@web/core/user";

// How long the microphone test listens, in milliseconds.
const MIC_TEST = 3000;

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
 */
export class AudioSettings extends Component {
    static template = "voiceml_connector.AudioSettings";
    static props = {
        device: {optional: true},
        status: String,
        inCall: Boolean,
        onReconnect: Function,
    };

    setup() {
        this.notification = useService("notification");
        this.state = useState({
            inputs: [],
            outputs: [],
            named: true,
            choices: readAudioChoices(),
            testing: false,
            level: 0,
        });
        onWillStart(() => this.list());
        onWillUnmount(() => this.stopTest());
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

    /** Asks for the microphone once, so that the browser names the devices. */
    async allow() {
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
        try {
            if (this.canChooseOutput) {
                await this.audio.speakerDevices.test();
                return;
            }
            await this.beep();
        } catch {
            this.notification.add(_t("The test sound could not be played."), {
                type: "warning",
            });
        }
    }

    /** A short tone on the default speaker, where speakers cannot be chosen. */
    async beep() {
        const context = audioContext();
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        gain.gain.value = 0.1;
        oscillator.connect(gain).connect(context.destination);
        oscillator.start();
        await new Promise((resolve) => setTimeout(resolve, 400));
        oscillator.stop();
        await context.close();
    }

    /** Three seconds of the microphone's level, measured in this browser. */
    async testMicrophone() {
        if (this.state.testing) {
            return;
        }
        const input = this.state.choices.input;
        let stream = null;
        try {
            stream = await browser.navigator.mediaDevices.getUserMedia({
                audio: input ? {deviceId: {exact: input}} : true,
            });
        } catch {
            this.notification.add(
                _t(
                    "No microphone could be used. Check that one is connected and not used by another application."
                ),
                {type: "warning"}
            );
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
