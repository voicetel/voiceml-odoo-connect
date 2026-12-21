// How long the tab with the phone may take to accept a request, and how much
// longer its answer is waited for. The tabs share one clock.
const ASK_WAIT = 3000;
const ANSWER_GRACE = 1000;

/**
 * One Odoo tab holds the browser phone: its SDK device and the audio. The
 * others show the call and send it commands. A Web Lock per user elects the
 * tab; a BroadcastChannel carries the call's state one way, and the commands
 * and requests the other. Where a browser has neither, every tab registers, as before.
 */
export class PhoneTabs {
    static supported() {
        return Boolean(
            globalThis.BroadcastChannel && globalThis.navigator?.locks?.request
        );
    }

    constructor(name, {onLeader, onFollower, onMessage, onAsk = () => false}) {
        this.name = name;
        this.id = `${Date.now()}-${Math.random()}`;
        this.onAsk = onAsk;
        // The tab whose phone this one shows, and what it was asked
        this.phone = null;
        this.asked = new Map();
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
        this.channel.onmessage = (ev) => !this.stopped && this.receive(ev.data);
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
        this.channel?.postMessage({...message, from: this.id});
    }

    receive(message) {
        if (message?.type === "ask") {
            this.answer(message);
        } else if (message?.type === "answer") {
            // Also when this tab got the phone meanwhile: the other one acted
            this.asked.get(message.id)?.(message.accepted === true);
        } else {
            if (message?.type === "state") {
                this.phone = message.from;
            }
            this.onMessage(message);
        }
    }

    /**
     * Ask the tab with the phone to do something, and learn whether it does.
     *
     * It answers at once, and refuses a request it reads too late. So when no
     * answer comes (the tab was closed, or lost the phone), nothing was done
     * and nothing will be: the asker is free to do it another way.
     *
     * @param {String} name
     * @param {Object} args
     * @returns {Promise<Boolean>}
     */
    ask(name, args) {
        if (!this.phone || this.stopped) {
            return Promise.resolve(false);
        }
        this.asks = (this.asks || 0) + 1;
        const id = `${this.id}:${this.asks}`;
        return new Promise((resolve) => {
            // The first of the answer and the end of the wait counts
            const settle = (accepted) => {
                this.asked.delete(id);
                resolve(accepted);
            };
            this.asked.set(id, settle);
            setTimeout(settle, ASK_WAIT + ANSWER_GRACE, false);
            const until = Date.now() + ASK_WAIT;
            this.post({type: "ask", id, to: this.phone, name, args, until});
        });
    }

    answer({id, to, name, args, until}) {
        // Only the tab that was asked: while the phone moves, two may hold it
        if (!this.leader || to !== this.id) {
            return;
        }
        const accepted = Date.now() <= until && this.onAsk(name, args) === true;
        this.post({type: "answer", id, accepted});
    }

    stop() {
        this.stopped = true;
        this.controller?.abort();
        this.release?.();
        this.channel?.close();
    }
}
