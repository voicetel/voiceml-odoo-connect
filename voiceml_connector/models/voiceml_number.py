import re

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import plaintext2html

from ..tools import client

E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")
PHONE_SID = re.compile(r"^PN[0-9A-Za-z]{32}$")
MESSAGE_SID = re.compile(r"^(SM|MM)[0-9A-Za-z]{32}$")
DESTINATIONS = ("user_id", "app_id", "agent_id")


class VoiceMLNumber(models.Model):
    _name = "voiceml.number"
    _description = "VoiceML Phone Number"
    _inherit = ["voiceml.target.mixin"]
    _order = "phone"
    _rec_name = "phone"

    phone = fields.Char("Number", required=True, readonly=True)
    sid = fields.Char("SID", required=True, readonly=True, index=True)
    friendly_name = fields.Char(readonly=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    ignored = fields.Boolean(help="Leave this number's configuration alone.")
    user_id = fields.Many2one("res.users", "Ring User", domain=[("share", "=", False)])
    app_id = fields.Many2one("voiceml.app", check_company=True)
    agent_id = fields.Many2one("voiceml.agent", check_company=True)
    record_calls = fields.Boolean(
        "Record User Calls",
        help="Record calls routed to a user, from when the user answers.",
    )

    _sid_uniq = models.Constraint("UNIQUE (sid)", "This number is already synced.")

    @api.constrains("phone", "sid")
    def _check_identity(self):
        for number in self:
            if not E164.match(number.phone) or not PHONE_SID.match(number.sid):
                raise ValidationError(self.env._("Invalid phone number or SID."))

    @api.constrains(*DESTINATIONS)
    def _check_destination(self):
        for number in self:
            if sum(bool(number[name]) for name in DESTINATIONS) > 1:
                raise ValidationError(
                    self.env._("Route a number to one destination only.")
                )
            if number.agent_id and number.agent_id.company_id != number.company_id:
                raise ValidationError(
                    self.env._("The agent must belong to the number's company.")
                )
            if number.user_id and number.company_id not in number.user_id.company_ids:
                raise ValidationError(
                    self.env._("The user must belong to the number's company.")
                )

    def write(self, vals):
        result = super().write(vals)
        watched = {*DESTINATIONS, "ignored"}
        if not self.env.context.get("voiceml_sync") and watched & set(vals):
            self.filtered(lambda n: not n.ignored)._voiceml_push()
        return result

    def _voiceml_push(self):
        for company, numbers in self.grouped("company_id").items():
            urls = {
                key: company._voiceml_signed_url(f"/voiceml/webhook/{path}")
                for key, path in (
                    ("voice_url", "number"),
                    ("status_callback", "call-status"),
                    ("sms_url", "sms"),
                )
            }
            if not all(urls.values()):
                raise UserError(
                    self.env._("Odoo's base URL must use https for VoiceML.")
                )
            with client.client(company) as sdk:
                for number in numbers:
                    sdk.incoming_phone_numbers.update(
                        number.sid,
                        voice_method="POST",
                        status_callback_method="POST",
                        sms_method="POST",
                        **urls,
                    )

    @api.model
    def _voiceml_receive_sms(self, company, params):
        sid, sender = params.get("MessageSid", ""), params.get("From", "")
        if not MESSAGE_SID.match(sid) or not E164.match(sender):
            return
        # the webhook user may not read or post on the target records; the
        # target is chosen below from data this method validates itself
        env = self.sudo().env
        message_id = f"<voiceml-{sid}@{company.id}>"
        if env["mail.message"].search_count([("message_id", "=", message_id)], limit=1):
            return
        partner = env["voiceml.call"]._voiceml_partner(sender)
        target = self._voiceml_sms_target(
            env, company, sender, params.get("To", ""), partner
        )
        if not target:
            target = partner or env["res.partner"].create(
                {"name": sender, "phone": sender}
            )
            partner = target
        count = params.get("NumMedia", "0")
        links = [
            params.get(f"MediaUrl{i}", "")
            for i in range(min(int(count), 10) if count.isdigit() else 0)
        ]
        body = plaintext2html(params.get("Body", ""))
        for link in links:
            if link.startswith("https://") and " " not in link:
                body += Markup('<p><a href="%s" target="_blank">%s</a></p>') % (
                    link,
                    link,
                )
        target.message_post(
            body=body,
            message_type="sms",
            subtype_xmlid="mail.mt_comment",
            author_id=partner.id or False,
            message_id=message_id,
        )

    @api.model
    def _voiceml_sms_target(self, env, company, sender, line, partner):
        notification = env["mail.notification"].search(
            [
                ("notification_type", "=", "sms"),
                ("sms_number", "=", sender),
                ("mail_message_id.record_company_id", "=", company.id),
            ],
            order="id desc",
            limit=1,
        )
        message = notification.mail_message_id
        if message.model and message.res_id and message.model in env:
            record = env[message.model].browse(message.res_id).exists()
            if record and "message_post" in dir(record):
                return record
        number = env["voiceml.number"].search_fetch(
            [("phone", "=", line), ("company_id", "=", company.id)],
            ["target_model_id", "target_defaults"],
            limit=1,
        )
        if number.target_model_id:
            model = env[number.target_model_id.model]
            values = number._voiceml_target_defaults()
            if "company_id" in model._fields:
                values["company_id"] = company.id
            link = number._voiceml_partner_link(model._fields)
            if partner and link:
                values.setdefault(link, partner.id)
            if "name" in model._fields and "name" not in values:
                values["name"] = env._("SMS from %s", sender)
            return model.create(values)
        return None
