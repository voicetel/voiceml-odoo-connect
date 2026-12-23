import {Component, proxy, t, useProps, xml} from "@odoo/owl";
import {animationFrame, describe, expect, test, waitFor} from "@odoo/hoot";
import {
    contains,
    getService,
    mountWithCleanup,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {NumberCard} from "@voiceml_connector/webphone/card.esm";

describe.current.tags("desktop");
defineMailModels();

const A = "+15550001";
const B = "+15550002";
const CARD = ".o_voiceml_card";

function deferred() {
    let resolve = null;
    let reject = null;
    const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return {promise, resolve, reject};
}

async function until(condition) {
    for (let attempt = 0; attempt < 100 && !condition(); attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
    expect(condition()).toBe(true);
}

function card(number, {name, partner, email = "contact@example.com", lead}) {
    return {
        number,
        partner_id: partner,
        name,
        email,
        shared: false,
        history: [],
        related: [
            {
                model: "crm.lead",
                label: "Lead",
                count: 1,
                ids: [lead],
                domain: [],
                field: "partner_id",
                can_create: true,
            },
        ],
    };
}

class CardHost extends Component {
    static components = {NumberCard};
    static template = xml`
        <NumberCard
            number="this.state.number"
            onClose="() => this.close()"
            onCall="(number) => this.props.onCall(number)"
            onText="(number) => this.props.onText(number)"
        />
    `;
    props = useProps({onCall: t.function(), onText: t.function()});

    setup() {
        this.state = proxy({number: A});
    }

    close() {
        return null;
    }
}

async function mountCard() {
    const calls = [];
    const pending = {[A]: [], [B]: []};
    const cards = {
        [A]: card(A, {name: "Alpha", partner: 10, lead: 70}),
        [B]: card(B, {name: "Beta", partner: 20, lead: 71}),
    };
    onRpc("res.users", "voiceml_phone_card", ({args}) => {
        const number = args[0];
        calls.push(number);
        const request = pending[number].shift();
        return request ? request.promise : cards[number];
    });
    const logs = [];
    onRpc("res.users", "voiceml_phone_log_call", ({args}) => {
        logs.push(args);
        return 3;
    });
    const dialed = [];
    const host = await mountWithCleanup(CardHost, {
        props: {
            onCall: (number) => dialed.push(["call", number]),
            onText: (number) => dialed.push(["text", number]),
        },
    });
    const actions = [];
    const notices = [];
    patchWithCleanup(getService("action"), {
        doAction: (action, options) => {
            actions.push({action, options});
        },
    });
    patchWithCleanup(getService("notification"), {
        add: (message, options) => {
            notices.push({message: String(message), options});
        },
    });
    const defer = (number) => {
        const request = deferred();
        pending[number].push(request);
        return request;
    };
    return {host, calls, defer, cards, logs, dialed, actions, notices};
}

test("a number card ignores a stale load that finishes last", async () => {
    const {host, calls, defer, logs, dialed, actions} = await mountCard();
    await waitFor(`${CARD}:contains(Alpha)`);

    const b = defer(B);
    host.state.number = B;
    await until(() => calls.length === 2);
    expect(calls[1]).toBe(B);

    const a = defer(A);
    host.state.number = A;
    await until(() => calls.length === 3);
    expect(calls[2]).toBe(A);

    a.resolve(card(A, {name: "Alpha New", partner: 11, lead: 72}));
    await waitFor(`${CARD}:contains(Alpha New)`);
    b.resolve(card(B, {name: "Beta", partner: 20, lead: 71}));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(`${CARD}:contains(Alpha New)`).toHaveCount(1);
    expect(`${CARD}:contains(Beta)`).toHaveCount(0);

    await contains(`${CARD} button[title='Call this number']`).click();
    await contains(`${CARD} button[title='Text this number']`).click();
    await contains(`${CARD} button[title='Open contact']`).click();
    await contains(`${CARD} button[title='Email the contact']`).click();
    await contains(`${CARD} button[title='Open Lead']`).click();
    expect(actions.map(({action}) => action.res_model)).toEqual([
        "res.partner",
        "mail.compose.message",
        "crm.lead",
    ]);
    expect(actions[0].action.res_id).toBe(11);
    expect(actions[1].action.context.default_res_ids).toEqual([11]);
    expect(actions[2].action.res_id).toBe(72);
    expect(dialed).toEqual([
        ["call", A],
        ["text", A],
    ]);

    await contains(`${CARD} button[title='Log a call']`).click();
    await contains(`${CARD} button[title='Save the call']`).click();
    await until(() => logs.length === 1 && calls.length === 4);
    expect(logs[0][0]).toBe(A);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(`${CARD}:contains(Loading)`).toHaveCount(0);
});

test("stale loads and errors cannot clear or replace the current card", async () => {
    const {host, calls, defer, cards, notices} = await mountCard();
    await waitFor(`${CARD}:contains(Alpha)`);

    // B fails after A has replaced it, while A is still loading: keep loading.
    const b1 = defer(B);
    host.state.number = B;
    await until(() => calls.length === 2);
    const a2 = defer(A);
    host.state.number = A;
    await until(() => calls.length === 3);
    b1.reject(new Error("stale"));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(notices).toEqual([]);
    await waitFor(`${CARD}:contains(Loading)`);
    a2.resolve(card(A, {name: "Alpha Two", partner: 12, lead: 73}));
    await waitFor(`${CARD}:contains(Alpha Two)`);
    expect(`${CARD}:contains(Loading)`).toHaveCount(0);

    // B fails after A has replaced it and finished loading: keep A displayed.
    const b2 = defer(B);
    host.state.number = B;
    await until(() => calls.length === 4);
    const a3 = defer(A);
    host.state.number = A;
    await until(() => calls.length === 5);
    a3.resolve(card(A, {name: "Alpha Three", partner: 13, lead: 74}));
    await waitFor(`${CARD}:contains(Alpha Three)`);
    b2.reject(new Error("stale"));
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(`${CARD}:contains(Alpha Three)`).toHaveCount(1);
    expect(`${CARD}:contains(Loading)`).toHaveCount(0);
    expect(notices).toEqual([]);

    // The current request's error is still reported.
    const b3 = defer(B);
    host.state.number = B;
    await until(() => calls.length === 6);
    b3.reject(new Error("current"));
    await until(() => notices.length === 1);
    expect(notices[0].message).toBe("Could not load the number card.");
    expect(cards[B].number).toBe(B);
});

test("an old on-close refresh cannot overwrite a newer number", async () => {
    const {host, calls, actions} = await mountCard();
    await waitFor(`${CARD}:contains(Alpha)`);
    await contains(`${CARD} button[title='Open contact']`).click();
    const close = actions[0].options.onClose;
    host.state.number = B;
    await until(() => calls.length === 2);
    await waitFor(`${CARD}:contains(Beta)`);
    await close();
    await until(() => calls.length === 3);
    expect(calls).toEqual([A, B, B]);
    await animationFrame();
    expect(`${CARD}:contains(Beta)`).toHaveCount(1);
    expect(`${CARD}:contains(Alpha)`).toHaveCount(0);
});
