import {CALLER, MENU, NUMBER, gone, mountWithCall, ready, until} from "./rtc_panel.esm";
import {animationFrame, describe, expect, test, waitFor} from "@odoo/hoot";
import {contains} from "@web/../tests/web_test_helpers";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

// Quality warnings and the rating of a call, on the real SDK.
describe.current.tags("desktop");
defineMailModels();

const NOTICE = `${MENU} .o_voiceml_quality`;
const FEEDBACK = `${MENU} .o_voiceml_feedback`;
const button = (title) => `${MENU} button[title='${title}']`;

/** What the wire says of a measure: its samples carry addresses. */
const DATA = {
    name: "jitter",
    values: [40],
    samples: [{localAddress: "192.0.2.7", remoteAddress: "198.51.100.9"}],
    threshold: {name: "max", value: 30},
};

test("a poor network shows until its last warning clears", async () => {
    const {first} = await mountWithCall();
    first.wire.emit("warning", "high-jitter", DATA);
    await waitFor(`${NOTICE}:contains(network is poor)`);
    // Told twice, and with a second measure: one notice
    first.wire.emit("warning", "high-jitter", DATA);
    first.wire.emit("warning", "low-mos", DATA);
    expect(NOTICE).toHaveCount(1);
    first.wire.emit("warningCleared", "high-jitter", null);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(NOTICE).toHaveCount(1);
    first.wire.emit("warningCleared", "low-mos", null);
    await gone(NOTICE);
    expect(document.querySelector(MENU).innerHTML).not.toMatch(/192\.0\.2\.7/);
});

test("a silent microphone is named, unless the user muted it", async () => {
    const {first} = await mountWithCall();
    first.wire.emit("warning", "constant-audio-input-level", DATA);
    await waitFor(`${NOTICE}:contains(microphone sends no sound)`);
    await contains(button("Mute")).click();
    await gone(NOTICE);
    // The other party being silent is no fault of the call
    first.wire.emit("warning", "constant-audio-output-level", DATA);
    await contains(button("Mute")).click();
    await waitFor(`${NOTICE}:contains(microphone sends no sound)`);
});

test("each line keeps its own warnings, and an ended call's are gone", async () => {
    const {phone, transport, first} = await mountWithCall();
    first.wire.emit("warning", "high-rtt", DATA);
    await waitFor(NOTICE);
    transport.ring(CALLER);
    await contains(button("Hold this call and answer the other")).click();
    await until(() => phone.session !== first.call);
    await ready(phone);
    await gone(NOTICE);
    await contains(button("Hold this call and go back to the other")).click();
    await until(() => phone.session === first.call && !phone.state.pending);
    await waitFor(NOTICE);
    first.wire.end();
    await until(() => phone.session !== first.call);
    await gone(NOTICE);
    phone.setWarning(first.call, "high-rtt", true);
    expect(phone.state.warnings).toEqual([]);
});

test("a call is rated only when the user does it", async () => {
    const {phone, first, notices} = await mountWithCall();
    const ratings = [];
    first.wire.postFeedback = async (score, issue) => ratings.push([score, issue]);
    expect(FEEDBACK).toHaveCount(0);
    await contains(button("Hang up")).click();
    await waitFor(FEEDBACK);
    expect(ratings).toEqual([]);
    await contains(button("There was a sound problem")).click();
    await contains(`${FEEDBACK} button[data-issue='echo']`).click();
    await gone(FEEDBACK);
    expect(ratings).toEqual([[1, "echo"]]);
    expect(notices).toHaveLength(1);
    expect(phone.rated).toBe(null);
});

test("a good rating, a dismissed one, and a new call", async () => {
    const {phone, transport, first} = await mountWithCall();
    const ratings = [];
    const post = async (score) => ratings.push(score);
    first.wire.postFeedback = post;
    first.wire.end();
    await contains(button("The sound was good")).click();
    expect(ratings).toEqual([5]);
    for (const dismiss of [true, false]) {
        await phone.dial(NUMBER);
        await gone(FEEDBACK);
        const wire = transport.calls.at(-1);
        wire.postFeedback = post;
        wire.open();
        await until(() => phone.canControl);
        wire.end();
        await waitFor(FEEDBACK);
        if (dismiss) {
            await contains(button("Do not rate the call")).click();
            await gone(FEEDBACK);
        }
    }
    await phone.dial(NUMBER);
    await gone(FEEDBACK);
    // One never answered has no sound to rate
    transport.calls.at(-1).end();
    await until(() => !phone.session);
    await animationFrame();
    expect(FEEDBACK).toHaveCount(0);
    expect(ratings).toEqual([5]);
});
