from datetime import timedelta

from odoo import api, fields, models


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    voiceml_sms_uuid = fields.Char(
        "VoiceML SMS UUID", index="btree_not_null", readonly=True, copy=False
    )
    voiceml_detached_at = fields.Datetime(
        "VoiceML Detached At", index="btree_not_null", readonly=True, copy=False
    )

    @api.model
    def _voiceml_cleanup_detached_mms(self, limit=200):
        """Delete detached SMS snapshots once their signed URLs have expired."""
        from .res_company import MMS_MEDIA_TTL

        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            limit = 200
        cutoff = fields.Datetime.now() - timedelta(seconds=MMS_MEDIA_TTL)
        attachments = self.sudo().search(
            [
                ("voiceml_sms_uuid", "!=", False),
                ("voiceml_detached_at", "!=", False),
                ("voiceml_detached_at", "<=", cutoff),
            ],
            order="id",
            limit=limit,
        )
        count = len(attachments)
        attachments.unlink()
        return count
