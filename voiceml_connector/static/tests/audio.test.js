import {MENU, mountPanel, until} from "./rtc_panel.esm";
import {contains, patchWithCleanup} from "@web/../tests/web_test_helpers";
import {describe, expect, mockPermission, test, waitFor} from "@odoo/hoot";
import {AudioSettings} from "@voiceml_connector/webphone/audio.esm";
import {browser} from "@web/core/browser/browser";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";
import {user} from "@web/core/user";

// Audio Settings on the real SDK's audio helper. The browser's devices are a
// stand-in, for a test machine has none.
describe.current.tags("desktop");
defineMailModels();

const AUDIO = `${MENU} .o_voiceml_audio`;
const RESULT = `${AUDIO} .o_voiceml_audio_result`;
const button = (title) => `${AUDIO} button[title='${title}']`;
const MIC = {kind: "audioinput", deviceId: "mic-secret-1", label: "Desk mic"};
const SPEAKER = {kind: "audiooutput", deviceId: "spk-secret-1", label: "Headset"};

class Devices extends EventTarget {
    constructor(list) {
        super();
        this.list = list;
        this.asked = 0;
        this.stopped = 0;
    }
    async enumerateDevices() {
        return this.list.map((device) => ({groupId: "group-secret", ...device}));
    }
    async getUserMedia() {
        this.asked++;
        if (this.refusal) {
            throw new DOMException("refused", this.refusal);
        }
        const track = {kind: "audio", stop: () => this.stopped++};
        return {getTracks: () => [track], getAudioTracks: () => [track]};
    }
    plug(list) {
        this.list = list;
        this.dispatchEvent(new Event("devicechange"));
    }
}

/** The browser's Web Audio and audio elements, which play nothing here. */
function mockTone() {
    const tone = {contexts: 0, closed: 0, sinks: [], played: 0};
    class Context {
        constructor() {
            tone.contexts++;
            this.destination = {name: "default speaker"};
        }
        createOscillator() {
            return {
                connect: (node) => node,
                start: () => (tone.started = true),
                stop: () => (tone.stopped = true),
            };
        }
        createGain() {
            return {gain: {}, connect: (node) => (tone.output = node)};
        }
        createMediaStreamDestination() {
            return {name: "element", stream: new MediaStream()};
        }
        async close() {
            tone.closed++;
        }
    }
    patchWithCleanup(browser, {AudioContext: Context});
    patchWithCleanup(HTMLMediaElement.prototype, {
        async setSinkId(id) {
            tone.sinks.push(id);
        },
        async play() {
            tone.played++;
        },
    });
    return tone;
}

async function openAudio(list = [MIC, SPEAKER]) {
    const devices = new Devices(list);
    patchWithCleanup(browser.navigator, {mediaDevices: devices});
    mockPermission("microphone", "prompt");
    const panel = await mountPanel();
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await waitFor(AUDIO);
    return {...panel, devices, audio: panel.phone.device.audio};
}

test("opening the settings captures nothing and shows no identifier", async () => {
    const {devices} = await openAudio();
    await waitFor(`${AUDIO} option:contains(Desk mic)`);
    await contains(button("What this browser lets the phone do")).click();
    await waitFor(`${AUDIO} .o_voiceml_checks li:contains(Microphones found)`);
    expect(devices.asked).toBe(0);
    const checks = document.querySelector(`${AUDIO} .o_voiceml_checks`);
    expect(checks.innerHTML).not.toMatch(/secret/);
});

test("a microphone the browser refuses is named as such, with what to do", async () => {
    const {devices} = await openAudio();
    devices.refusal = "NotAllowedError";
    await contains(button("Test the microphone")).click();
    await waitFor(`${RESULT}:contains(blocks the microphone)`);
    expect(RESULT).toHaveClass("text-danger");
    expect(button("Test the microphone")).toBeEnabled();
});

test("the SDK's microphone test: heard, not heard, none, unsupported", async () => {
    const {audio} = await openAudio();
    const asked = [];
    let answer = {status: "completed", detected: true};
    patchWithCleanup(audio, {
        testMicrophone: async (options) => {
            asked.push(options);
            return answer;
        },
    });
    const run = async (next, text) => {
        answer = next;
        await contains(button("Test the microphone")).click();
        await waitFor(`${RESULT}:contains(${text})`);
    };
    await run({status: "completed", detected: true}, "it heard a sound");
    expect(RESULT).toHaveClass("text-success");
    await run({status: "completed", detected: false}, "heard nothing");
    await run({status: "failed", error: {code: 31402}}, "No microphone could be used");
    await run({status: "unsupported"}, "cannot test a microphone");
    expect(asked[0]).toEqual({durationMs: 3000});
    // The chosen microphone is the one tested
    await contains(`${AUDIO} #o_voiceml_input`).select(MIC.deviceId);
    await run({status: "completed", detected: true}, "it heard a sound");
    expect(asked.at(-1)).toEqual({durationMs: 3000, deviceId: MIC.deviceId});
});

test("the speaker test says where the sound was played, or that it was not", async () => {
    const {audio} = await openAudio();
    let answer = null;
    patchWithCleanup(audio, {testOutput: async () => answer});
    for (const [next, text] of [
        [{status: "completed", device: "selected"}, "on the chosen speaker"],
        [{status: "completed", device: "default"}, "on the default speaker"],
        [{status: "unsupported", device: "selected"}, "cannot play a sound"],
        [{status: "failed", device: "default"}, "could not be played"],
    ]) {
        answer = next;
        await contains(button("Play a test sound")).click();
        await waitFor(`${RESULT}:contains(${text})`);
    }
});

test("a speaker test without SDK testOutput plays a tone on the chosen speaker", async () => {
    browser.localStorage.setItem(
        `voiceml.phone.audio:${user.userId}`,
        JSON.stringify({speaker: SPEAKER.deviceId})
    );
    const {audio, notices} = await openAudio();
    const tone = mockTone();
    const files = [];
    patchWithCleanup(audio, {
        testOutput: undefined,
        isOutputSelectionSupported: true,
    });
    patchWithCleanup(audio.speakerDevices, {
        test: async (soundUrl) => files.push(soundUrl),
    });
    await contains(button("Play a test sound")).click();
    await until(() => tone.closed === 1);
    // No sound file is asked for: the connector has none, and needs none
    expect(files).toEqual([]);
    expect(tone.output.name).toBe("element");
    expect(tone.sinks).toEqual([SPEAKER.deviceId]);
    expect(tone.played).toBe(1);
    expect(tone.started && tone.stopped).toBe(true);
    expect(notices).toEqual([]);
});

test("the tone is played on the default speaker when none is chosen", async () => {
    const {audio, notices} = await openAudio();
    const tone = mockTone();
    patchWithCleanup(audio, {
        testOutput: undefined,
        isOutputSelectionSupported: true,
    });
    await contains(button("Play a test sound")).click();
    await until(() => tone.closed === 1);
    expect(tone.output.name).toBe("default speaker");
    expect(tone.sinks).toEqual([]);
    expect(tone.played).toBe(0);
    expect(tone.started && tone.stopped).toBe(true);
    expect(notices).toEqual([]);
});

test("a speaker the browser cannot play on is reported, and nothing is left open", async () => {
    browser.localStorage.setItem(
        `voiceml.phone.audio:${user.userId}`,
        JSON.stringify({speaker: SPEAKER.deviceId})
    );
    const {audio} = await openAudio();
    const tone = mockTone();
    patchWithCleanup(audio, {
        testOutput: undefined,
        isOutputSelectionSupported: true,
    });
    patchWithCleanup(HTMLMediaElement.prototype, {
        async setSinkId() {
            throw new DOMException("gone", "NotFoundError");
        },
    });
    await contains(button("Play a test sound")).click();
    await waitFor(".o_notification:contains(The test sound could not be played.)");
    expect(tone.closed).toBe(1);
    expect(tone.started).toBe(undefined);
});

test("a device with a test sound of its own plays it on its speakers", async () => {
    const played = [];
    const tone = mockTone();
    const device = {
        audio: {
            isOutputSelectionSupported: true,
            speakerDevices: {test: async (soundUrl) => played.push(soundUrl)},
        },
    };
    const sound = "/voiceml_twilio_phone/static/lib/twilio-voice/sounds/outgoing.mp3";
    await mountWithCleanup(AudioSettings, {
        props: {
            device,
            status: "registered",
            inCall: false,
            onReconnect() {
                // Not used here.
            },
            testSound: sound,
        },
    });
    await contains(".o_voiceml_audio button[title='Play a test sound']").click();
    await until(() => played.length === 1);
    expect(played).toEqual([sound]);
    expect(tone.contexts).toBe(0);
});

test("a chosen device that is unplugged says so, and is back when plugged in", async () => {
    browser.localStorage.setItem(
        `voiceml.phone.audio:${user.userId}`,
        JSON.stringify({input: MIC.deviceId})
    );
    const {devices, audio} = await openAudio();
    const missing = `${AUDIO} .o_voiceml_input_missing`;
    await waitFor(`${AUDIO} option:contains(Desk mic)`);
    expect(missing).toHaveCount(0);
    devices.plug([{...MIC, deviceId: "mic-2", label: "Webcam"}, SPEAKER]);
    await waitFor(missing);
    // The test uses what a call would: the browser's default
    const asked = [];
    patchWithCleanup(audio, {
        testMicrophone: async (options) => {
            asked.push(options);
            return {status: "completed", detected: true};
        },
    });
    await contains(button("Test the microphone")).click();
    await waitFor(RESULT);
    expect(asked).toEqual([{durationMs: 3000}]);
    devices.plug([MIC, SPEAKER]);
    await until(() => !document.querySelector(missing));
});

test("allowing the microphone asks once, and lets it go", async () => {
    const {devices} = await openAudio([{...MIC, label: ""}]);
    await contains(`${AUDIO} button:contains(Allow the microphone)`).click();
    await until(() => devices.asked === 1 && devices.stopped === 1);
    devices.refusal = "NotFoundError";
    await contains(`${AUDIO} button:contains(Allow the microphone)`).click();
    await waitFor(`${RESULT}:contains(No microphone could be used)`);
});

test("access blocked earlier shows before any test", async () => {
    const devices = new Devices([MIC]);
    patchWithCleanup(browser.navigator, {mediaDevices: devices});
    mockPermission("microphone", "denied");
    await mountPanel();
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await waitFor(`${AUDIO} .o_voiceml_mic_denied`);
    expect(devices.asked).toBe(0);
});
