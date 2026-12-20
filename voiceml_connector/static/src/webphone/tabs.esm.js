/**
 * One Odoo tab holds the browser phone: its SDK device and the audio. The
 * others show the call and send it commands. A Web Lock per user elects the
 * tab; a BroadcastChannel carries the call's state one way and the commands
 * the other. Where a browser has neither, every tab registers, as before.
 */
export class PhoneTabs {
    static supported() {
        return Boolean(
            globalThis.BroadcastChannel && globalThis.navigator?.locks?.request
        );
    }

    constructor(name, {onLeader, onFollower, onMessage}) {
        this.name = name;
        this.onLeader = onLeader;
        this.onFollower = onFollower;
        this.onMessage = onMessage;
        this.leader = false;
        this.stopped = false;
    }

    start() {
        if (!PhoneTabs.supported()) {
            // Every tab is its own phone
            this.leader = true;
            this.onLeader();
            return;
        }
        this.channel = new BroadcastChannel(this.name);
        this.channel.onmessage = (ev) => !this.stopped && this.onMessage(ev.data);
        // The phone at once when no tab holds it; else follow, and queue
        this.request({ifAvailable: true}, () => {
            this.onFollower();
            this.wait();
        });
    }

    /** Queue for the lock; holding it makes this tab the phone. */
    wait() {
        this.controller = new AbortController();
        this.request({signal: this.controller.signal});
    }

    request(options, unavailable = null) {
        // Each request knows whether it is the one holding the lock: a queued
        // request aborted for a takeover is no loss of the phone
        const token = {};
        globalThis.navigator.locks
            .request(this.name, options, (lock) => {
                if (this.stopped) {
                    return;
                }
                if (!lock) {
                    unavailable?.();
                    return;
                }
                this.holding = token;
                this.leader = true;
                this.onLeader();
                // Held until this tab stops, or another takes the phone
                return new Promise((resolve) => {
                    this.release = resolve;
                });
            })
            .catch(() => {
                // Another tab took the phone: this one follows, and queues again
                if (this.stopped || this.holding !== token) {
                    return;
                }
                this.holding = null;
                this.leader = false;
                this.release = null;
                this.onFollower();
                this.wait();
            });
    }

    /** Take the phone from the tab that holds it. */
    takeOver() {
        if (this.leader || !this.channel) {
            return;
        }
        this.controller?.abort();
        this.request({steal: true});
    }

    post(message) {
        this.channel?.postMessage(message);
    }

    stop() {
        this.stopped = true;
        this.controller?.abort();
        this.release?.();
        this.channel?.close();
    }
}
