import {patchWithCleanup} from "@web/../tests/web_test_helpers";

/**
 * Web Locks for one test, for Odoo's test browser has none: exclusive locks,
 * with `ifAvailable`, `steal` and `signal`, as PhoneTabs asks for them.
 */
function patchLocks(moving) {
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
                    const stolen = lock.held;
                    const lost = () =>
                        stolen?.reject(new DOMException("stolen", "AbortError"));
                    if (moving) {
                        moving.lost = lost;
                    } else {
                        lost();
                    }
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

/** The locks of one test: a tab whose lock is stolen hears of it at once. */
export function mockLocks() {
    patchLocks(null);
}

/**
 * The same locks, where a tab hears in its own time that its lock was stolen:
 * only when the test calls `lost()` of what this returns, and until then two
 * tabs take themselves for the holder.
 */
export function mockMovingLocks() {
    const moving = {};
    patchLocks(moving);
    return moving;
}
