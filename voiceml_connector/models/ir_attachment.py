from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tools import SQL

# set by the connector alone: they make an attachment an SMS media snapshot
SNAPSHOT_FIELDS = ("voiceml_sms_uuid", "voiceml_detached_at")


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    voiceml_sms_uuid = fields.Char(
        "VoiceML SMS UUID", index="btree_not_null", readonly=True, copy=False
    )
    voiceml_detached_at = fields.Datetime(
        "VoiceML Detached At", index="btree_not_null", readonly=True, copy=False
    )

    @api.model
    def _access_domain(self, operation):
        domain = super()._access_domain(operation)
        if operation in ("write", "unlink") and not self.env.is_system():
            # The provider fetches a snapshot under a signed URL that covers its
            # identifiers, not its content. Detached from its SMS it has no record
            # left to take its rights from, and Odoo then lets its creator, the
            # sender, change or delete it.
            domain &= Domain("voiceml_sms_uuid", "=", False)
        return domain

    def _make_access_error_message(self, operation, domain):
        if (
            operation in ("write", "unlink")
            and not self.env.is_system()
            and self.sudo()
            .with_context(prefetch_fields=False)
            .filtered("voiceml_sms_uuid")
        ):
            return AccessError(
                self.env._(
                    "The media of a picture message cannot be changed or deleted."
                )
            )
        return super()._make_access_error_message(operation, domain)

    def _voiceml_check_snapshot_values(self, vals_list):
        if not self.env.is_system() and any(
            vals.get(name) for vals in vals_list for name in SNAPSHOT_FIELDS
        ):
            raise AccessError(self.env._("The account is not allowed to do this."))

    @api.model_create_multi
    def create(self, vals_list):
        # a default in the context sets a field as a value does
        defaults = {
            name: self.env.context.get(f"default_{name}") for name in SNAPSHOT_FIELDS
        }
        self._voiceml_check_snapshot_values([*vals_list, defaults])
        return super().create(vals_list)

    def write(self, vals):
        self._voiceml_check_snapshot_values([vals])
        return super().write(vals)

    def _voiceml_detach_mms(self):
        """Unbind SMS snapshots whose message is going or gone.

        The provider's media token may still fetch them during its one-hour
        life, so they are kept, bound to nothing, until the cleanup.
        """
        snapshots = self.sudo().filtered("voiceml_sms_uuid")
        if snapshots:
            snapshots.write(
                {
                    "res_model": False,
                    "res_id": 0,
                    "voiceml_detached_at": fields.Datetime.now(),
                }
            )

    @api.model
    def _voiceml_detach_orphaned_mms(self, limit):
        """Detach the snapshots of messages deleted without ``unlink()``."""
        self.flush_model(["voiceml_sms_uuid", "voiceml_detached_at"])
        self.env["sms.sms"].flush_model(["uuid"])
        rows = self.env.execute_query(
            SQL(
                """
                SELECT attachment.id
                  FROM ir_attachment attachment
                 WHERE attachment.voiceml_sms_uuid IS NOT NULL
                   AND attachment.voiceml_detached_at IS NULL
                   AND NOT EXISTS (
                           SELECT 1
                             FROM sms_sms sms
                            WHERE sms.uuid = attachment.voiceml_sms_uuid
                       )
                 ORDER BY attachment.id
                 LIMIT %s
                """,
                limit,
            )
        )
        self.browse([row[0] for row in rows])._voiceml_detach_mms()

    @api.model
    def _voiceml_cleanup_detached_mms(self, limit=200):
        """Delete detached SMS snapshots once their signed URLs have expired."""
        from .res_company import MMS_MEDIA_TTL

        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            limit = 200
        # a message deleted in SQL never detached its snapshots: they wait out
        # the same period from now
        self._voiceml_detach_orphaned_mms(limit)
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
