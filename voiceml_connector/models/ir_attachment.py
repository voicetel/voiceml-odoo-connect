from odoo import fields, models


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    voiceml_sms_uuid = fields.Char(
        "VoiceML SMS UUID", index="btree_not_null", readonly=True, copy=False
    )
