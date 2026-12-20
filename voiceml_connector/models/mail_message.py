from odoo import fields, models


class MailMessage(models.Model):
    _inherit = "mail.message"

    # a text to or from one number: the browser phone's conversations
    voiceml_sms_number = fields.Char(
        "SMS Number", index="btree_not_null", readonly=True, copy=False
    )
    voiceml_sms_inbound = fields.Boolean("Received SMS", readonly=True, copy=False)
