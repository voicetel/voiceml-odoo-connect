import {Component, onWillStart, proxy, t, useProps} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {useService} from "@web/core/utils/hooks";

const FILTERS = [
    ["overdue", _t("Overdue")],
    ["today", _t("Today")],
    ["planned", _t("Upcoming")],
];

/**
 * The user's own call activities: call from one, reschedule it, or mark it
 * done with what came of the call.
 */
export class CallActivities extends Component {
    static template = "voiceml_connector.CallActivities";
    props = useProps({onCall: t.function()});

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.filters = FILTERS;
        this.state = proxy({
            loading: true,
            activities: [],
            filter: "today",
            // The activity being completed or rescheduled, and its form
            doneId: false,
            result: "",
            addSummary: false,
            followUp: false,
            rescheduleId: false,
            date: "",
        });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            this.state.activities = await this.orm.call(
                "res.users",
                "voiceml_phone_activities",
                []
            );
        } catch {
            this.state.activities = [];
        } finally {
            this.state.loading = false;
        }
    }

    get shown() {
        return this.state.activities.filter((line) => line.state === this.state.filter);
    }

    count(filter) {
        return this.state.activities.filter((line) => line.state === filter).length;
    }

    setFilter(ev) {
        this.state.filter = ev.currentTarget.dataset.filter;
    }

    line(ev) {
        const id = Number(ev.currentTarget.dataset.id);
        return this.state.activities.find((activity) => activity.id === id);
    }

    call(ev) {
        const activity = this.line(ev);
        this.props.onCall(activity.number, activity.res_model, activity.res_id);
    }

    openRecord(ev) {
        const activity = this.line(ev);
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: activity.res_model,
            res_id: activity.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    startDone(ev) {
        Object.assign(this.state, {
            doneId: this.line(ev).id,
            result: "",
            addSummary: false,
            followUp: false,
            rescheduleId: false,
        });
    }

    startReschedule(ev) {
        const activity = this.line(ev);
        Object.assign(this.state, {
            rescheduleId: activity.id,
            date: activity.date,
            doneId: false,
        });
    }

    cancel() {
        this.state.doneId = false;
        this.state.rescheduleId = false;
    }

    async done() {
        await this.orm.call("res.users", "voiceml_phone_activity_done", [
            this.state.doneId,
            this.state.result,
            this.state.addSummary,
            this.state.followUp,
        ]);
        this.state.doneId = false;
        await this.load();
    }

    async reschedule() {
        await this.orm.call("res.users", "voiceml_phone_activity_reschedule", [
            this.state.rescheduleId,
            this.state.date,
        ]);
        this.state.rescheduleId = false;
        await this.load();
    }
}
