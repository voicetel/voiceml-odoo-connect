import {advanceTime, describe, expect, test, waitFor} from "@odoo/hoot";
import {codecModifier, makeUserAgent} from "@voiceml_connector/webphone/sip.esm";
import {
    contains,
    mountView,
    onRpc,
    patchWithCleanup,
} from "@web/../tests/web_test_helpers";
import {defineMailModels, startServer} from "@mail/../tests/mail_test_helpers";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {loadJS} from "@web/core/assets";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";

describe.current.tags("desktop");
defineMailModels();

const arch = `<form><field name="phone" widget="phone"/></form>`;

async function mountPartner() {
    const pyEnv = await startServer();
    const resId = pyEnv["res.partner"].create({name: "Dest", phone: "+16313530000"});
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
    expect.verifySteps(["+16313530000"]);
});

test("VoiceML call button is hidden without the VoiceML User group", async () => {
    onRpc("has_group", () => false);
    await mountPartner();
    expect(".o_field_phone a.o_form_uri").toHaveCount(1);
    expect(".o_field_phone_voiceml").toHaveCount(0);
});

function fakeSIP() {
    const created = [];
    const SessionState = {
        Initial: "Initial",
        Established: "Established",
        Terminated: "Terminated",
    };
    const RegistererState = {Unregistered: "Unregistered"};
    class FakeSession {
        constructor(agent, target) {
            this.state = SessionState.Initial;
            this.stateChange = {
                addListener: (listener) => (this.onStateChange = listener),
            };
            this.remoteIdentity = {uri: target};
            this.sessionDescriptionHandler = {
                remoteMediaStream: new MediaStream(),
                enableSenderTracks: (enable) => expect.step(`mic:${enable}`),
                sendDtmf: (digits) => {
                    expect.step(`dtmf:${digits}`);
                    return true;
                },
            };
        }
        async invite(options) {
            if (options) {
                expect.step(`hold:${options.sessionDescriptionHandlerOptions.hold}`);
                options.requestDelegate.onAccept();
            } else {
                expect.step(`dial:${this.remoteIdentity.uri.user}`);
            }
        }
        change(state) {
            this.state = state;
            this.onStateChange?.(state);
        }
        async accept() {
            this.change(SessionState.Established);
        }
        async reject({statusCode} = {}) {
            expect.step(`reject:${statusCode || 480}`);
            this.change(SessionState.Terminated);
        }
        async cancel() {
            this.change(SessionState.Terminated);
        }
        async bye() {
            this.change(SessionState.Terminated);
        }
    }
    class FakeUserAgent {
        static makeURI(uri) {
            return {uri, user: uri.slice(4).split("@")[0]};
        }
        constructor(config) {
            created.push(config);
        }
        async start() {
            this.connected = true;
            await this.delegate.onConnect();
        }
        isConnected() {
            return this.connected;
        }
        async reconnect() {
            expect.step("reconnect");
            await this.start();
        }
        async stop() {
            this.connected = false;
        }
    }
    class FakeRegisterer {
        stateChange = {addListener: (listener) => (this.onStateChange = listener)};
        async register({requestDelegate}) {
            requestDelegate.onAccept();
        }
    }
    return {
        created,
        UserAgent: FakeUserAgent,
        Registerer: FakeRegisterer,
        Inviter: FakeSession,
        RegistererState,
        SessionState,
    };
}

function mockPhoneConfig() {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    onRpc("res.users", "voiceml_webphone", () => ({
        username: "101",
        password: "pw",
        domain: "sip.example.com",
        wss_url: "wss://sip.example.com:8443",
    }));
    return SIP;
}

test("the bundled SIP.js exposes the phone's registration and call APIs", async () => {
    await loadJS("/voiceml_connector/static/lib/sip.js/sip.min.js");
    const agent = makeUserAgent({
        username: "101",
        password: "pw",
        domain: "sip.example.com",
        wss_url: "wss://sip.example.com:8443",
    });
    const {Inviter, Registerer, UserAgent} = globalThis.SIP;
    expect(new Registerer(agent)).toBeInstanceOf(Registerer);
    const target = UserAgent.makeURI("sip:101@sip.example.com");
    expect(new Inviter(agent, target)).toBeInstanceOf(Inviter);
    await agent.stop();
});

test("registered webphone takes phone-field calls and runs call controls", async () => {
    const SIP = mockPhoneConfig();
    onRpc("has_group", () => true);
    onRpc("voiceml.call", "action_click_to_call", () =>
        expect.step("unexpected callback")
    );
    await mountPartner();
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_status_dot.registered");
    expect(SIP.created).toHaveLength(1);
    expect(SIP.created[0].uri.uri).toBe("sip:101@sip.example.com");
    expect(SIP.created[0].transportOptions.server).toBe("wss://sip.example.com:8443");
    await contains(".o_field_phone_voiceml").click();
    const session = phone.session;
    expect(phone.state.remote).toBe("+16313530000");
    session.change(SIP.SessionState.Established);
    expect(phone.audio.el.srcObject).toBe(
        session.sessionDescriptionHandler.remoteMediaStream
    );
    phone.toggleMute();
    await phone.toggleHold();
    await phone.toggleHold();
    phone.toggleMute();
    phone.press({currentTarget: {dataset: {digit: "1"}}});
    phone.hangup();
    expect(phone.session).toBe(null);
    expect(phone.audio.el.srcObject).toBe(null);
    expect.verifySteps([
        "dial:+16313530000",
        "mic:false",
        "hold:true",
        "mic:false",
        "hold:false",
        "mic:false",
        "mic:true",
        "dtmf:1",
    ]);
});

test("webphone opens for an incoming call and rejects a second caller", async () => {
    const SIP = mockPhoneConfig();
    const phone = await mountWithCleanup(Webphone);
    const invitation = new SIP.Inviter(phone.agent, {user: "+16313530000"});
    phone.incoming(invitation);
    expect(phone.state.open).toBe(true);
    phone.incoming(new SIP.Inviter(phone.agent, {user: "101"}));
    await contains(".o_voiceml_webphone .btn-success").click();
    expect(phone.state.phase).toBe("active");
    invitation.change(SIP.SessionState.Terminated);
    expect(phone.state.phase).toBe(null);
    expect.verifySteps(["reject:486"]);
});

test("webphone recovers registration after the SIP transport drops", async () => {
    mockPhoneConfig();
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_status_dot.registered");
    phone.agent.connected = false;
    phone.agent.delegate.onDisconnect();
    expect(phone.state.status).toBe("failed");
    await advanceTime(1000);
    await waitFor(".o_voiceml_status_dot.registered");
    expect.verifySteps(["reconnect"]);
});

test("webphone can find a contact and dial from favorites", async () => {
    mockPhoneConfig();
    onRpc("res.partner", "search_read", () => [
        {id: 1, display_name: "Test Contact", phone_sanitized: "+16313530000"},
    ]);
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await contains("button:contains(Contacts and favorites)").click();
    await contains("input[aria-label='Find a contact']").edit("Test");
    await contains("button:contains(Search)").click();
    await contains("button[title='Toggle favorite']").click();
    await contains("button:contains(+16313530000)").click();
    expect(phone.state.remote).toBe("+16313530000");
    expect.verifySteps(["dial:+16313530000"]);
});

test("webphone is unconfigured without an extension", async () => {
    const SIP = fakeSIP();
    patchWithCleanup(globalThis, {SIP});
    onRpc("res.users", "voiceml_webphone", () => ({}));
    const phone = await mountWithCleanup(Webphone);
    await contains(".o_voiceml_webphone > button").click();
    await waitFor(".o_voiceml_webphone .text-muted");
    expect(phone.state.status).toBe("unconfigured");
    expect(SIP.created).toHaveLength(0);
});

test("webphone codec modifier prefers opus, PCMU, PCMA and CN", async () => {
    const sdp = [
        "v=0",
        "m=audio 9 UDP/TLS/RTP/SAVPF 111 0 8 9 13 101",
        "a=rtpmap:111 opus/48000/2",
        "a=fmtp:111 minptime=10",
        "a=rtpmap:0 PCMU/8000",
        "a=rtpmap:8 PCMA/8000",
        "a=rtpmap:9 G722/8000",
        "a=rtpmap:13 CN/8000",
        "a=rtpmap:101 telephone-event/8000",
    ].join("\r\n");
    const result = await codecModifier({sdp, type: "offer"});
    expect(result.sdp.includes("m=audio 9 UDP/TLS/RTP/SAVPF 111 0 8 13 101")).toBe(
        true
    );
    expect(result.sdp.includes("G722")).toBe(false);
    expect(result.sdp.includes("minptime=10;useinbandfec=1")).toBe(true);
});
