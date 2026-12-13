import logging

from psycopg2.errors import UniqueViolation

from odoo import http

from odoo.addons.voiceml_connector.controllers.main import hangup, webhook
from odoo.addons.voiceml_connector.models.voiceml_call import CALL_SID, STATUS_RANK
from odoo.addons.voiceml_connector.tools.markup import E, response

_logger = logging.getLogger(__name__)


class VoiceMLTwilio(http.Controller):
    """The three requests of one browser call to a phone number."""

    @webhook("/voiceml/webhook/twilio/app")
    def app(self, env, company, params):
        """The TwiML App's Voice URL: a browser leg asks for its destination.

        Only the ticket is trusted. It names the user, the caller ID and the
        number; the browser's own parameters, destination included, are not.
        """
        sid, ticket = params.get("CallSid", ""), params.get("Ticket", "")
        item = env["voiceml.twilio.call"].sudo()._for_ticket(company, ticket)
        allowed = bool(
            item
            and CALL_SID.match(sid)
            and not item.done
            and not item.parent_sid
            and item._fresh()
            and params.get("From")
            == f"client:{item.user_id._voiceml_twilio_identity(company)}"
        )
        if allowed:
            try:
                with env.cr.savepoint():
                    item.parent_sid = sid
            except UniqueViolation:  # the same ticket reached Odoo twice
                allowed = False
        dial = company._voiceml_signed_url("/voiceml/webhook/twilio/dial")
        events = company._voiceml_signed_url("/voiceml/webhook/twilio/status")
        if not (allowed and dial and events):
            if not allowed:
                _logger.warning("Twilio browser call %s refused", sid)
            return hangup(env)
        # Odoo logs the leg to the destination; its events and the action name it
        return response(
            E(
                "Dial",
                E(
                    "Number",
                    item.destination,
                    statusCallback=events,
                    statusCallbackEvent="initiated completed",
                ),
                callerId=item.caller_id,
                action=dial,
                answerOnBridge=True,
            )
        )

    @webhook("/voiceml/webhook/twilio/status")
    def status(self, env, company, params):
        """Call progress events of the leg to the destination."""
        item = (
            env["voiceml.twilio.call"]
            .sudo()
            ._for_leg(company, params.get("ParentCallSid", ""))
        )
        sid, state = params.get("CallSid", ""), params.get("CallStatus")
        if not item or item.done or state not in STATUS_RANK:
            return None
        if not CALL_SID.match(sid):
            return None
        if not item.call_sid:
            item.call_sid = sid
        elif item.call_sid != sid:
            return None
        item._log(env, sid, params)._voiceml_status(params)
        if STATUS_RANK[state] == 4:
            item.done = True

    @webhook("/voiceml/webhook/twilio/dial")
    def dial(self, env, company, params):
        """The <Dial> action: the browser leg ends here."""
        item = (
            env["voiceml.twilio.call"]
            .sudo()
            ._for_leg(company, params.get("CallSid", ""))
        )
        state = params.get("DialCallStatus")
        if item and not item.done and state in STATUS_RANK:
            # the provider's last word on the leg, should an event have gone missing
            sid = item.call_sid or params.get("DialCallSid", "")
            call = (
                item._log(env, sid, {"From": item.caller_id, "To": item.destination})
                if CALL_SID.match(sid)
                else env["voiceml.call"].browse()
            )
            if call:
                call._voiceml_status(
                    {
                        "CallStatus": state,
                        "CallDuration": params.get("DialCallDuration", ""),
                    }
                )
            item.done = True
        return response()
