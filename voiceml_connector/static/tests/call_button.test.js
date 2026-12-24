import {contains, mountView, onRpc} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {describe, expect, test} from "@odoo/hoot";
import {VoiceMLCallButton} from "@voiceml_connector/phone_field/call_button.esm";
import {makeMockEnv} from "@web/../tests/_framework/env_test_helpers";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";

describe.current.tags("desktop");
defineMailModels();

const arch = `<form><field name="phone" widget="phone"/></form>`;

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
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        expect.step(args[0]);
        return {type: "ir.actions.act_window_close"};
    });
    await mountPartner();
    expect(".o_field_phone_voiceml").toHaveCount(1);
    await contains(".o_field_phone_voiceml").click();
    expect.verifySteps(["+16313530000"]);
});

test("VoiceML call button renders once in an editable form", async () => {
    onRpc("has_group", () => true);
    await mountPartner("+16313530000", false);
    expect(".o_field_phone_voiceml").toHaveCount(1);
});

test("VoiceML call button renders once per row in a list", async () => {
    onRpc("has_group", () => true);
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
});

test("VoiceML call button is hidden without the VoiceML User group", async () => {
    onRpc("has_group", () => false);
    await mountPartner();
    expect(".o_field_phone a.o_form_uri").toHaveCount(1);
    expect(".o_field_phone_voiceml").toHaveCount(0);
});

test("VoiceML call button fallback RPC passes the CRM lead ID", async () => {
    onRpc("has_group", () => true);
    const calls = [];
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        calls.push(args);
        return {type: "ir.actions.act_window_close"};
    });
    const env = await makeMockEnv();
    const dialed = [];
    env.bus.addEventListener("voiceml:dial", (ev) => dialed.push(ev.detail));
    await mountWithCleanup(VoiceMLCallButton, {
        env,
        props: {
            name: "phone",
            record: {data: {phone: "+16313530000"}, resModel: "crm.lead", resId: 42},
        },
    });
    await contains(".o_field_phone_voiceml").click();
    expect(dialed).toHaveLength(1);
    expect(dialed[0].origin).toEqual(["crm.lead", 42]);
    expect(calls).toEqual([["+16313530000", ["crm.lead", 42]]]);
});

test("VoiceML call button names a contact it is clicked on", async () => {
    onRpc("has_group", () => true);
    const calls = [];
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        calls.push(args);
        return {type: "ir.actions.act_window_close"};
    });
    const env = await makeMockEnv();
    await mountWithCleanup(VoiceMLCallButton, {
        env,
        props: {
            name: "phone",
            record: {data: {phone: "+16313530000"}, resModel: "res.partner", resId: 7},
        },
    });
    await contains(".o_field_phone_voiceml").click();
    expect(calls).toEqual([["+16313530000", ["res.partner", 7]]]);
});

test("VoiceML call button names no record of another model", async () => {
    onRpc("has_group", () => true);
    const calls = [];
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        calls.push(args);
        return {type: "ir.actions.act_window_close"};
    });
    const env = await makeMockEnv();
    await mountWithCleanup(VoiceMLCallButton, {
        env,
        props: {
            name: "phone",
            record: {data: {phone: "+16313530000"}, resModel: "res.company", resId: 1},
        },
    });
    await contains(".o_field_phone_voiceml").click();
    expect(calls).toEqual([["+16313530000", false]]);
});

test("VoiceML call button skips fallback RPC when the browser phone handles", async () => {
    onRpc("has_group", () => true);
    const calls = [];
    onRpc("voiceml.call", "action_click_to_call", ({args}) => {
        calls.push(args);
        return {type: "ir.actions.act_window_close"};
    });
    const env = await makeMockEnv();
    const origins = [];
    env.bus.addEventListener("voiceml:dial", (ev) => {
        origins.push(ev.detail.origin);
        ev.detail.handled = Promise.resolve(true);
    });
    await mountWithCleanup(VoiceMLCallButton, {
        env,
        props: {
            name: "phone",
            record: {data: {phone: "+16313530000"}, resModel: "crm.lead", resId: 42},
        },
    });
    await contains(".o_field_phone_voiceml").click();
    expect(origins).toEqual([["crm.lead", 42]]);
    expect(calls).toEqual([]);
});
