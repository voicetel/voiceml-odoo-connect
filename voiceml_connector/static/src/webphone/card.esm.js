import {
    Component,
    onWillStart,
    onWillUnmount,
    onWillUpdateProps,
    proxy,
    t,
    useProps,
} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {deserializeDateTime} from "@web/core/l10n/dates";
import {OUTCOMES} from "./recent.esm";
import {useService} from "@web/core/utils/hooks";

// What a call logged by hand became (res.users.voiceml_phone_log_call)
export const LOGGED_RESULTS = [
    ["answered", _t("Answered")],
    ["no_answer", _t("No answer")],
    ["busy", _t("Busy")],
    ["voicemail", _t("Voicemail")],
];

/**
 * What Odoo knows of a number: its contact, the latest calls and texts with
 * it, and the business records of the contact that the user may read.
 */
export class NumberCard extends Component {
    static template = "voiceml_connector.NumberCard";
    props = useProps({
        number: t.string(),
        inCall: t.boolean().optional(),
        onClose: t.function(),
        onCall: t.function(),
        onText: t.function(),
    });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.results = LOGGED_RESULTS;
        this.state = proxy({
            loading: true,
            card: null,
            logOpen: false,
            log: {direction: "outbound", result: "answered", minutes: 0, note: ""},
        });
        this.loadSequence = 0;
        this.alive = true;
        onWillStart(() => this.load(this.props.number));
        onWillUpdateProps((next) => {
            if (next.number !== this.props.number) {
                this.load(next.number);
            }
        });
        onWillUnmount(() => {
            this.alive = false;
            this.loadSequence++;
        });
    }

    async load(number = this.props.number) {
        if (!this.alive) {
            return;
        }
        const sequence = ++this.loadSequence;
        const current = () =>
            this.alive &&
            sequence === this.loadSequence &&
            number === this.props.number;
        this.state.loading = true;
        try {
            const card = await this.orm.call("res.users", "voiceml_phone_card", [
                number,
            ]);
            if (!current()) {
                return;
            }
            this.state.card = card && {
                ...card,
                history: card.history.map((line) => ({
                    ...line,
                    key: `${line.kind}:${line.id}`,
                    outcomeLabel: OUTCOMES[line.outcome] || line.outcome || "",
                    when: deserializeDateTime(line.date).toLocaleString(
                        luxon.DateTime.DATETIME_SHORT
                    ),
                })),
            };
        } catch {
            if (!current()) {
                return;
            }
            this.state.card = null;
            this.notification.add(_t("Could not load the number card."), {
                type: "warning",
            });
        } finally {
            if (sequence === this.loadSequence) {
                this.state.loading = false;
            }
        }
    }

    get cardName() {
        return (this.state.card && this.state.card.name) || this.props.number;
    }

    /** A record opened from the card: its counts are read again once it closes. */
    open(action) {
        return this.action.doAction(action, {onClose: () => this.load()});
    }

    openContact() {
        return this.open({
            type: "ir.actions.act_window",
            res_model: "res.partner",
            res_id: this.state.card.partner_id,
            views: [[false, "form"]],
            target: "new",
        });
    }

    createContact() {
        return this.open({
            type: "ir.actions.act_window",
            res_model: "res.partner",
            views: [[false, "form"]],
            target: "new",
            context: {default_phone: this.props.number},
        });
    }

    email() {
        const id = this.state.card.partner_id;
        return this.open({
            type: "ir.actions.act_window",
            res_model: "mail.compose.message",
            views: [[false, "form"]],
            target: "new",
            context: {
                default_model: "res.partner",
                default_res_ids: [id],
                default_partner_ids: [id],
                default_composition_mode: "comment",
            },
        });
    }

    /** One record opens directly; several give a list. */
    openRelated(ev) {
        const related = this.state.card.related[Number(ev.currentTarget.dataset.index)];
        if (related.count === 1) {
            return this.open({
                type: "ir.actions.act_window",
                res_model: related.model,
                res_id: related.ids[0],
                views: [[false, "form"]],
                target: "current",
            });
        }
        return this.open({
            type: "ir.actions.act_window",
            name: related.label,
            res_model: related.model,
            domain: related.domain,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
        });
    }

    createRelated(ev) {
        const related = this.state.card.related[Number(ev.currentTarget.dataset.index)];
        return this.open({
            type: "ir.actions.act_window",
            res_model: related.model,
            views: [[false, "form"]],
            target: "new",
            context: {[`default_${related.field}`]: this.state.card.partner_id},
        });
    }

    toggleLog() {
        this.state.logOpen = !this.state.logOpen;
    }

    async saveLog() {
        const {direction, result, minutes, note} = this.state.log;
        await this.orm.call("res.users", "voiceml_phone_log_call", [
            this.props.number,
            direction,
            result,
            Math.max(0, Math.round(Number(minutes) || 0)),
            note,
        ]);
        this.notification.add(_t("The call is logged on the contact."));
        this.state.logOpen = false;
        this.state.log = {
            direction: "outbound",
            result: "answered",
            minutes: 0,
            note: "",
        };
        await this.load();
    }
}
