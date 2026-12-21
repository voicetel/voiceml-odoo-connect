import {CALLER, MENU, NUMBER, gone, mountPanel, ready, until} from "./rtc_panel.esm";
import {contains, makeServerError, onRpc} from "@web/../tests/web_test_helpers";
import {describe, expect, test, waitFor} from "@odoo/hoot";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

// Messages with a colleague during a call, on the real SDK.
describe.current.tags("desktop");
defineMailModels();

const button = (title) => `${MENU} button[title='${title}']`;
const OPEN = button("Messages on this call");
const CHAT = `${MENU} .o_voiceml_chat`;
const UNREAD = `${MENU} .o_voiceml_chat_unread`;
const TYPE = "user-defined-message";

async function mountWithColleague({open} = {}) {
    const panel = await mountPanel();
    const opened = [];
    onRpc("voiceml.call", "action_browser_messages", ({args}) => {
        opened.push(args[0]);
        return open ? open() : true;
    });
    await panel.phone.callColleague(5);
    const [wire] = panel.transport.calls;
    // The contract's message is recorded whole
    wire.sent = [];
    wire.sendMessage = async (message) => {
        wire.sent.push(message);
        if (wire.refuseMessage) {
            throw panel.VoiceML.voiceMLError(31000, "not sent");
        }
    };
    wire.open();
    await ready(panel.phone);
    return {...panel, wire, opened, call: panel.phone.session};
}

async function write(text) {
    await contains(`${CHAT} input`).edit(text, {confirm: false});
    await contains(button("Send the message")).click();
}

const receive = (wire, content) =>
    wire.emit("messageReceived", {content, messageType: TYPE});

test("a message goes out as sent, not as delivered", async () => {
    const {wire, opened, call} = await mountWithColleague();
    expect(opened).toEqual([]);
    await contains(OPEN).click();
    await write("Can you take line 2?");
    await waitFor(`${CHAT} li:contains(Can you take line 2?):contains(Sent)`);
    await write("Thanks");
    await until(() => wire.sent.length === 2);
    // Odoo is asked once per call
    expect(opened).toEqual([call.parameters.CallSid]);
    expect(wire.sent[0].messageType).toBe(TYPE);
    expect(wire.sent[0].content.text).toBe("Can you take line 2?");
    // Odoo could not pass the second one on
    receive(wire, {failed: wire.sent[1].content.id});
    await waitFor(`${CHAT} li:contains(Thanks):contains(Not sent)`);
});

test("a received message is text, counted until read, and shown once", async () => {
    const {phone, wire} = await mountWithColleague();
    const message = {id: "abcdefgh-1", text: "<img src=x onerror=alert(1)>"};
    receive(wire, message);
    receive(wire, message);
    await waitFor(`${UNREAD}:contains(1)`);
    // Not ours, or not a message
    receive(wire, "text");
    receive(wire, null);
    receive(wire, {id: 7, text: "x"});
    receive(wire, {id: "abcdefgh-2", text: {html: "x"}});
    await contains(OPEN).click();
    await waitFor(`${CHAT} li:contains(onerror)`);
    expect(`${CHAT} li`).toHaveCount(1);
    expect(`${CHAT} img`).toHaveCount(0);
    await gone(UNREAD);
    receive(wire, {id: "abcdefgh-3", text: "And this"});
    await waitFor(`${CHAT} li:contains(And this)`);
    expect(phone.state.chatUnread).toBe(0);
});

test("messages go with their call, and a late one is nobody's", async () => {
    const {phone, transport, wire} = await mountWithColleague();
    receive(wire, {id: "abcdefgh-1", text: "First call"});
    await waitFor(UNREAD);
    wire.end();
    await until(() => !phone.session);
    await phone.callColleague(6);
    transport.calls[1].open();
    await ready(phone);
    receive(wire, {id: "abcdefgh-2", text: "Late"});
    phone.onCallMessage({}, {content: {id: "abcdefgh-3", text: "Late"}});
    await contains(OPEN).click();
    await waitFor(CHAT);
    expect(`${CHAT} li`).toHaveCount(0);
});

test("the line on hold keeps its messages and counts new ones", async () => {
    const {phone, transport, wire, call} = await mountWithColleague();
    await contains(OPEN).click();
    receive(wire, {id: "abcdefgh-1", text: "Before"});
    transport.ring(CALLER);
    await contains(button("Hold this call and answer the other")).click();
    await until(() => phone.session !== call);
    await ready(phone);
    // A caller from outside has no messages
    expect(OPEN).toHaveCount(0);
    receive(wire, {id: "abcdefgh-2", text: "While on hold"});
    await contains(button("Hold this call and go back to the other")).click();
    await until(() => phone.session === call);
    await waitFor(`${CHAT} li:contains(While on hold)`);
    expect(phone.state.chatUnread).toBe(1);
});

test("a refusal says why, and the next message asks again", async () => {
    let refused = true;
    const {wire, opened, notices, phone} = await mountWithColleague({
        open: () => {
            if (refused) {
                throw makeServerError({message: "Your colleague is on their phone."});
            }
            return true;
        },
    });
    await contains(OPEN).click();
    await write("Hello");
    await waitFor(`${CHAT} li:contains(Hello):contains(Not sent)`);
    expect(notices).toEqual(["Your colleague is on their phone."]);
    expect(wire.sent).toEqual([]);
    refused = false;
    await write("Hello again");
    await waitFor(`${CHAT} li:contains(Hello again):contains(Sent)`);
    expect(opened).toHaveLength(2);
    // The SDK could not send it: the call goes on
    wire.refuseMessage = true;
    await write("Lost");
    await waitFor(`${CHAT} li:contains(Lost):contains(Not sent)`);
    expect(phone.canControl).toBe(true);
});

test("a call to a number has no messages", async () => {
    const {phone, transport} = await mountPanel();
    await phone.dial(NUMBER);
    transport.calls[0].open();
    await ready(phone);
    expect(OPEN).toHaveCount(0);
});
