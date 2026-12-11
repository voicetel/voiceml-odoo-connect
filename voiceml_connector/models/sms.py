from collections import defaultdict

from odoo import fields, models

from ..tools.sms_api import SmsApiVoiceML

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

    def _voiceml_status(self, status, error_code, error_message):
        if status in SMS_ERRORS:
            failure = ERROR_CODES.get(error_code) or (
                "not_delivered" if status == "undelivered" else None
            )
            return self.with_context(
                sms_known_failure_reason=error_message
            )._action_update_from_provider_error(failure or "unknown")
        return self._action_update_from_sms_state(SMS_STATES[status])


class MailNotification(models.Model):
    _inherit = "mail.notification"

    # inbound SMS looks the last conversation up by the sender's number
    sms_number = fields.Char(index="btree_not_null")
