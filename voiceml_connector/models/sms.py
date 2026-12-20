import logging
from collections import defaultdict
from datetime import timedelta

import voiceml

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import client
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


class SmsSms(models.Model):
    _inherit = "sms.sms"

    voiceml_number_id = fields.Many2one(
        "voiceml.number", "VoiceML Sender", ondelete="set null"
    )

    def _split_by_api(self):
        mine = defaultdict(lambda: self.browse())
        for sms in self:
            company = sms._get_sms_company()
            if company.voiceml_sms:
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

    def _voiceml_status(self, status, error_code, error_message):
        if status in SMS_ERRORS:
            failure = ERROR_CODES.get(error_code) or (
                "not_delivered" if status == "undelivered" else None
            )
            return self.with_context(
                sms_known_failure_reason=error_message
            )._action_update_from_provider_error(failure or "unknown")
        return self._action_update_from_sms_state(SMS_STATES[status])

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
                ("mail_notification_id.notification_status", "=", "pending"),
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
        if status in SMS_ERRORS or SMS_STATES[status] == "sent":
            self.env["sms.sms"].sudo().search(
                [("uuid", "=", self.sms_uuid), ("to_delete", "=", False)]
            ).to_delete = True


class MailNotification(models.Model):
    _inherit = "mail.notification"

    # inbound SMS looks the last conversation up by the sender's number
    sms_number = fields.Char(index="btree_not_null")

    @api.model_create_multi
    def create(self, vals_list):
        notifications = super().create(vals_list)
        # a text sent to a number joins the conversation with that number;
        # the sms module makes these just before the commit
        for notification in notifications:
            message = notification.mail_message_id.sudo()
            if (
                notification.notification_type == "sms"
                and notification.sms_number
                and not message.voiceml_sms_number
            ):
                message.voiceml_sms_number = notification.sms_number
        return notifications
