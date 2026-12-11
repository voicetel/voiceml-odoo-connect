import {contains, mountView, onRpc} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {describe, expect, test} from "@odoo/hoot";

describe.current.tags("desktop");
defineMailModels();

const arch = `<form><field name="phone" widget="phone"/></form>`;

async function mountPartner() {
    const pyEnv = await startServer();
    const resId = pyEnv["res.partner"].create({name: "Dest", phone: "+15005550300"});
    await mountView({
        type: "form",
        resModel: "res.partner",
        resId,
        readonly: true,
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
    await contains(".o_field_phone_voiceml").click();
    expect.verifySteps(["+15005550300"]);
});

test("VoiceML call button is hidden without the VoiceML User group", async () => {
    onRpc("has_group", () => false);
    await mountPartner();
    expect(".o_field_phone a.o_form_uri").toHaveCount(1);
    expect(".o_field_phone_voiceml").toHaveCount(0);
});
