import {patchWithCleanup} from "@web/../tests/web_test_helpers";

/**
 * Web Locks for one test, for Odoo's test browser has none: exclusive locks,
 * with `ifAvailable`, `steal` and `signal`, as PhoneTabs asks for them.
 */
export function mockLocks() {
    const locks = new Map();
    const next = (name) => {
        const lock = locks.get(name);
        if (!lock.held && lock.queue.length) {
            lock.queue.shift()();
        }
    };
    patchWithCleanup(navigator.locks, {
        request(name, ...args) {
            const callback = args.find((arg) => typeof arg === "function");
            const options = args[0] === callback ? {} : args[0];
            const lock = locks.get(name) || {held: null, queue: []};
            locks.set(name, lock);
            return new Promise((resolve, reject) => {
                const grant = async () => {
                    const holder = {reject};
                    lock.held = holder;
                    try {
                        resolve(await callback({name, mode: "exclusive"}));
                    } catch (error) {
                        reject(error);
                    }
                    // A holder whose lock was stolen has nothing to release
                    if (lock.held === holder) {
                        lock.held = null;
                        next(name);
                    }
                };
                const start = () => Promise.resolve().then(grant);
                if (options.steal) {
                    lock.held?.reject(new DOMException("stolen", "AbortError"));
                    lock.held = {reject};
                    start();
                } else if (!lock.held && !lock.queue.length) {
                    lock.held = {reject};
                    start();
                } else if (options.ifAvailable) {
                    Promise.resolve(callback(null)).then(resolve, reject);
                } else {
                    lock.queue.push(grant);
                    options.signal?.addEventListener("abort", () => {
                        lock.queue = lock.queue.filter((item) => item !== grant);
                        reject(new DOMException("aborted", "AbortError"));
                    });
                }
            });
        },
    });
}
