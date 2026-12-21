import {MENU, gone, mountPanel, ready, until} from "./rtc_panel.esm";
import {advanceTime, describe, expect, test, waitFor} from "@odoo/hoot";
import {contains, onRpc, patchWithCleanup} from "@web/../tests/web_test_helpers";
import {SIP_CAPABILITIES} from "./rtc_transport.esm";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

// Video calls between colleagues, on the real SDK.
describe.current.tags("desktop");
defineMailModels();

const VIDEO = `${MENU} .o_voiceml_video`;
const CAMERA = `${MENU} .o_voiceml_camera`;
const ON = `${CAMERA}:contains(Turn off your camera)`;
const OFF = `${CAMERA}:contains(Turn on your camera)`;
const BUTTON = `${MENU} button[title='Video call']`;
const ADA = {id: 5, name: "Ada", status: "available", presence: "", video: true};

/** A camera picture that needs no camera. */
function picture() {
    const canvas = document.createElement("canvas");
    canvas.getContext("2d").fillRect(0, 0, 1, 1);
    return canvas.captureStream();
}

/** The leg can carry a camera, and says what it was asked to do. */
function withVideo(wire, {refuse = 0} = {}) {
    let refusals = refuse;
    wire.startVideo = async () => {
        wire.log.push("video:start");
        if (refusals-- > 0) {
            throw new Error("488 Not Acceptable Here");
        }
    };
    wire.stopVideo = async () => {
        wire.log.push("video:stop");
    };
    return wire;
}

async function mountVideo({video = true, capable = true, camera} = {}) {
    const cameras = [];
    patchWithCleanup(navigator.mediaDevices, {
        getUserMedia: async (constraints) => {
            if (!constraints.video) {
                return new MediaStream();
            }
            if (camera) {
                throw camera;
            }
            const stream = picture();
            cameras.push(...stream.getTracks());
            return stream;
        },
    });
    const asked = [];
    const panel = await mountPanel({
        capabilities: {...SIP_CAPABILITIES, video: capable},
        registration: {video},
    });
    onRpc("res.users", "voiceml_phone_colleagues", () => [ADA]);
    onRpc("voiceml.call", "action_browser_call", ({args}) => {
        asked.push(args);
        return {
            ticket: "t".repeat(32),
            to: "Ada",
            colleague_id: 5,
            video: Boolean(args[3]),
        };
    });
    return {...panel, asked, cameras};
}

/** A video call the user placed, answered by the colleague. */
async function mountWithVideoCall({refuse, ...options} = {}) {
    const panel = await mountVideo(options);
    await panel.phone.dial(false, false, 5, true);
    const wire = withVideo(panel.transport.calls[0], {refuse});
    wire.open();
    await ready(panel.phone);
    return {...panel, wire};
}

test("a video call is chosen when it is placed", async () => {
    const {phone, asked, transport} = await mountVideo();
    await contains(`${MENU} input[aria-label='Name or number to call']`).edit("Ada", {
        confirm: false,
    });
    await advanceTime(300);
    await waitFor(BUTTON);
    await contains(BUTTON).click();
    await until(() => transport.calls.length === 1);
    expect(asked).toEqual([[false, false, 5, true]]);
    expect(phone.state.video).toBe(true);
    // Nothing is shown or sent before the colleague answers
    expect(VIDEO).toHaveCount(0);
    expect(transport.calls[0].log).toEqual([]);
});

test("the caller's camera starts after the answer, and is turned off", async () => {
    const {wire, cameras} = await mountWithVideoCall();
    await waitFor(VIDEO);
    expect(cameras).toHaveLength(0);
    await advanceTime(1500);
    await waitFor(ON);
    expect(wire.log).toEqual(["video:start"]);
    expect(cameras[0].readyState).toBe("live");
    await waitFor(`${VIDEO}.o_voiceml_video_local`);
    await contains(CAMERA).click();
    await waitFor(OFF);
    expect(cameras[0].readyState).toBe("ended");
    expect(wire.log).toEqual(["video:start", "video:stop"]);
});

test("an ordinary call has no video, and cannot get any", async () => {
    const {phone, asked, transport, cameras} = await mountVideo();
    await phone.callColleague(5);
    const wire = withVideo(transport.calls[0]);
    wire.open();
    await ready(phone);
    await advanceTime(5000);
    expect(asked).toEqual([[false, false, 5]]);
    expect(CAMERA).toHaveCount(0);
    expect(VIDEO).toHaveCount(0);
    phone.toggleCamera();
    await advanceTime(5000);
    expect(cameras).toHaveLength(0);
    expect(wire.log).toEqual([]);
});

test("a camera refused while the browsers are joined is tried again", async () => {
    const {wire, notices, cameras} = await mountWithVideoCall({refuse: 1});
    await advanceTime(1500);
    await until(() => wire.log.length === 1);
    await advanceTime(1500);
    await waitFor(ON);
    expect(wire.log).toEqual(["video:start", "video:start"]);
    expect(cameras.map((track) => track.readyState)).toEqual(["ended", "live"]);
    expect(notices).toEqual([]);
});

test("a call that takes no camera goes on without it", async () => {
    const {phone, wire, notices, cameras} = await mountWithVideoCall({refuse: 9});
    for (let tries = 1; tries <= 3; tries++) {
        await advanceTime(1500);
        await until(() => wire.log.length === tries);
    }
    await waitFor(OFF);
    expect(notices).toEqual([
        "The camera could not be added. The call goes on without it.",
    ]);
    expect(cameras.every((track) => track.readyState === "ended")).toBe(true);
    expect(phone.state.phase).toBe("active");
});

test("a blocked camera is asked for once", async () => {
    const {wire, notices} = await mountWithVideoCall({
        camera: new DOMException("no", "NotAllowedError"),
    });
    await advanceTime(1500);
    await waitFor(OFF);
    expect(notices).toHaveLength(1);
    expect(notices[0]).toMatch(/blocks the camera/);
    expect(wire.log).toEqual([]);
});

test("nobody on hold sees the user", async () => {
    const {wire, cameras} = await mountWithVideoCall();
    await advanceTime(1500);
    await waitFor(ON);
    await contains(`${MENU} button[title='Hold']`).click();
    await waitFor(OFF);
    expect(cameras[0].readyState).toBe("ended");
    expect(wire.log).toEqual(["video:start", "video:stop", "hold:true"]);
    expect(CAMERA).toHaveProperty("disabled", true);
});

test("the camera is off once the call has ended, also while it starts", async () => {
    const {wire, cameras, phone, transport} = await mountWithVideoCall();
    await advanceTime(1500);
    await waitFor(ON);
    wire.end();
    await gone(VIDEO);
    expect(cameras[0].readyState).toBe("ended");
    // The next one ends before the camera was due
    await phone.dial(false, false, 5, true);
    const next = withVideo(transport.calls[1]);
    next.open();
    await ready(phone);
    next.end();
    await gone(VIDEO);
    await advanceTime(5000);
    expect(next.log).toEqual([]);
    expect(cameras).toHaveLength(1);
});

test("the called user sees the caller, and turns their own camera on", async () => {
    const {phone, transport, cameras} = await mountVideo();
    onRpc("res.users", "voiceml_phone_identify", () => ({id: 5, name: "Ada"}));
    const wire = withVideo(transport.ring("client:odoo_test_1_5", {Video: "true"}));
    await waitFor(`${MENU} .o_voiceml_caller:contains(Video call)`);
    const stream = picture();
    wire.getRemoteStream = () => stream;
    await phone.answer();
    await waitFor(`${VIDEO}.o_voiceml_video_remote`);
    expect(document.querySelector(`${VIDEO} .o_voiceml_remote`).muted).toBe(true);
    await advanceTime(5000);
    expect(cameras).toHaveLength(0);
    await contains(CAMERA).click();
    await waitFor(ON);
    // The caller's camera goes off
    stream.getTracks()[0].stop();
    await advanceTime(500);
    await waitFor(`${VIDEO}:contains(Your colleague's camera is off)`);
});

test("no video button where the company, or the SDK, has no video", async () => {
    const {phone} = await mountVideo({video: false});
    expect(phone.canVideoCall(ADA)).toBe(false);
    phone.state.hasVideo = true;
    expect(phone.canVideoCall(ADA)).toBe(true);
    expect(phone.canVideoCall({...ADA, video: false})).toBe(false);
    expect(phone.canVideoCall({...ADA, status: "dnd"})).toBe(false);
    phone.state.practice = true;
    expect(phone.canVideoCall(ADA)).toBe(false);
});

test("a transport without video offers none", async () => {
    const {phone} = await mountVideo({capable: false});
    expect(phone.canVideoCall(ADA)).toBe(false);
});
