import {MENU, NUMBER, gone, mountPanel, until} from "./rtc_panel.esm";
import {advanceTime, describe, expect, test, waitFor} from "@odoo/hoot";
import {contains, onRpc} from "@web/../tests/web_test_helpers";
import {contractToken} from "./rtc_transport.esm";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

// The call check, on the SDK's own preflight over the offline transport.
describe.current.tags("desktop");
defineMailModels();

const CHECK = `${MENU} .o_voiceml_call_check`;
const RESULT = `${CHECK} .o_voiceml_check_result`;
const PROGRESS = `${CHECK} .o_voiceml_check_progress`;
const START = `${CHECK} button[title='Place a test call and measure it']`;
const STOP = `${CHECK} button[title='Stop the test call']`;
const IDENTITY = "odoo_test_1_2_check";

const TOTALS = {packetsLostFraction: 1, packetsLost: 3};
const sample = (more) => ({
    timestamp: Date.now(),
    codecName: "opus",
    mos: 4.3,
    rtt: 40,
    jitter: 3,
    totals: TOTALS,
    ...more,
});

async function openCheck({authorized = true} = {}) {
    const panel = await mountPanel();
    let asked = 0;
    onRpc("res.users", "voiceml_phone_check", () => {
        asked++;
        return authorized && {token: contractToken({identity: IDENTITY})};
    });
    // The SDK's check makes a device of its own: over the same transport here
    const run = panel.Device.runPreflight;
    panel.Device.runPreflight = (token, options) =>
        run.call(panel.Device, token, {
            ...options,
            // No audio context starts without a gesture in a test browser
            fakeMicInput: false,
            deviceFactory: (value, more) => new panel.Device(value, more),
        });
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await waitFor(CHECK);
    return {...panel, asked: () => asked};
}

async function placed({transports}) {
    await until(() => transports[1]?.calls.length === 1);
    return transports[1].calls[0];
}

test("a check runs only when asked, and measures its own call", async () => {
    const panel = await openCheck();
    expect(panel.asked()).toBe(0);
    await contains(START).click();
    await waitFor(`${PROGRESS}:contains(Placing)`);
    const wire = await placed(panel);
    expect(panel.devices[1].token).not.toBe(panel.devices[0].token);
    wire.open();
    await waitFor(`${PROGRESS}:contains(you should hear a message)`);
    wire.emit("sample", sample());
    wire.emit("sample", sample());
    wire.end();
    await waitFor(`${RESULT}:contains(Calls work from this browser)`);
    expect(`${CHECK} li:contains(40 ms)`).toHaveCount(1);
    expect(RESULT).toHaveClass("text-success");
    // The phone itself was not touched, and the check's device is gone
    expect(panel.phone.session).toBe(null);
    expect(panel.phone.state.status).toBe("registered");
    expect(panel.devices[1].state).toBe("destroyed");
});

test("a poor network is a warning, and a declined call names the setup", async () => {
    const panel = await openCheck();
    await contains(START).click();
    let wire = await placed(panel);
    wire.open();
    await waitFor(`${PROGRESS}:contains(you should hear a message)`);
    wire.emit("sample", sample({mos: 2.1, rtt: 900}));
    wire.end();
    await waitFor(`${RESULT}:contains(network is poor)`);
    await contains(START).click();
    await until(() => panel.transports[2]?.calls.length === 1);
    wire = panel.transports[2].calls[0];
    wire.end();
    await waitFor(`${RESULT}:contains(did not answer the test call)`);
});

test("a check can be stopped, and says nothing more", async () => {
    const panel = await openCheck();
    await contains(START).click();
    const wire = await placed(panel);
    wire.open();
    await waitFor(`${PROGRESS}:contains(you should hear a message)`);
    await contains(STOP).click();
    await waitFor(`${RESULT}:contains(was stopped)`);
    expect(panel.devices[1].state).toBe("destroyed");
    expect(wire.log).toEqual(["disconnect"]);
    // Another can run at once
    expect(START).toBeEnabled();
});

test("a call stops the check, and none starts during one", async () => {
    const panel = await openCheck();
    await contains(START).click();
    await placed(panel);
    await panel.phone.dial(NUMBER);
    await waitFor(`${RESULT}:contains(Stopped for a call)`);
    expect(panel.devices[1].state).toBe("destroyed");
    expect(START).not.toBeEnabled();
    expect(panel.phone.session.status()).toBe("connecting");
});

test("closing the audio view ends the check", async () => {
    const panel = await openCheck();
    await contains(START).click();
    await placed(panel);
    await contains(`${MENU} button[title='Audio devices and phone checks']`).click();
    await gone(CHECK);
    expect(panel.devices[1].state).toBe("destroyed");
});

test("a refused check, one without a phone, and one that never ends", async () => {
    const refused = await openCheck({authorized: false});
    await contains(START).click();
    await waitFor(`${RESULT}:contains(could not prepare)`);
    expect(refused.devices).toHaveLength(1);
    onRpc("res.users", "voiceml_phone_check", () => ({
        token: contractToken({identity: IDENTITY}),
    }));
    await contains(START).click();
    await placed(refused);
    await advanceTime(46000);
    await waitFor(`${RESULT}:contains(timed out)`);
    expect(refused.devices[1].state).toBe("destroyed");
});
