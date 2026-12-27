import {Component, onWillStart, proxy, t, useProps} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {deserializeDateTime} from "@web/core/l10n/dates";
import {useService} from "@web/core/utils/hooks";

// What became of a call, from the user's side (res.users.voiceml_phone_recent)
export const OUTCOMES = {
    answered: _t("Answered"),
    missed: _t("Missed"),
    voicemail: _t("Voicemail"),
    no_answer: _t("No answer"),
    busy: _t("Busy"),
    cancelled: _t("Cancelled"),
    failed: _t("Failed"),
    in_progress: _t("In progress"),
};
const UNANSWERED = new Set(["missed", "voicemail", "no_answer", "busy", "failed"]);

/**
 * The user's latest calls, newest first, under Today, Yesterday or the date.
 * Each line calls back, opens the call, or stars the number.
 */
export class RecentCalls extends Component {
    static template = "voiceml_connector.RecentCalls";
    props = useProps({
        favorites: t.array(),
        onCall: t.function(),
        onCallColleague: t.function(),
        onToggleFavorite: t.function(),
        onText: t.function().optional(),
        onCard: t.function().optional(),
    });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({loading: true, groups: []});
        onWillStart(() => this.load());
    }

    async load() {
        try {
            const lines = await this.orm.call("res.users", "voiceml_phone_recent", []);
            this.state.groups = this.group(lines);
        } catch {
            this.state.groups = [];
        } finally {
            this.state.loading = false;
        }
    }

    group(lines) {
        const today = luxon.DateTime.local().startOf("day");
        const groups = [];
        for (const line of lines) {
            const date = deserializeDateTime(line.date);
            const day = date.startOf("day");
            let label = day.toLocaleString(luxon.DateTime.DATE_MED);
            if (day.hasSame(today, "day")) {
                label = _t("Today");
            } else if (day.hasSame(today.minus({days: 1}), "day")) {
                label = _t("Yesterday");
            }
            if (groups.at(-1)?.label !== label) {
                groups.push({label, lines: []});
            }
            groups.at(-1).lines.push({
                ...line,
                time: date.toLocaleString(luxon.DateTime.TIME_SIMPLE),
                outcomeLabel: OUTCOMES[line.outcome] || line.outcome,
                key: line.colleague_id ? `user:${line.colleague_id}` : line.number,
                unanswered: UNANSWERED.has(line.outcome),
            });
        }
        return groups;
    }

    call(ev) {
        const {number, colleagueId} = ev.currentTarget.dataset;
        if (colleagueId) {
            this.props.onCallColleague(Number(colleagueId));
        } else {
            this.props.onCall(number);
        }
    }

    card(ev) {
        this.props.onCard?.(ev.currentTarget.dataset.number);
    }

    text(ev) {
        this.props.onText?.(ev.currentTarget.dataset.number);
    }

    /** The favourite's key: the number, or user:<id> for a colleague. */
    toggleFavorite(ev) {
        this.props.onToggleFavorite(ev.currentTarget.dataset.key);
    }

    open(ev) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "voiceml.call",
            res_id: Number(ev.currentTarget.dataset.id),
            views: [[false, "form"]],
            target: "current",
        });
    }
}
