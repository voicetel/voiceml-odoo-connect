import {
    contains,
    mountView,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {describe, expect, test} from "@odoo/hoot";
import {EventBus} from "@odoo/owl";
import {browser} from "@web/core/browser/browser";
import {voicemlCallHandler} from "@voiceml_connector/phone_field/call_button.esm";

describe.current.tags("desktop");
defineMailModels();

const CALL = ".o_field_phone .o_phone_form_link:contains(Call)";
const arch = `<form><field name="phone" widget="phone"/></form>`;

/** What the server says of the user's phones. */
const mockPhones = (phones) =>
    onRpc("res.users", "voiceml_phone_registration", () => ({
        sdk: "voiceml",
        practice: true,
        own_phone: false,
        ...phones,
    }));

async function mountPartner(phone = "+16313530000", readonly = true) {
    const pyEnv = await startServer();
    const resId = pyEnv["res.partner"].create({name: "Dest", phone});
    await mountView({
        type: "form",
        resModel: "res.partner",
        resId,
        readonly,
        arch,
    });
}

test("VoiceML call button places a click-to-call", async () => {
    onRpc("has_group", () => true);
    mockPhones({own_phone: true});
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(args[0]);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner();
    // Odoo's own Call button: there is no second one beside it
    expect(CALL).toHaveCount(1);
    expect(".o_field_phone_voiceml").toHaveCount(0);
    await contains(CALL).click();
    await expect.waitForSteps(["+16313530000"]);
});

test("Odoo's Call button calls through VoiceML in an editable form", async () => {
    onRpc("has_group", () => true);
    mockPhones({own_phone: true});
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(args[0]);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner("+16313530000", false);
    // Odoo shows it on hover
    await contains(CALL, {visible: false}).click();
    await expect.waitForSteps(["+16313530000"]);
});

test("VoiceML call button renders once per row in a list", async () => {
    onRpc("has_group", () => true);
    mockPhones({own_phone: true});
    const pyEnv = await startServer();
    pyEnv["res.partner"].create({name: "Dest", phone: "+16313530000"});
    await mountView({
        type: "list",
        resModel: "res.partner",
        domain: [["name", "=", "Dest"]],
        arch: `<list><field name="phone" widget="phone"/></list>`,
    });
    expect(".o_data_row").toHaveCount(1);
    expect(".o_data_row .o_field_phone_voiceml").toHaveCount(1);
    expect(".o_data_row .o_phone_form_link").toHaveCount(0);
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(args[0]);
        return {type: "ir.actions.act_window_close"};
    });
    await contains(".o_data_row .o_field_phone_voiceml").click();
    await expect.waitForSteps(["+16313530000"]);
});

test("without the VoiceML User group, the device's phone calls", async () => {
    onRpc("has_group", () => false);
    patchWithCleanup(browser, {open: (url) => expect.step(url)});
    await mountPartner();
    await contains(CALL).click();
    await expect.waitForSteps(["tel:+16313530000"]);
});

test("a VoiceML user without a phone calls from the device's", async () => {
    onRpc("has_group", () => true);
    mockPhones();
    onRpc("voiceml.call", "action_click_to_call", () => expect.step("click-to-call"));
    patchWithCleanup(browser, {open: (url) => expect.step(url)});
    await mountPartner();
    await contains(CALL).click();
    await expect.waitForSteps(["tel:+16313530000"]);
});

function mockHandlerEnv({
    registration = {token: "tok", own_phone: true},
    handle = false,
} = {}) {
    const calls = [];
    const bus = new EventBus();
    if (handle) {
        bus.addEventListener("voiceml:dial", (ev) => {
            ev.detail.handled = Promise.resolve(true);
        });
    }
    const env = {
        bus,
        services: {
            voiceml_webphone: {getRegistration: async () => registration},
            orm: {
                call: async (model, method, args) => {
                    calls.push([model, method, args]);
                    return {type: "ir.actions.act_window_close"};
                },
            },
            action: {doAction: async (action) => action},
        },
    };
    return {env, calls};
}

test("VoiceML handler fallback passes the lead ID from a CRM lead", async () => {
    await startServer();
    onRpc("has_group", () => true);
    const {env, calls} = mockHandlerEnv();
    const fallback = () => "fallback";
    const result = await voicemlCallHandler.execute(
        env,
        {phoneNumber: "+16313530000", resModel: "crm.lead", resId: 42},
        {fallback}
    );
    expect(result).toBe(true);
    expect(calls).toEqual([
        ["voiceml.call", "action_click_to_call", ["+16313530000", ["crm.lead", 42]]],
    ]);
});

test("VoiceML handler fallback names a contact it is called from", async () => {
    await startServer();
    onRpc("has_group", () => true);
    const {env, calls} = mockHandlerEnv();
    const result = await voicemlCallHandler.execute(
        env,
        {phoneNumber: "+16313530000", resModel: "res.partner", resId: 7},
        {fallback: () => "fallback"}
    );
    expect(result).toBe(true);
    expect(calls).toEqual([
        ["voiceml.call", "action_click_to_call", ["+16313530000", ["res.partner", 7]]],
    ]);
});

test("VoiceML handler fallback names no record of another model", async () => {
    await startServer();
    onRpc("has_group", () => true);
    const {env, calls} = mockHandlerEnv();
    const result = await voicemlCallHandler.execute(
        env,
        {phoneNumber: "+16313530000", resModel: "res.company", resId: 1},
        {fallback: () => "fallback"}
    );
    expect(result).toBe(true);
    expect(calls).toEqual([
        ["voiceml.call", "action_click_to_call", ["+16313530000", false]],
    ]);
});

test("VoiceML handler skips fallback RPC when the browser phone handles", async () => {
    await startServer();
    onRpc("has_group", () => true);
    const {env, calls} = mockHandlerEnv({handle: true});
    const result = await voicemlCallHandler.execute(
        env,
        {phoneNumber: "+16313530000", resModel: "crm.lead", resId: 42},
        {fallback: () => "fallback"}
    );
    expect(result).toBe(true);
    expect(calls).toEqual([]);
});
