from odoo import api, fields, models
from odoo.exceptions import AccessError

# Stored on mail.message for the browser phone's conversations. Written only by
# server code through sudo() from validated SMS rows or inbound webhooks.
SMS_METADATA_FIELDS = ("voiceml_sms_number", "voiceml_sms_inbound")


class MailMessage(models.Model):
    _inherit = "mail.message"

    # a text to or from one number: the browser phone's conversations
    voiceml_sms_number = fields.Char(
        "SMS Number", index="btree_not_null", readonly=True, copy=False
    )
    voiceml_sms_inbound = fields.Boolean("Received SMS", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        Message = self
        if not self.env.su:
            for vals in vals_list:
                self._voiceml_forbid_metadata(vals)
            clean_context = {
                key: value
                for key, value in self.env.context.items()
                if key not in {f"default_{name}" for name in SMS_METADATA_FIELDS}
            }
            Message = self.with_env(self.env(context=clean_context))
        return super(MailMessage, Message).create(vals_list)

    def write(self, vals):
        if not self.env.su:
            self._voiceml_forbid_metadata(vals)
        return super().write(vals)

    def _voiceml_forbid_metadata(self, vals):
        if any(name in vals for name in SMS_METADATA_FIELDS):
            raise AccessError(self.env._("The account is not allowed to do this."))
