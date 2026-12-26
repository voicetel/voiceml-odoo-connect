import {
    CALLER,
    MENU,
    NUMBER,
    mountPanel,
    mountWithCall,
    ready,
    until,
} from "./rtc_panel.esm";
import {contains, patchWithCleanup} from "@web/../tests/web_test_helpers";
import {describe, expect, test} from "@odoo/hoot";
import {destroyApp} from "@web/../tests/_framework/app_test_helpers";
import {browser} from "@web/core/browser/browser";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";

// The browser's Media Session keys, on the real SDK.
describe.current.tags("desktop");
defineMailModels();

const button = (title) => `${MENU} button[title='${title}']`;

/** A Media Session that keeps the page's handlers, and refuses some keys. */
function mockSession({refused = []} = {}) {
    const session = {
        keys: {},
        active: [],
        setActionHandler(action, handler) {
            if (refused.includes(action)) {
                throw new TypeError(action);
            }
            if (handler) {
                session.keys[action] = handler;
            } else {
                delete session.keys[action];
            }
        },
        async setMicrophoneActive(active) {
            session.active.push(active);
        },
    };
    patchWithCleanup(browser.navigator, {mediaSession: session});
    return session;
}

test("the keys mute and hang up the call on screen, and go with it", async () => {
    const session = mockSession();
    const {phone, first} = await mountWithCall();
    await until(() => Boolean(session.keys.hangup));
    session.keys.togglemicrophone();
    await until(() => phone.state.muted);
    expect(first.wire.muted).toBe(true);
    expect(session.active.at(-1)).toBe(false);
    // The panel's button and the key share one state
    await contains(button("Mute")).click();
    expect(first.wire.muted).toBe(false);
    session.keys.togglemicrophone();
    await until(() => phone.state.muted);
    const {hangup, togglemicrophone} = session.keys;
    hangup();
    await until(() => !phone.session && !session.keys.hangup);
    expect(first.wire.log.at(-1)).toBe("disconnect");
    expect(session.keys).toEqual({});
    // A key the system delivers late finds no call
    const log = [...first.wire.log];
    hangup();
    togglemicrophone();
    expect(first.wire.log).toEqual(log);
});

test("no keys are taken before a call is answered", async () => {
    const session = mockSession();
    const {phone, transport} = await mountPanel();
    await phone.dial(NUMBER);
    expect(session.keys).toEqual({});
    transport.calls[0].open();
    await until(() => Boolean(session.keys.hangup));
});

test("after a switch the keys act on the line on screen", async () => {
    const session = mockSession();
    const {phone, transport, first} = await mountWithCall();
    await contains(button("Mute")).click();
    transport.ring(CALLER);
    await contains(button("Hold this call and answer the other")).click();
    await until(() => phone.session !== first.call);
    await ready(phone);
    expect(phone.state.muted).toBe(false);
    session.keys.togglemicrophone();
    await until(() => phone.state.muted);
    expect(transport.calls[1].muted).toBe(true);
    session.keys.togglemicrophone();
    await until(() => !phone.state.muted);
    expect(transport.calls[1].muted).toBe(false);
    // The first line is still muted, as the user left it
    expect(first.wire.muted).toBe(true);
});

test("a browser that refuses a key keeps the other, and the buttons", async () => {
    const session = mockSession({refused: ["togglemicrophone"]});
    const {phone, first} = await mountWithCall();
    await until(() => Boolean(session.keys.hangup));
    expect(session.keys.togglemicrophone).toBe(undefined);
    await contains(button("Mute")).click();
    expect(first.wire.muted).toBe(true);
    expect(phone.state.muted).toBe(true);
});

test("closing the panel's page lets the keys go", async () => {
    const session = mockSession();
    await mountWithCall();
    await until(() => Boolean(session.keys.hangup));
    destroyApp();
    expect(session.keys).toEqual({});
});
