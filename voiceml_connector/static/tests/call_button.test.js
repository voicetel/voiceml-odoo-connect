import {contains, mountView, onRpc} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {describe, expect, test} from "@odoo/hoot";
import {Webphone} from "@voiceml_connector/webphone/webphone";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";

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

function fakeSIP() {
    const noop = () => undefined;
    class FakeSession {
        bye() {
            noop();
        }
        mute() {
            noop();
        }
        unmute() {
            noop();
        }
    }
    class FakeUserAgent {
        static makeURI(uri) {
            return uri;
        }
        constructor(config) {
            fakeSIP.created.push(config);
            this.delegate = {};
        }
        start() {
            return Promise.resolve();
        }
        register() {
            return Promise.resolve();
        }
        stop() {
            noop();
        }
        invite() {
            return new FakeSession();
        }
    }
    fakeSIP.created = [];
    return {UserAgent: FakeUserAgent, WebSocketInterface: class {}};
}

test("webphone registers with the user's extension and dials", async () => {
    globalThis.SIP = fakeSIP();
    onRpc("res.users", "voiceml_webphone", () => ({
        username: "101",
        password: "pw",
        domain: "sip.example.com",
    }));
    const phone = await mountWithCleanup(Webphone);
    expect(fakeSIP.created).toHaveLength(1);
    expect(fakeSIP.created[0].uri).toBe("sip:101@sip.example.com");
    expect(fakeSIP.created[0].transportOptions.server).toBe("wss://sip.example.com");
    expect(fakeSIP.created[0].authorizationUsername).toBe("101");
    expect(fakeSIP.created[0].authorizationPassword).toBe("pw");
    phone.state.entry = "+1555000";
    phone.dial();
    expect(phone.session).not.toBe(null);
    expect(phone.state.remote).toBe("+1555000");
});

test("webphone is unconfigured without an extension", async () => {
    globalThis.SIP = fakeSIP();
    onRpc("res.users", "voiceml_webphone", () => ({}));
    const phone = await mountWithCleanup(Webphone);
    expect(phone.state.status).toBe("unconfigured");
    expect(fakeSIP.created).toHaveLength(0);
});
