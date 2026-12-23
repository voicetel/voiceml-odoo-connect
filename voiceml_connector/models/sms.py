import base64
import logging
from collections import defaultdict
from datetime import timedelta

import voiceml

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL

from ..tools import client
from ..tools import media as media_tools
from ..tools.sms_api import SmsApiVoiceML

_logger = logging.getLogger(__name__)


# Twilio's MessageStatus values, to sms.sms states (as sms_twilio maps them)
SMS_STATES = {
    "queued": "outgoing",
    "accepted": "outgoing",
    "scheduled": "outgoing",
    "sending": "process",
    "sent": "pending",
    "delivered": "sent",
    "read": "sent",
    "canceled": "canceled",
}
SMS_ERRORS = {"failed", "undelivered"}
# Monotonic provider order: progress may only move forward, and the first
# terminal outcome (delivered, canceled or failed) is final.
STATUS_RANKS = {
    "queued": 10,
    "accepted": 10,
    "scheduled": 10,
    "sending": 20,
    "sent": 30,
    "canceled": 50,
    "failed": 50,
    "undelivered": 50,
    "delivered": 50,
    "read": 50,
}
NOTIFICATION_RANKS = {
    "ready": 10,
    "process": 20,
    "pending": 30,
    "sent": 50,
    "canceled": 50,
    "bounce": 50,
    "exception": 50,
}
STATUS_NOTIFICATIONS = {
    "queued": "ready",
    "accepted": "ready",
    "scheduled": "ready",
    "sending": "process",
    "sent": "pending",
    "delivered": "sent",
    "read": "sent",
}
# Twilio messaging error codes, to the sms module's delivery error types
ERROR_CODES = {
    "30002": "expired",
    "30003": "invalid_destination",
    "30004": "rejected",
    "30005": "invalid_destination",
    "30006": "not_allowed",
    "30007": "rejected",
    "30008": "not_delivered",
}
# a receipt can reach Odoo before the send is committed, and is then lost: ask
# the provider again for messages still waiting this long, but not for ever
RECONCILE_AFTER = timedelta(minutes=2)
RECONCILE_UNTIL = timedelta(days=2)
RECONCILE_EVERY = timedelta(hours=1)


def _checked_company_id(env, value, user_company_ids):
    """Company id the originating user belongs to, or raise."""
    company_id = getattr(value, "id", value)
    if (
        isinstance(company_id, bool)
        or not isinstance(company_id, int)
        or company_id not in user_company_ids
        or not env["res.company"].sudo().browse(company_id).exists()
    ):
        raise UserError(env._("Unknown company."))
    return company_id


class VoiceMLNumber(models.Model):
    _inherit = "voiceml.number"

    @api.ondelete(at_uninstall=False)
    def _unlink_mark_missing_sms_senders(self):
        # Account sync deletes numbers. Preserve explicit selections before
        # the foreign key is cleared, including messages queued before upgrade.
        self.env["sms.sms"].sudo().search(
            [("voiceml_number_id", "in", self.ids)]
        ).write({"voiceml_sender_removed": True})


class SmsSms(models.Model):
    _inherit = "sms.sms"

    voiceml_number_id = fields.Many2one(
        "voiceml.number", "VoiceML Sender", ondelete="set null"
    )
    voiceml_sender_removed = fields.Boolean(
        "VoiceML Sender Removed", readonly=True, copy=False
    )
    voiceml_company_id = fields.Many2one(
        "res.company", "VoiceML Company", readonly=True, index=True
    )
    voiceml_attachment_ids = fields.Many2many(
        "ir.attachment",
        "voiceml_sms_attachment_rel",
        "sms_id",
        "attachment_id",
        string="VoiceML Media",
        copy=False,
    )

    def _get_sms_company(self):
        self.ensure_one()
        return self.voiceml_company_id or super()._get_sms_company()

    def unlink(self):
        # The provider media token may still fetch during its one-hour life;
        # detach immutable snapshots so record deletion does not cascade them.
        self.sudo().mapped("voiceml_attachment_ids")._voiceml_detach_mms()
        return super().unlink()

    @api.autovacuum
    def _gc_device(self):
        # The sms module deletes the rows marked for deletion in SQL, so
        # unlink() never sees them: detach their snapshots here.
        doomed = self.sudo().search(
            [("to_delete", "=", True), ("voiceml_attachment_ids", "!=", False)]
        )
        doomed.mapped("voiceml_attachment_ids")._voiceml_detach_mms()
        return super()._gc_device()

    @api.model_create_multi
    def create(self, vals_list):
        user = self.env.user
        # sudo() keeps uid; membership comes from the user record, never from
        # allowed_company_ids in context (which sudo() no longer checks).
        user_company_ids = set(user._get_company_ids())
        context_company = self.env.context.get("voiceml_company_id")
        ids = self.env.context.get("voiceml_attachment_ids")
        if context_company:
            context_company = _checked_company_id(
                self.env, context_company, user_company_ids
            )
        elif ids:
            env_company_id = self.env.company.id
            context_company = (
                env_company_id
                if env_company_id in user_company_ids
                else user.company_id.id
            )
        if ids and (
            not isinstance(ids, (list, tuple))
            or any(isinstance(i, bool) or not isinstance(i, int) or i <= 0 for i in ids)
        ):
            raise UserError(self.env._("You may not attach this file."))
        sender_id = self.env.context.get("voiceml_number_id")
        has_sender = isinstance(sender_id, int) and not isinstance(sender_id, bool)
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if has_sender and not vals.get("voiceml_number_id"):
                vals["voiceml_number_id"] = sender_id
            origin_company = context_company
            if vals.get("mail_message_id"):
                message = (
                    self.env["mail.message"].sudo().browse(vals["mail_message_id"])
                )
                if message.exists() and message.record_company_id:
                    origin_company = message.record_company_id.id
            company_id = vals.get("voiceml_company_id") or origin_company
            if company_id:
                vals["voiceml_company_id"] = _checked_company_id(
                    self.env, company_id, user_company_ids
                )
            prepared.append(vals)
        sms = super().create(prepared)
        # Conversation metadata comes from real SMS rows, never from
        # caller-supplied message fields or notification rows.
        done_messages = set()
        for row in sms:
            if not row.mail_message_id or row.mail_message_id.id in done_messages:
                continue
            done_messages.add(row.mail_message_id.id)
            message = row.mail_message_id.sudo()
            if (
                message.message_type == "sms"
                and not message.voiceml_sms_number
                and row.number
            ):
                message.write({"voiceml_sms_number": row.number})
        if ids:
            # sudo() on sms.sms keeps the originating user id; validate media
            # with their rights (never sudo) before reading content or
            # snapshotting into attachments the provider can fetch.
            originals = self.env["ir.attachment"].with_user(user).browse(ids)
            checked_by_company = {}
            for row in sms:
                row_company = row._get_sms_company()
                if row_company.id not in checked_by_company:
                    checked_by_company[row_company.id] = self._voiceml_checked_media(
                        originals, user, row_company
                    )
                snapshots = (
                    self.env["ir.attachment"]
                    .sudo()
                    .create(
                        [
                            {
                                "name": attachment.name,
                                "datas": base64.b64encode(attachment.raw or b""),
                                "mimetype": media_tools.resolved_mimetype(
                                    attachment.name, attachment.mimetype
                                )
                                or attachment.mimetype
                                or "application/octet-stream",
                                "type": "binary",
                                "description": f"Outbound MMS {attachment.id}",
                                "res_model": "sms.sms",
                                "res_id": row.id,
                                "company_id": attachment.company_id.id
                                or row_company.id,
                                "voiceml_sms_uuid": row.uuid,
                            }
                            for attachment in checked_by_company[row_company.id]
                        ]
                    )
                )
                row.write({"voiceml_attachment_ids": [Command.set(snapshots.ids)]})
        return sms

    def _voiceml_snapshots_ready(self):
        self.ensure_one()
        snapshots = self.voiceml_attachment_ids
        return bool(snapshots) and all(
            snap.voiceml_sms_uuid == self.uuid
            and snap.res_model == "sms.sms"
            and snap.res_id == self.id
            for snap in snapshots
        )

    def send(self, unlink_failed=False, unlink_sent=True, raise_exception=False):
        media_rows = self.filtered("voiceml_attachment_ids")
        if (
            self.env.context.get("voiceml_defer_mms")
            and media_rows
            and all(row._voiceml_snapshots_ready() for row in media_rows)
        ):
            # Snapshots were checked at creation; let the transaction commit
            # before the provider is asked to fetch them. Other media never
            # skips synchronous sending via caller-supplied defer context.
            return
        return super().send(
            unlink_failed=unlink_failed,
            unlink_sent=unlink_sent,
            raise_exception=raise_exception,
        )

    @api.model
    def _voiceml_checked_media(self, attachments, user, company):
        """Validate readable, supported, bounded files for one MMS message."""
        requested = len(attachments)
        attachments = attachments.sudo().exists()
        if len(attachments) != requested:
            raise UserError(self.env._("An attached file no longer exists."))
        if len(attachments) > media_tools.MAX_MEDIA_COUNT:
            raise UserError(
                self.env._(
                    "A picture message can carry at most %s files.",
                    media_tools.MAX_MEDIA_COUNT,
                )
            )
        total = 0
        for attachment in attachments:
            if not attachment.with_user(user).has_access("read"):
                raise UserError(self.env._("You may not attach this file."))
            if attachment.company_id and attachment.company_id != company:
                raise UserError(self.env._("Choose files from the message's company."))
            if attachment.type != "binary":
                raise UserError(self.env._("Attachments must be uploaded files."))
            if not media_tools.resolved_mimetype(attachment.name, attachment.mimetype):
                raise UserError(
                    self.env._("This file type cannot be sent as a picture message.")
                )
            size = attachment.file_size or len(attachment.raw or b"")
            if size <= 0:
                raise UserError(self.env._("An attached file is empty."))
            total += size
            if total > media_tools.MAX_MEDIA_BYTES:
                raise UserError(
                    self.env._("A picture message can carry at most 5 MB of media.")
                )
        return attachments

    def _voiceml_media_urls(self, company):
        """Signed, expiring public media URLs for this queued message."""
        attachments = self.env["sms.sms"]._voiceml_checked_media(
            self.voiceml_attachment_ids, self.env.user, company
        )
        urls = []
        for attachment in attachments:
            url = company._voiceml_mms_media_url(self.uuid, attachment.id)
            if not url:
                raise UserError(
                    self.env._(
                        "Odoo's base URL must use https and the API key must be set."
                    )
                )
            urls.append(url)
        return urls

    @api.model
    def _voiceml_link_message_attachments(self, messages, attachments, user, company):
        """Put readable copies of queued media on the conversation messages."""
        if not messages:
            self._voiceml_checked_media(attachments, user, company)
            return
        for message in messages:
            message_company = message.record_company_id or company
            checked = self._voiceml_checked_media(attachments, user, message_company)
            if not checked:
                continue
            model = message.model or "mail.message"
            res_id = message.res_id if message.model and message.res_id else message.id
            copies = (
                self.env["ir.attachment"]
                .sudo()
                .create(
                    [
                        {
                            "name": attachment.name,
                            "datas": base64.b64encode(attachment.raw or b""),
                            "mimetype": media_tools.resolved_mimetype(
                                attachment.name, attachment.mimetype
                            ),
                            "res_model": model,
                            "res_id": res_id,
                            "company_id": attachment.company_id.id
                            or message_company.id,
                        }
                        for attachment in checked
                    ]
                )
            )
            message.sudo().write(
                {"attachment_ids": [Command.link(copy.id) for copy in copies]}
            )

    def _split_by_api(self):
        mine = defaultdict(lambda: self.browse())
        for sms in self:
            company = sms._get_sms_company()
            if company.voiceml_sms or sms.voiceml_attachment_ids:
                # Never route a queued MMS to the non-VoiceML text-only API.
                mine[company] |= sms
        for company, sms in mine.items():
            sms_api = SmsApiVoiceML(self.env)
            sms_api._set_company(company)
            yield sms_api, sms
        rest = self - self.browse().union(*mine.values())
        if rest:
            yield from super(SmsSms, rest)._split_by_api()

    def _handle_call_result_hook(self, results):
        by_uuid = self.grouped("uuid")
        for result in results:
            sms = by_uuid.get(result.get("uuid"))
            if sms and sms.sms_tracker_id and result.get("voiceml_sid"):
                sms.sms_tracker_id.write(
                    {
                        "voiceml_sid": result["voiceml_sid"],
                        "voiceml_company_id": sms._get_sms_company().id,
                    }
                )
        return super()._handle_call_result_hook(results)


class SmsTracker(models.Model):
    _inherit = "sms.tracker"

    voiceml_sid = fields.Char("VoiceML SID", readonly=True)
    voiceml_company_id = fields.Many2one("res.company", readonly=True)
    voiceml_checked = fields.Datetime("VoiceML Status Checked", readonly=True)
    voiceml_status = fields.Char("VoiceML Last Status", readonly=True)
    voiceml_status_rank = fields.Integer(
        "VoiceML Status Rank", readonly=True, default=0
    )

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            if vals.get("sms_uuid") and not vals.get("voiceml_company_id"):
                sms = (
                    self.env["sms.sms"]
                    .sudo()
                    .search([("uuid", "=", vals["sms_uuid"])], limit=1)
                )
                if sms:
                    vals["voiceml_company_id"] = sms._get_sms_company().id
            prepared.append(vals)
        return super().create(prepared)

    def _voiceml_lock(self):
        """Serialize delivery callbacks for this tracker and refresh its state."""
        self.ensure_one()
        self.flush_recordset()
        self.env.execute_query(
            SQL(
                "SELECT 1 FROM %s WHERE id = %s FOR NO KEY UPDATE",
                SQL.identifier(self._table),
                self.id,
            )
        )
        self.invalidate_recordset()
        if self.mail_notification_id:
            self.mail_notification_id.invalidate_recordset()

    def _voiceml_failure(self, status, error_code, error_message):
        failure = ERROR_CODES.get(error_code) or (
            "not_delivered" if status == "undelivered" else None
        )
        provider_error = failure or "unknown"
        failure_type = f"sms_{provider_error}"
        failure_reason = error_message
        if failure_type not in self.env["sms.sms"].DELIVERY_ERRORS:
            failure_type = "unknown"
            failure_reason = failure_reason or provider_error
        notification_status = (
            "bounce"
            if failure_type in self.env["sms.sms"].BOUNCE_DELIVERY_ERRORS
            else "exception"
        )
        return notification_status, failure_type, failure_reason

    def _voiceml_notify(
        self, notification_status, failure_type=False, failure_reason=False
    ):
        notifications = self.mail_notification_id
        if not notifications:
            return
        notifications.write(
            {
                "notification_status": notification_status,
                "failure_type": failure_type,
                "failure_reason": failure_reason,
            }
        )
        if not self.env.context.get("sms_skip_msg_notification"):
            notifications.mail_message_id._notify_message_notification_update()

    def _voiceml_status(self, status, error_code, error_message):
        if status not in STATUS_RANKS:
            return
        self._voiceml_lock()
        notification = self.mail_notification_id
        rank = self.voiceml_status_rank or NOTIFICATION_RANKS.get(
            notification.notification_status, 0
        )
        next_rank = STATUS_RANKS[status]
        if next_rank <= rank:
            return
        if status in SMS_ERRORS:
            outcome = self._voiceml_failure(status, error_code, error_message)
            notification_status, failure_type, failure_reason = outcome
        elif status == "canceled":
            notification_status, failure_type, failure_reason = (
                "canceled",
                False,
                False,
            )
        else:
            notification_status = STATUS_NOTIFICATIONS[status]
            failure_type = failure_reason = False
        self._voiceml_notify(notification_status, failure_type, failure_reason)
        self.write({"voiceml_status": status, "voiceml_status_rank": next_rank})

    @api.model
    def _voiceml_reconcile_receipts(self, limit=50):
        """Ask the provider for the status of messages still awaiting a receipt.

        Run by a scheduled action. Each message is asked for at most once per
        hour, the longest-waiting first, ``limit`` messages per run.
        """
        now = fields.Datetime.now()
        trackers = self.sudo().search(
            [
                ("voiceml_sid", "!=", False),
                ("voiceml_company_id", "!=", False),
                (
                    "mail_notification_id.notification_status",
                    "in",
                    ("ready", "process", "pending"),
                ),
                ("write_date", "<", now - RECONCILE_AFTER),
                ("create_date", ">", now - RECONCILE_UNTIL),
                "|",
                ("voiceml_checked", "=", False),
                ("voiceml_checked", "<", now - RECONCILE_EVERY),
            ],
            order="voiceml_checked ASC NULLS FIRST, id",
            limit=limit,
        )
        for company, pending in trackers.grouped("voiceml_company_id").items():
            try:
                with client.client(company) as sdk:
                    for tracker in pending:
                        tracker._voiceml_reconcile_one(sdk)
            except UserError as exc:
                _logger.warning(
                    "SMS receipts not reconciled for company %s: %s", company.id, exc
                )
        trackers.voiceml_checked = now
        return len(trackers)

    def _voiceml_reconcile_one(self, sdk):
        self.ensure_one()
        try:
            message = sdk.messages.fetch(self.voiceml_sid)
        except voiceml.ApiError as exc:
            if exc.status_code in (401, 403):
                raise
            _logger.info("SMS %s status not read: %s", self.sms_uuid, exc.code)
            return
        status = str(message.status or "")
        if status not in SMS_STATES and status not in SMS_ERRORS:
            return
        self._voiceml_status(
            status,
            str(message.error_code) if message.error_code else None,
            message.error_message,
        )
        if status in SMS_ERRORS or SMS_STATES[status] in ("sent", "canceled"):
            self.env["sms.sms"].sudo().search(
                [("uuid", "=", self.sms_uuid), ("to_delete", "=", False)]
            ).to_delete = True


class MailNotification(models.Model):
    _inherit = "mail.notification"

    # set by the sms module when sending; never trusted for routing or panels
    sms_number = fields.Char(index="btree_not_null")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(
            "sms_number" in vals or vals.get("notification_type") == "sms"
            for vals in vals_list
        ):
            raise AccessError(self.env._("The account is not allowed to do this."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and (
            "sms_number" in vals
            or "sms_id_int" in vals
            or vals.get("notification_type") == "sms"
        ):
            raise AccessError(self.env._("The account is not allowed to do this."))
        return super().write(vals)
