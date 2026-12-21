import {CALLER, MENU, mountPanel} from "./rtc_panel.esm";
import {
    MAX_MEDIA_BYTES,
    mediaBytes,
    mediaFits,
} from "@voiceml_connector/webphone/attachments.esm";
import {describe, expect, test, waitFor} from "@odoo/hoot";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {onRpc} from "@web/../tests/web_test_helpers";

describe.current.tags("desktop");
defineMailModels();

const TOO_LARGE = "A picture message can carry at most 5 MB of media.";

/** A file of `size` bytes that says when it is read, and reads as `read` bytes. */
function fakeFile(name, size, read = 4) {
    return {
        name,
        size,
        type: "video/mp4",
        arrayBuffer: async () => {
            expect.step(`read:${name}`);
            return new Uint8Array(read).buffer;
        },
    };
}

const attach = (phone, ...files) => phone.attachFiles({target: {files}});
const names = (phone) => phone.state.attachments.map(({name}) => name);

async function mountThread() {
    onRpc("res.users", "voiceml_phone_thread", ({args}) => ({
        number: args[0],
        name: "Caller Co",
        messages: [],
    }));
    onRpc("res.users", "voiceml_phone_text", () => {
        expect.step("text");
        return false;
    });
    const panel = await mountPanel();
    await panel.phone.openThread(CALLER);
    await waitFor(`${MENU} .o_voiceml_messages textarea`);
    return panel;
}

test("the limit is on the whole message, and includes it", () => {
    expect(mediaBytes([{size: 2}, {}, {size: 3}])).toBe(5);
    expect(mediaFits([], [{size: MAX_MEDIA_BYTES}])).toBe(true);
    expect(mediaFits([], [{size: MAX_MEDIA_BYTES + 1}])).toBe(false);
    expect(mediaFits([{size: 1}], [{size: MAX_MEDIA_BYTES - 1}])).toBe(true);
    expect(mediaFits([{size: 1}], [{size: MAX_MEDIA_BYTES}])).toBe(false);
});

test("a file over the limit is refused before it is read", async () => {
    const {phone, notices} = await mountThread();
    await attach(phone, fakeFile("film.mp4", MAX_MEDIA_BYTES + 1));
    expect(names(phone)).toEqual([]);
    expect(notices).toEqual([TOO_LARGE]);
    // Nothing is left to send
    await phone.sendText();
    expect.verifySteps([]);
});

test("a file of exactly the limit is attached", async () => {
    const {phone, notices} = await mountThread();
    await attach(phone, fakeFile("film.mp4", MAX_MEDIA_BYTES, MAX_MEDIA_BYTES));
    expect(names(phone)).toEqual(["film.mp4"]);
    expect(notices).toEqual([]);
    expect.verifySteps(["read:film.mp4"]);
    // It fills the message
    await attach(phone, fakeFile("dot.mp4", 1));
    expect(names(phone)).toEqual(["film.mp4"]);
    expect(notices).toEqual([TOO_LARGE]);
    expect.verifySteps([]);
});

test("files too large together are refused unread; those attached stay", async () => {
    const {phone, notices} = await mountThread();
    await attach(phone, fakeFile("first.mp4", 4));
    expect.verifySteps(["read:first.mp4"]);
    const half = MAX_MEDIA_BYTES / 2;
    await attach(phone, fakeFile("a.mp4", half), fakeFile("b.mp4", half));
    expect(names(phone)).toEqual(["first.mp4"]);
    expect(notices).toEqual([TOO_LARGE]);
    expect.verifySteps([]);
    // Another choice still fits
    await attach(phone, fakeFile("a.mp4", half), fakeFile("c.mp4", 4));
    expect(names(phone)).toEqual(["first.mp4", "a.mp4", "c.mp4"]);
    expect.verifySteps(["read:a.mp4", "read:c.mp4"]);
});

test("two choices read at the same time cannot pass the limit together", async () => {
    const {phone, notices} = await mountThread();
    const size = MAX_MEDIA_BYTES / 2 + 1;
    await Promise.all([
        attach(phone, fakeFile("a.mp4", size, size)),
        attach(phone, fakeFile("b.mp4", size, size)),
    ]);
    expect(phone.state.attachments).toHaveLength(1);
    expect(notices).toEqual([TOO_LARGE]);
    expect.verifySteps(["read:a.mp4", "read:b.mp4"]);
});
