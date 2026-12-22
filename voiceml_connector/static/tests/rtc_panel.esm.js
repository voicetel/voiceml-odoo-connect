import {contains, onRpc} from "@web/../tests/web_test_helpers";
import {contractSDK, contractToken} from "./rtc_transport.esm";
import {expect, waitFor} from "@odoo/hoot";
import {mockLocks} from "./locks.esm";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";
import {phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";

/** The panel on the real, bundled SDK over the offline transport. */

export const MENU = ".o_voiceml_webphone";
export const NUMBER = "+16313530000";
export const CALLER = "+12165285911";

/** Waits for a change that has no selector to wait for. */
export async function until(condition) {
    for (let attempt = 0; attempt < 100 && !condition(); attempt++) {
        await new Promise((resolve) => setTimeout(resolve, 20));
    }
    expect(condition()).toBe(true);
}

/** Nothing in the page matches the selector, once the panel has rendered. */
export async function gone(selector) {
    await until(() => !document.querySelector(selector));
}

/** The call on screen can be controlled, and its buttons show it. */
export async function ready(phone) {
    await until(() => {
        const hold = document.querySelector(`${MENU} button[title='Hold']`);
        return phone.canControl && hold && !hold.disabled;
    });
}

/** The panel, open and registered through the SDK. */
export async function mountPanel({capabilities, registration = {}} = {}) {
    mockLocks();
    const sdk = await contractSDK(capabilities);
    phoneSDKs.add("contract", async () => ({...sdk.VoiceML, Device: sdk.Device}), {
        force: true,
    });
    onRpc("res.users", "voiceml_phone_registration", () => ({
        sdk: "contract",
        token: contractToken(),
        held: false,
        ...registration,
    }));
    onRpc("res.users", "voiceml_dial_number", ({args}) => args[0]);
    onRpc("res.users", "voiceml_phone_unread", () => 0);
    onRpc("res.users", "voiceml_phone_queues", () => []);
    onRpc("voiceml.call", "action_browser_call", ({args}) => ({
        ticket: "t".repeat(32),
        to: args[0] || "Ada",
        colleague_id: args[2] || false,
    }));
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    const notices = [];
    const {notification} = phone;
    phone.notification = {
        add: (message, options) => {
            notices.push(String(message));
            return notification.add(message, options);
        },
    };
    return {...sdk, phone, transport: sdk.transports[0], notices};
}

/** The panel with one outgoing call the other party answered. */
export async function mountWithCall(options) {
    const panel = await mountPanel(options);
    const {phone, transport} = panel;
    await phone.dial(NUMBER);
    const first = {call: phone.session, wire: transport.calls[0]};
    first.wire.open();
    await ready(phone);
    return {...panel, first};
}
