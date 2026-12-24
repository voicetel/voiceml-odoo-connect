import {Component, onWillStart, t, useProps} from "@odoo/owl";
import {callPhoneNumber, phoneCallHandlerRegistry} from "@web/core/phone/phone_call";
import {PhoneField} from "@web/views/fields/phone/phone_field";
import {_t} from "@web/core/l10n/translation";
import {patch} from "@web/core/utils/patch";
import {user} from "@web/core/user";

const isVoiceMLUser = () => user.hasGroup("voiceml_connector.group_voiceml_user");
// The records a call is placed from (voiceml.call._voiceml_origin_models)
const ORIGIN_MODELS = ["crm.lead", "res.partner"];
let calling = false;

/**
 * Odoo's own Call buttons, on phone fields and activities, call through
 * VoiceML for its users. The device's phone opens for anyone else, and for a
 * user who has neither a browser phone nor a VoiceML Phone yet.
 */
export const voicemlCallHandler = {
    async execute(env, {phoneNumber, resModel, resId}, {fallback}) {
        if (!(await isVoiceMLUser())) {
            return fallback();
        }
        if (calling) {
            return false;
        }
        calling = true;
        try {
            const request = {
                number: phoneNumber,
                // The record called from: the number is read in its country,
                // and a lead or contact whose number it is gets the call
                origin:
                    ORIGIN_MODELS.includes(resModel) && resId
                        ? [resModel, resId]
                        : false,
                handled: false,
            };
            env.bus.trigger("voiceml:dial", request);
            // The browser phone answers with a promise: it takes the call only
            // when the number can be dialed from it.
            if (await request.handled) {
                return true;
            }
            const phone = await env.services.voiceml_webphone.getRegistration();
            if (!phone?.token && !phone?.own_phone) {
                // VoiceML has no phone of this user to call from
                return fallback();
            }
            const result = await env.services.orm.call(
                "voiceml.call",
                "action_click_to_call",
                [phoneNumber, request.origin || false]
            );
            env.services.action.doAction(result);
            return true;
        } finally {
            calling = false;
        }
    },
};
phoneCallHandlerRegistry.add("voiceml", voicemlCallHandler);

/** A Call button where Odoo shows a number without one: lists, for example. */
export class VoiceMLCallButton extends Component {
    static template = "voiceml_connector.CallButton";

    props = useProps({
        number: t.string(),
        resModel: t.string(),
        resId: t.any().optional(),
    });

    setup() {
        this.title = _t("Call with the browser phone or your phone");
        onWillStart(async () => {
            this.allowed = await isVoiceMLUser();
        });
    }

    async onClick() {
        const {number, resModel, resId} = this.props;
        await callPhoneNumber(this.env, {phoneNumber: number, resModel, resId});
    }
}

patch(PhoneField, {
    components: {...PhoneField.components, VoiceMLCallButton},
});
