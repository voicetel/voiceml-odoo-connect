import {NUMBER, mountPanel, until} from "./rtc_panel.esm";
import {advanceTime, animationFrame, describe, expect, test, waitFor} from "@odoo/hoot";
import {
    contains,
    makeServerError,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {EventBus} from "@odoo/owl";
import {PhoneTabs} from "@voiceml_connector/webphone/tabs.esm";
import {VoiceMLCallButton} from "@voiceml_connector/phone_field/call_button.esm";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";

describe.current.tags("desktop");
defineMailModels();

/** Web Locks with one holder; the others wait. */
function fakeLocks() {
    let held = false;
    return {
        request(name, options, callback) {
            if (!held) {
                held = true;
                return Promise.resolve(callback({name}));
            }
            return options.ifAvailable
                ? Promise.resolve(callback(null))
                : new Promise(() => undefined);
        },
    };
}

/** Two tabs over one channel: the first has the phone and answers `accept`. */
function twoTabs(accept) {
    patchWithCleanup(navigator, {locks: fakeLocks()});
    const ignore = () => undefined;
    const callbacks = {onLeader: ignore, onFollower: ignore, onMessage: ignore};
    const name = `voiceml.test:${Math.random()}`;
    const phone = new PhoneTabs(name, {...callbacks, onAsk: accept});
    const tab = new PhoneTabs(name, callbacks);
    phone.start();
    tab.start();
    return {phone, tab, stop: () => [phone, tab].forEach((tabs) => tabs.stop())};
}

/** The follower has heard from the tab with the phone. */
async function introduced({phone, tab}) {
    phone.post({type: "state", state: {}});
    await until(() => tab.phone === phone.id);
}

test("a request is answered by the tab with the phone", async () => {
    const tabs = twoTabs((name, args) => {
        expect.step(`${name}:${args.number}`);
        return args.number === NUMBER;
    });
    // Nobody to ask yet
    expect(await tabs.tab.ask("dial", {number: NUMBER})).toBe(false);
    await introduced(tabs);
    expect(await tabs.tab.ask("dial", {number: NUMBER})).toBe(true);
    expect(await tabs.tab.ask("dial", {number: "other"})).toBe(false);
    expect.verifySteps([`dial:${NUMBER}`, "dial:other"]);
    tabs.stop();
});

test("no answer in time is a refusal, and a late request is not carried out", async () => {
    const tabs = twoTabs(() => {
        expect.step("carried out");
        return true;
    });
    await introduced(tabs);
    // The tab with the phone is stuck: the request waits for it
    const receive = tabs.phone.receive;
    const late = [];
    tabs.phone.receive = (message) => late.push(message);
    let accepted = null;
    tabs.tab.ask("dial", {number: NUMBER}).then((value) => (accepted = value));
    await until(() => late.length === 1);
    await advanceTime(3500);
    expect(accepted).toBe(null);
    await advanceTime(1000);
    expect(accepted).toBe(false);
    tabs.phone.receive = receive;
    tabs.phone.receive(late[0]);
    expect.verifySteps([]);
    expect(tabs.tab.asked.size).toBe(0);
    tabs.stop();
});

test("only the tab that was asked acts, and its answer outlives its phone", async () => {
    const tabs = twoTabs(() => {
        expect.step("carried out");
        return true;
    });
    await introduced(tabs);
    // While the phone moves, a second tab may take itself for its holder
    tabs.tab.leader = true;
    tabs.tab.onAsk = () => expect.step("wrong tab");
    expect(await tabs.tab.ask("dial", {number: NUMBER})).toBe(true);
    // A tab that lost the phone does not act for another
    tabs.phone.leader = false;
    tabs.phone.answer({id: "1", to: tabs.phone.id, until: Date.now() + 1000});
    expect.verifySteps(["carried out"]);
    tabs.stop();
});

/** Two Odoo tabs, each with its own page: the first has the phone. */
async function twoPhones({refusal = false} = {}) {
    patchWithCleanup(navigator, {locks: fakeLocks()});
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(`callback:${args[0]}`);
        return {type: "ir.actions.act_window_close"};
    });
    const {phone: first, transport, notices} = await mountPanel();
    onRpc("voiceml.call", "action_browser_call", ({args}) => {
        expect.step(`browser:${args[0]}`);
        if (refusal) {
            throw makeServerError({message: refusal});
        }
        return {ticket: "t".repeat(32), to: args[0], colleague_id: false};
    });
    const env = Object.assign(Object.create(first.env), {bus: new EventBus()});
    const second = await mountWithCleanup(Webphone, {env});
    await until(() => second.state.away?.status === "registered");
    await mountWithCleanup(VoiceMLCallButton, {
        env,
        props: {name: "phone", record: {data: {phone: NUMBER}, resModel: "x"}},
    });
    return {first, second, transport, notices};
}

const CALL = ".o_field_phone_voiceml";

test("the Call button of a following tab dials in the tab with the phone", async () => {
    const {first, transport} = await twoPhones();
    await contains(CALL).click();
    await until(() => transport.calls.length === 1);
    expect(first.session).not.toBe(null);
    expect.verifySteps([`browser:${NUMBER}`]);
});

test("a phone that became busy meanwhile leaves the call to the callback", async () => {
    const {first, second, transport} = await twoPhones();
    // The first tab is on a call when the request reaches it
    const checked = Promise.withResolvers();
    const busy = Promise.withResolvers();
    const normalize = second.normalize.bind(second);
    second.normalize = async (value) => {
        checked.resolve();
        await busy.promise;
        return normalize(value);
    };
    await contains(CALL).click();
    await checked.promise;
    await first.dial("+12165285911");
    busy.resolve();
    await until(() => !second.tabs.asked.size && transport.calls.length === 1);
    await expect.waitForSteps(["browser:+12165285911", `callback:${NUMBER}`]);
    expect(transport.calls).toHaveLength(1);
});

test("a call Odoo refuses the tab with the phone is not placed as a callback", async () => {
    const refusal = "This number may not be called.";
    const {first, second, transport, notices} = await twoPhones({refusal});
    // The phone took the call on: what Odoo answers it is told where it is
    expect.errors(1);
    await contains(CALL).click();
    await waitFor(`.modal:contains(${refusal})`);
    await until(() => !first.dialing && !second.tabs.asked.size);
    await animationFrame();
    expect(".modal").toHaveCount(1);
    expect(first.session).toBe(null);
    expect(transport.calls).toHaveLength(0);
    expect(notices).toEqual([]);
    expect.verifyErrors([refusal]);
    expect.verifySteps([`browser:${NUMBER}`]);
});

test("a call the phone's device cannot start is not placed as a callback", async () => {
    const {first, second, transport, notices} = await twoPhones();
    transport.refusal = new Error("no microphone");
    await contains(CALL).click();
    await until(() => notices.length === 1);
    await until(() => !first.dialing && !second.tabs.asked.size);
    expect(notices).toEqual(["The phone could not complete the call."]);
    expect(first.session).toBe(null);
    await animationFrame();
    expect(".modal").toHaveCount(0);
    expect.verifySteps([`browser:${NUMBER}`]);
});

test("a phone that lost its registration refuses", async () => {
    const {first, second, transport} = await twoPhones();
    first.state.status = "offline";
    // What the second tab saw last
    second.state.away = {...second.state.away, status: "registered"};
    expect(await second.dialElsewhere(NUMBER, false)).toBe(false);
    expect(transport.calls).toHaveLength(0);
    expect.verifySteps([]);
});
