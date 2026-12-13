import logging

import voiceml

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


class SmsApiVoiceML(SmsApiBase):
    """Send through the company's account, one REST call per number."""

    def _send_sms_batch(self, messages, delivery_reports_url=False):
        company = self.company
        uuids = [n["uuid"] for m in messages for n in m.get("numbers") or []]
        senders = {
            sms.uuid: sms.voiceml_number_id
            for sms in self.env["sms.sms"].sudo().search([("uuid", "in", uuids)])
        }
        default_sender = company.sudo().voiceml_sms_number_id
        results = []
        with client.client(company) as sdk:
            for message in messages:
                for number in message.get("numbers") or []:
                    sender = senders.get(number["uuid"])
                    if sender and (sender.company_id != company or sender.ignored):
                        # never send from another number than the one chosen
                        results.append(self._refused_sender(number["uuid"]))
                        continue
                    sender = sender or default_sender
                    results.append(
                        self._send_one(
                            sdk, company, sender, number, message.get("content") or ""
                        )
                    )
        return results

    def _refused_sender(self, uuid):
        reason = self.env._(
            "The number chosen in Send From cannot send for this company; "
            "choose one of the company's own VoiceML numbers that is not ignored."
        )
        return {"uuid": uuid, "state": "unknown", "failure_reason": reason}

    def _send_one(self, sdk, company, sender, number, body):
        uuid = number["uuid"]
        callback = company._voiceml_signed_url(f"/voiceml/webhook/sms-status/{uuid}")
        if not sender or not callback:
            reason = self.env._(
                "Choose a default VoiceML number and use an https base URL."
            )
            return {"uuid": uuid, "state": "unknown", "failure_reason": reason}
        try:
            sent = sdk.messages.create(
                to=number["number"] or "",
                from_=sender.phone,
                body=body,
                status_callback=callback,
                status_callback_method="POST",
            )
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
