import logging

import voiceml

from odoo.exceptions import UserError

from odoo.addons.sms.tools.sms_api import SmsApiBase

from . import client

_logger = logging.getLogger(__name__)

# Twilio REST error codes on POST /Messages, to the sms module's failure types
SEND_ERRORS = {
    21211: "wrong_number_format",
    21614: "wrong_number_format",
    21265: "wrong_number_format",
    21604: "sms_number_missing",
}

# Context keys our composer and phone panel fill from validated values. RPC
# callers can supply arbitrary context keys, so entry points strip incoming
# values and pass back only the ones they derived themselves.
VOICEML_SMS_CONTEXT_KEYS = frozenset(
    {
        "voiceml_company_id",
        "voiceml_number_id",
        "voiceml_attachment_ids",
        "voiceml_defer_mms",
    }
)


class SmsApiVoiceML(SmsApiBase):
    """Send through the company's account, one REST call per number."""

    def _send_sms_batch(self, messages, delivery_reports_url=False):
        company = self.company
        uuids = [n["uuid"] for m in messages for n in m.get("numbers") or []]
        sms_by_uuid = {
            sms.uuid: sms
            for sms in self.env["sms.sms"].sudo().search([("uuid", "in", uuids)])
        }
        default_sender = company.sudo().voiceml_sms_number_id
        results = []
        with client.client(company) as sdk:
            for message in messages:
                for number in message.get("numbers") or []:
                    sms = sms_by_uuid.get(number["uuid"])
                    chosen = sms.voiceml_number_id if sms else None
                    if sms and not chosen and sms.voiceml_sender_removed:
                        results.append(self._refused_sender(number["uuid"]))
                        continue
                    sender = chosen or default_sender
                    if sender and (sender.company_id != company or sender.ignored):
                        if chosen:
                            results.append(self._refused_sender(number["uuid"]))
                            continue
                        sender = None  # report the unusable default as missing
                    results.append(
                        self._send_one(
                            sdk,
                            company,
                            sender,
                            number,
                            message.get("content") or "",
                            sms=sms,
                        )
                    )
        return results

    def _refused_sender(self, uuid):
        reason = self.env._(
            "The number chosen in Send From cannot send for this company; "
            "choose one of the company's own numbers that is not ignored."
        )
        return {"uuid": uuid, "state": "unknown", "failure_reason": reason}

    def _send_one(self, sdk, company, sender, number, body, sms=None):
        uuid = number["uuid"]
        callback = company._voiceml_signed_url(f"/voiceml/webhook/sms-status/{uuid}")
        if not sender or not callback:
            reason = self.env._(
                "Choose a Default SMS Number and use an https base URL."
            )
            return {"uuid": uuid, "state": "unknown", "failure_reason": reason}
        media_urls = []
        try:
            if sms and sms.voiceml_attachment_ids:
                if not company.sudo().voiceml_sms:
                    return {
                        "uuid": uuid,
                        "state": "unknown",
                        "failure_reason": self.env._(
                            "Attachments need Send SMS via the Voice Provider for this "
                            "company."
                        ),
                    }
                attachments = self.env["sms.sms"]._voiceml_checked_media(
                    sms.voiceml_attachment_ids, self.env.user, company
                )
                if not sender._voiceml_can_mms(sdk):
                    return {
                        "uuid": uuid,
                        "state": "unknown",
                        "failure_reason": self.env._(
                            "This number cannot send picture messages."
                        ),
                    }
                media_urls = [
                    company._voiceml_mms_media_url(sms.uuid, attachment.id)
                    for attachment in attachments
                ]
                if not all(media_urls):
                    raise UserError(
                        self.env._(
                            "Odoo's base URL must use https and "
                            "the API key must be set."
                        )
                    )
            kwargs = {"media_url": media_urls} if media_urls else {}
            sent = sdk.messages.create(
                to=number["number"] or "",
                from_=sender.phone,
                body=body if body or not media_urls else None,
                status_callback=callback,
                status_callback_method="POST",
                **kwargs,
            )
        except UserError as exc:
            return {
                "uuid": uuid,
                "state": "unknown",
                "failure_reason": str(exc),
            }
        except voiceml.ApiError as exc:
            state = SEND_ERRORS.get(
                exc.code,
                "server_error" if exc.status_code in (0, 500, 502, 503) else "unknown",
            )
            _logger.info("SMS %s refused: %s", uuid, exc.code)
            return {
                "uuid": uuid,
                "state": state,
                "failure_reason": client.error_message(self.env, exc),
            }
        return {"uuid": uuid, "state": "success", "voiceml_sid": sent.sid}
