import {SDK_URL, SDK_VERSION, loadTwilio} from "@voiceml_twilio_phone/sdk.esm";
import {afterEach, beforeEach, describe, expect, globals, test} from "@odoo/hoot";
import {assets, loadJS} from "@web/core/assets";
import {patchWithCleanup} from "@web/../tests/web_test_helpers";
import {phoneSDKs} from "@voiceml_connector/webphone/sdk.esm";

describe.current.tags("desktop");

// A retry after a script that left no usable SDK has a URL of its own.
const RETRY_URL = `${SDK_URL}&retry=1`;
let twilioDescriptor = null;

beforeEach(() => {
    twilioDescriptor = Object.getOwnPropertyDescriptor(globalThis, "Twilio");
    delete globalThis.Twilio;
});

afterEach(() => {
    if (twilioDescriptor) {
        Object.defineProperty(globalThis, "Twilio", twilioDescriptor);
    } else {
        delete globalThis.Twilio;
    }
});

// Builds an isolated loadTwilio closure with an empty load cache by running the
// module factory again; phoneSDKs keeps its original "twilio" registration.
function newLoader() {
    const loader = globalThis.odoo.loader;
    const {fn} = loader.factories.get("@voiceml_twilio_phone/sdk.esm");
    const registered = phoneSDKs.get("twilio");
    phoneSDKs.remove("twilio");
    try {
        return fn((dep) => loader.modules.get(dep)).loadTwilio;
    } finally {
        phoneSDKs.add("twilio", registered, {force: true});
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

function deferredGate() {
    const box = {};
    box.promise = new Promise((resolve, reject) => {
        box.resolve = resolve;
        box.reject = reject;
    });
    return box;
}

test("the SDK URL is versioned to bypass the static cache", () => {
    expect(SDK_VERSION).toMatch(/^\d+\.\d+\.\d+$/);
    expect(SDK_URL).toBe(
        `/voiceml_twilio_phone/static/lib/twilio-voice/twilio.min.js?v=${SDK_VERSION}`
    );
});

test("the loader requests the SDK URL carrying the bundled VERSION", async () => {
    const response = await globals.fetch(
        "/voiceml_twilio_phone/static/lib/twilio-voice/VERSION"
    );
    const version = (await response.text()).trim();
    expect(response.ok).toBe(true);
    expect(SDK_VERSION).toBe(version);
    const sdk = fakeNamespace();
    const urls = mockLoadJS(() => {
        globalThis.Twilio = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([
        `/voiceml_twilio_phone/static/lib/twilio-voice/twilio.min.js?v=${version}`,
    ]);
});

test("a Twilio company's phone loads the bundled Voice SDK", async () => {
    expect(phoneSDKs.get("twilio")).toBe(loadTwilio);
    const Twilio = await loadTwilio();
    expect(globalThis.Twilio).toBe(Twilio);
    expect(typeof Twilio.Device).toBe("function");
    // The API the phone drives
    for (const method of ["register", "connect", "updateToken", "destroy", "on"]) {
        expect(typeof Twilio.Device.prototype[method]).toBe("function");
    }
});

test("the bundled Twilio SDK's SoundName values all have local sounds", async () => {
    const Twilio = await loadTwilio();
    const names = Object.values(Twilio.Device.SoundName);
    expect(names.length).toBeGreaterThan(0);
    for (const name of names) {
        const file =
            name === "dtmfs"
                ? "dtmf-star.mp3"
                : name === "dtmfh"
                  ? "dtmf-hash.mp3"
                  : name.startsWith("dtmf")
                    ? `dtmf-${name.slice(4)}.mp3`
                    : `${name}.mp3`;
        const response = await globals.fetch(
            `/voiceml_twilio_phone/static/lib/twilio-voice/sounds/${file}`
        );
        expect(response.ok).toBe(true);
    }
});

test("a valid pre-existing Twilio namespace is used without downloading", async () => {
    const sdk = fakeNamespace();
    globalThis.Twilio = sdk;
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
        globalThis.Twilio = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    await expect(load()).rejects.toThrow(/connection lost/);
    expect(urls).toEqual([SDK_URL]);
    // A failed download is not cached: the next call tries downloading again.
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL, SDK_URL]);
});

test("a script that leaves Twilio undefined is rejected and not cached", async () => {
    const sdk = fakeNamespace();
    const urls = mockLoadJS((url, attempt) => {
        if (attempt === 2) {
            globalThis.Twilio = sdk;
        }
        return Promise.resolve();
    });
    const load = newLoader();
    await expect(load()).rejects.toThrow(/Twilio/);
    expect(globalThis.Twilio).toBe(undefined);
    expect(urls).toEqual([SDK_URL]);
    // The undefined result was not cached, so the retry can recover.
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL, RETRY_URL]);
});

test("a script leaving an invalid Twilio.Device is rejected and recovers", async () => {
    const sdk = fakeNamespace();
    const urls = mockLoadJS((url, attempt) => {
        globalThis.Twilio = attempt === 1 ? {Device: "not a function"} : sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    await expect(load()).rejects.toThrow(/Twilio/);
    expect(urls).toEqual([SDK_URL]);
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL, RETRY_URL]);
});

test("an incomplete pre-existing Twilio is replaced by loading the SDK", async () => {
    const incomplete = {Device: "incomplete", marker: true};
    const sdk = fakeNamespace();
    globalThis.Twilio = incomplete;
    const urls = mockLoadJS(() => {
        globalThis.Twilio = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    const loaded = await load();
    expect(urls).toEqual([SDK_URL]);
    expect(loaded).toBe(sdk);
    expect(loaded).not.toBe(incomplete);
});

test("an incompatible pre-existing Twilio.Device is rejected and recovers", async () => {
    globalThis.Twilio = {Device: "not a function"};
    const sdk = fakeNamespace();
    const urls = mockLoadJS(() => Promise.resolve());
    const load = newLoader();
    // The incompatible pre-existing namespace is discarded, never returned.
    await expect(load()).rejects.toThrow(/Twilio/);
    expect(urls).toEqual([SDK_URL]);
    // Once a valid global is present, a later call uses it without another load.
    globalThis.Twilio = sdk;
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL]);
});

test("concurrent calls share a single SDK download", async () => {
    const gate = deferredGate();
    const sdk = fakeNamespace();
    const urls = mockLoadJS(() => {
        return gate.promise.then(() => {
            globalThis.Twilio = sdk;
        });
    });
    const load = newLoader();
    const first = load();
    const second = load();
    const third = load();
    // All three callers arrived while the one download was still pending.
    expect(urls).toEqual([SDK_URL]);
    gate.resolve();
    const loaded = await Promise.all([first, second, third]);
    expect(loaded[0]).toBe(sdk);
    expect(loaded[1]).toBe(sdk);
    expect(loaded[2]).toBe(sdk);
    expect(urls).toEqual([SDK_URL]);
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL]);
});

test("concurrent callers of a failed download all reject and a retry recovers", async () => {
    const gate = deferredGate();
    const failure = new Error("network unreachable");
    const sdk = fakeNamespace();
    const urls = mockLoadJS((url, attempt) => {
        if (attempt === 1) {
            return gate.promise;
        }
        globalThis.Twilio = sdk;
        return Promise.resolve();
    });
    const load = newLoader();
    const first = load();
    const second = load();
    expect(urls).toEqual([SDK_URL]);
    const errors = Promise.all([first.catch((e) => e), second.catch((e) => e)]);
    gate.reject(failure);
    expect(await errors).toEqual([failure, failure]);
    expect(await load()).toBe(sdk);
    expect(urls).toEqual([SDK_URL, SDK_URL]);
});

// Last: Odoo keeps the URL of the bundle as run for the rest of the page.
test("a script Odoo has already run is downloaded again for a retry", async () => {
    // Now or earlier on this page, the bundle has run: Odoo remembers the URL
    // of a script and does not run it twice.
    await loadJS(SDK_URL);
    // As if that script had run without leaving a usable SDK
    delete globalThis.Twilio;
    const load = newLoader();
    await expect(load()).rejects.toThrow(/Twilio/);
    expect(globalThis.Twilio).toBe(undefined);
    const Twilio = await load();
    expect(globalThis.Twilio).toBe(Twilio);
    expect(typeof Twilio.Device).toBe("function");
    expect(Twilio.Device.version).toBe(SDK_VERSION);
});
