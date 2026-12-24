import {SDK_URL, SDK_VERSION, phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";
import {
    afterEach,
    beforeEach,
    describe,
    expect,
    globals,
    test,
    waitFor,
} from "@odoo/hoot";
import {assets, loadJS} from "@web/core/assets";
import {contains, onRpc, patchWithCleanup} from "@web/../tests/web_test_helpers";
import {contractSDK, contractToken, realSDK} from "./rtc_transport.esm";
import {MENU} from "./rtc_panel.esm";
import {Webphone} from "@voiceml_connector/webphone/webphone.esm";
import {defineMailModels} from "@mail/../tests/mail_test_helpers";
import {mockLocks} from "./locks.esm";
import {mountWithCleanup} from "@web/../tests/_framework/component_test_helpers";

describe.current.tags("desktop");
defineMailModels();

const RETRY_URL = `${SDK_URL}&retry=1`;
let bundled = null;

// The bundle declares `var VoiceML`, which cannot be deleted once it has run:
// every test starts with the bundle run and its global emptied, and puts the
// namespace back. An earlier test file may have run the bundle: Odoo then
// knows its URL while the runner has emptied the global, so the namespace
// comes from the page.
beforeEach(async () => {
    bundled = await realSDK();
    globalThis.VoiceML = undefined;
});

afterEach(() => {
    globalThis.VoiceML = bundled;
});

// Builds an isolated loadVoiceML closure with an empty load cache by running
// the module factory again; phoneSDKs keeps its original "voiceml" registration.
function newLoader() {
    const loader = globalThis.odoo.loader;
    const {fn} = loader.factories.get("@voiceml_connector/webphone/sdk.esm");
    const registered = phoneSDKs.get("voiceml");
    phoneSDKs.remove("voiceml");
    try {
        return fn((dep) => loader.modules.get(dep)).loadVoiceML;
    } finally {
        phoneSDKs.add("voiceml", registered, {force: true});
    }
}

function fakeNamespace() {
    return {Device: class Device {}};
}

// Replaces assets.loadJS for one test and returns the requested URLs.
function mockLoadJS(implementation) {
    const urls = [];
    patchWithCleanup(assets, {
        loadJS(url) {
            urls.push(url);
            return implementation(url, urls.length);
        },
    });
    return urls;
}

test("the SDK URL is versioned to bypass the static cache", () => {
    expect(SDK_VERSION).toMatch(/^\d+\.\d+\.\d+$/);
    expect(SDK_URL).toBe(
        `/voiceml_connector/static/lib/voiceml-rtc/voiceml-rtc.min.js?v=${SDK_VERSION}`
    );
});

test("the loader requests the SDK URL carrying the bundled VERSION", async () => {
    const response = await globals.fetch(
        "/voiceml_connector/static/lib/voiceml-rtc/VERSION"
    );
    const version = (await response.text()).trim();
    expect(response.ok).toBe(true);
    expect(SDK_VERSION).toBe(version);
    const sdk = fakeNamespace();
    const urls = mockLoadJS(() => {
        globalThis.VoiceML = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([
        `/voiceml_connector/static/lib/voiceml-rtc/voiceml-rtc.min.js?v=${version}`,
    ]);
});

test("a valid pre-existing VoiceML namespace is used without downloading", async () => {
    const sdk = fakeNamespace();
    globalThis.VoiceML = sdk;
    const urls = mockLoadJS(() => {
        throw new Error("loadJS should not run for an existing SDK");
    });
    const load = newLoader();
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([]);
});

test("a failed download rejects and a retry loads the SDK", async () => {
    const sdk = fakeNamespace();
    const urls = mockLoadJS((url, attempt) => {
        if (attempt === 1) {
            return Promise.reject(new Error("connection lost"));
        }
        globalThis.VoiceML = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    await expect(load()).rejects.toThrow(/connection lost/);
    expect(urls).toEqual([SDK_URL]);
    // Odoo forgets a failed download itself: the same URL is asked for again.
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL, SDK_URL]);
});

test("a script that leaves VoiceML undefined is rejected and not cached", async () => {
    const sdk = fakeNamespace();
    const urls = mockLoadJS((url, attempt) => {
        if (attempt === 2) {
            globalThis.VoiceML = sdk;
        }
        return Promise.resolve();
    });
    const load = newLoader();
    await expect(load()).rejects.toThrow(/VoiceML/);
    expect(urls).toEqual([SDK_URL]);
    // The undefined result was not cached, so the retry can recover.
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL, RETRY_URL]);
    expect(await load()).toBe(sdk);
    expect(urls).toHaveLength(2);
});

test("a script leaving an invalid VoiceML.Device is rejected and recovers", async () => {
    const sdk = fakeNamespace();
    const urls = mockLoadJS((url, attempt) => {
        globalThis.VoiceML = attempt < 3 ? {Device: "not a function"} : sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    await expect(load()).rejects.toThrow(/VoiceML/);
    await expect(load()).rejects.toThrow(/VoiceML/);
    expect(await load()).toBe(sdk);
    // Every retry has a URL of its own
    expect(urls).toEqual([SDK_URL, RETRY_URL, `${SDK_URL}&retry=2`]);
});

test("an incomplete pre-existing VoiceML is replaced by loading the SDK", async () => {
    const incomplete = {Device: "incomplete", marker: true};
    const sdk = fakeNamespace();
    globalThis.VoiceML = incomplete;
    const urls = mockLoadJS(() => {
        globalThis.VoiceML = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    const loaded = await load();
    expect(urls).toEqual([SDK_URL]);
    expect(loaded).toBe(sdk);
    expect(loaded).not.toBe(incomplete);
});

test("an incompatible pre-existing VoiceML.Device is rejected and recovers", async () => {
    globalThis.VoiceML = {Device: "not a function"};
    const sdk = fakeNamespace();
    const urls = mockLoadJS(() => Promise.resolve());
    const load = newLoader();
    // The script left the incompatible namespace in place: it is never returned.
    await expect(load()).rejects.toThrow(/VoiceML/);
    expect(urls).toEqual([SDK_URL]);
    // Once a valid global is present, a later call uses it without another load.
    globalThis.VoiceML = sdk;
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL]);
});

test("concurrent calls share a single SDK download", async () => {
    const sdk = fakeNamespace();
    let finish = null;
    const urls = mockLoadJS(
        () =>
            new Promise((resolve) => {
                finish = () => {
                    globalThis.VoiceML = sdk;
                    resolve();
                };
            })
    );
    const load = newLoader();
    const calls = [load(), load(), load()];
    // All three callers arrived while the one download was still pending.
    expect(urls).toEqual([SDK_URL]);
    finish();
    expect(await Promise.all(calls)).toEqual([sdk, sdk, sdk]);
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL]);
});

test("a script Odoo has already run is downloaded again for a retry", async () => {
    // Now or earlier on this page, the bundle has run: Odoo remembers the URL
    // of a script and does not run it twice.
    await loadJS(SDK_URL);
    // As if that script had run without leaving a usable SDK
    globalThis.VoiceML = undefined;
    const load = newLoader();
    await expect(load()).rejects.toThrow(/VoiceML/);
    expect(globalThis.VoiceML).toBe(undefined);
    const VoiceML = await load();
    expect(globalThis.VoiceML).toBe(VoiceML);
    expect(VoiceML).not.toBe(bundled);
    expect(typeof VoiceML.Device).toBe("function");
    expect(VoiceML.VERSION).toBe(SDK_VERSION);
});

test("a phone whose SDK did not load registers on Reconnect", async () => {
    mockLocks();
    // The real SDK over the offline transport, which puts the global back
    const sdk = await contractSDK();
    globalThis.VoiceML = undefined;
    const urls = mockLoadJS((url, attempt) => {
        if (attempt === 2) {
            globalThis.VoiceML = {...sdk.VoiceML, Device: sdk.Device};
        }
        return Promise.resolve();
    });
    const load = newLoader();
    const getSDK = phoneSDKs.get.bind(phoneSDKs);
    patchWithCleanup(phoneSDKs, {
        get: (key, ...rest) => (key === "voiceml" ? load : getSDK(key, ...rest)),
    });
    onRpc("res.users", "voiceml_phone_registration", () => ({
        sdk: "voiceml",
        token: contractToken(),
        held: false,
    }));
    onRpc("res.users", "voiceml_phone_unread", () => 0);
    onRpc("res.users", "voiceml_phone_queues", () => []);
    const phone = await mountWithCleanup(Webphone);
    await contains(`${MENU} > button`).click();
    await waitFor(`${MENU} .o_voiceml_status_dot.failed`);
    expect(urls).toEqual([SDK_URL]);
    phone.reconnect();
    await waitFor(`${MENU} .o_voiceml_status_dot.registered`);
    expect(urls).toEqual([SDK_URL, RETRY_URL]);
});
