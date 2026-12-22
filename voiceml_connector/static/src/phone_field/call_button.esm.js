import {Component, onWillStart} from "@odoo/owl";
import {PhoneField} from "@web/views/fields/phone/phone_field";
import {_t} from "@web/core/l10n/translation";
import {patch} from "@web/core/utils/patch";
import {useService} from "@web/core/utils/hooks";
import {user} from "@web/core/user";

export class VoiceMLCallButton extends Component {
    static template = "voiceml_connector.CallButton";
    static props = ["*"];
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.title = _t("Call with the browser phone or your phone");
        onWillStart(async () => {
            this.allowed = await user.hasGroup("voiceml_connector.group_voiceml_user");
        });
    }
    async onClick() {
        if (this.calling) {
            return;
        }
        this.calling = true;
        try {
            const number = this.props.record.data[this.props.name];
            const record = this.props.record;
            const request = {
                number,
                leadId: record.resModel === "crm.lead" ? record.resId : false,
                handled: false,
            };
            this.env.bus.trigger("voiceml:dial", request);
            // The browser phone answers with a promise: it takes the call only
            // when the number can be dialed from it.
            if (await request.handled) {
                return;
            }
            const result = await this.orm.call("voiceml.call", "action_click_to_call", [
                number,
                request.leadId || false,
            ]);
            this.action.doAction(result);
        } finally {
            this.calling = false;
        }
    }
}

patch(PhoneField, {
    components: {...PhoneField.components, VoiceMLCallButton},
});
