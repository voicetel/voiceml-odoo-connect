from odoo import fields, models

from odoo.addons.voiceml_connector.controllers.main import VoiceMLWebhooks
from odoo.addons.voiceml_connector.tools.markup import E, response


class ResUsers(models.Model):
    _inherit = "res.users"

    voiceml_ring_browser = fields.Boolean(
        "Ring Twilio Browser",
        company_dependent=True,
        help="Ring the browser alongside your phone for direct calls in this company.",
    )

    def _twilio_inbound_client(self, company):
        self.ensure_one()
        if (
            self.active
            and not self.share
            and company in self.company_ids
            and self.with_company(company).voiceml_ring_browser
            and self.with_user(self).has_group("voiceml_connector.group_voiceml_user")
            and company.voiceml_provider == "twilio"
            and company.voiceml_twilio_phone_enabled
            and company._twilio_phone_configured()
        ):
            return self._voiceml_twilio_identity(company)
        return False


class InboundWebhooks(VoiceMLWebhooks):
    def _dial_user(self, env, company, user, record=False, number=None):
        user = user.sudo()
        identity = user._twilio_inbound_client(company.sudo())
        if not identity:
            return super()._dial_user(env, company, user, record=record, number=number)
        if number and not number._voiceml_open():
            return self._voiceml_closed(env, company, user, number)

        signed = company._voiceml_signed_url
        screen = (
            signed(f"/voiceml/webhook/screen/{user.id}")
            if user.voiceml_screen
            else None
        )
        dial = E(
            "Dial",
            E("Client", identity, url=screen),
            timeout=user.voiceml_ring_timeout,
            action=signed(f"/voiceml/webhook/dial/{user.id}"),
            record="record-from-answer" if record else None,
            recordingStatusCallback=signed("/voiceml/webhook/recording")
            if record
            else None,
        )
        if user.voiceml_phone:
            dial.append(E("Number", user.voiceml_phone, url=screen))
        return response(dial)
