import inspect
import json
import logging
import re
from xml.etree import ElementTree as ET

import voiceml

from odoo import Command, http
from odoo.exceptions import LockError, UserError
from odoo.http import request
from odoo.tools.safe_eval import safe_eval

from ..models.sms import SMS_ERRORS, SMS_STATES
from ..models.voiceml_app import JINJA
from ..models.voiceml_call import CALL_SID, MACHINE_ANSWERS, STATUS_RANK
from ..models.voiceml_number import MESSAGE_SID, PHONE_SID
from ..tools import client
from ..tools import media as media_tools
from ..tools.jsonschema import SchemaError, validate
from ..tools.markup import E, response
from ..tools.media import MediaRetry

_logger = logging.getLogger(__name__)
PARAM_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,40}$")
SMS_UUID = re.compile(r"^[0-9a-f]{32}$")
RECORD_ID = re.compile(r"^[0-9]{1,9}$")  # ASCII digits only, unlike str.isdigit
MAX_PARAMS = 100
MAX_VALUE = 1600  # the longest concatenated SMS body
# the few fields that are longer by nature, each with its own limit
MAX_VALUES = {"TranscriptionText": 20000}
# the only shape a relay may hand back when it ends a session
HANDOFF = {
    "type": "object",
    "required": ["action"],
    "additionalProperties": False,
    "properties": {
        "action": {"enum": ["transfer", "hangup"]},
        "user_id": {"type": "integer", "minimum": 1},
    },
}


def _params():
    """The form fields with plausible names and sizes; everything else dropped."""
    form = request.httprequest.form
    return {
        key: value[: MAX_VALUES.get(key, MAX_VALUE)]
        for key, value in list(form.items())[:MAX_PARAMS]
        if PARAM_NAME.match(key)
    }


def webhook(path):
    """POST-only route: signature checked first, then a company-scoped technical env."""

    def decorator(handler):
        path_args = set(inspect.signature(handler).parameters) - {
            "self",
            "env",
            "company",
            "params",
        }

        def wrapper(self, **kwargs):
            raw = request.httprequest
            form = raw.form
            company = (
                request.env["res.company"]
                .sudo()
                ._voiceml_from_account_sid(form.get("AccountSid"))
            )
            url = company and company._voiceml_signed_url(
                raw.path, raw.query_string.decode("latin-1")
            )
            signature = raw.headers.get("X-Twilio-Signature", "")
            if not url or not company._voiceml_verify(
                url, list(form.items(multi=True)), signature
            ):
                return request.make_response("", status=403)
            env = company._voiceml_technical_env("user_voiceml_webhook")
            args = {key: kwargs[key] for key in path_args}
            try:
                result = handler(self, env, env.company, _params(), **args)
            except (LockError, MediaRetry):
                # Contention and temporary media failures are retryable; never
                # make a terminal decision from stale state or a partial post.
                return request.make_response("", status=503)
            if isinstance(result, bytes):
                return request.make_response(result, [("Content-Type", "text/xml")])
            return request.make_response("", status=204)

        # not functools.wraps: Odoo would read the handler's signature and drop
        # the form fields with a warning on every request
        wrapper.__name__, wrapper.__doc__ = handler.__name__, handler.__doc__
        wrapper = http.route(
            path,
            type="http",
            auth="public",
            methods=["POST"],
            csrf=False,
            save_session=False,
        )(wrapper)
        return wrapper

    return decorator


def _call(env, sid):
    return env["voiceml.call"].search([("sid", "=", sid or "")], limit=1)


def recording_callback(company, kind="recording"):
    """Where the provider reports a recording; the part after a transfer apart."""
    if kind == "transfer_recording":
        return company._voiceml_signed_url(
            "/voiceml/webhook/recording", "part=transfer"
        )
    return company._voiceml_signed_url("/voiceml/webhook/recording")


def hangup(env, text=None):
    return response(E("Say", text) if text else None, E("Hangup"))


class VoiceMLWebhooks(http.Controller):
    @webhook("/voiceml/webhook/number")
    def number(self, env, company, params):
        number = env["voiceml.number"].search_fetch(
            [("phone", "=", params.get("To", "")), ("company_id", "=", company.id)],
            [
                "phone",
                "user_id",
                "app_id",
                "agent_id",
                "menu_id",
                "queue_id",
                "call_record",
            ],
            limit=1,
        )
        sid = params.get("CallSid", "")

        def log(**values):
            """Log the call and, when the number asks for it, make its record."""
            call = env["voiceml.call"]._voiceml_log(
                company, sid, "inbound", params.get("From"), number.phone, **values
            )
            if call and number.call_record:
                call._voiceml_link_record(number, sudo=True)
            return call

        if number.queue_id:
            call = log()
            return number.queue_id.sudo()._enqueue(
                env, company, params, call, number=number
            )
        if number.user_id:
            user = number.user_id
            if not user.sudo()._voiceml_eligible(company):
                return hangup(
                    env, env._("Sorry, this number cannot take calls right now.")
                )
            log(user_id=user.id)
            return self._dial_user(
                env, company, user, record=number.record_calls, number=number
            )
        if number.app_id:
            if number.call_record:  # an app call is logged for its record only
                log()
            return self._render_app(env, number.app_id, params)
        if number.agent_id:
            document = number.agent_id._voiceml_connect(params)
            if number.call_record:
                log(agent_id=number.agent_id.id)  # the agent logged it; link it
            return document
        if number.menu_id:
            log()
            return number.menu_id._voiceml_document(company)
        configured = number.sudo().with_context(active_test=False).ring_user_ids
        if configured:
            members = configured.filtered(
                lambda member: member._voiceml_reachable(company.sudo())
            )
            # the members are kept on the call: each may see it and its voicemail
            # (the webhook user has no access to res.users)
            call = log().sudo()
            if call and not call.ring_user_ids and members:
                call.ring_user_ids = [Command.set(members.ids)]
            return self._dial_group(env, company, number)
        return hangup(env, env._("Sorry, this number cannot take calls right now."))

    def _dial_user(
        self,
        env,
        company,
        user,
        record=False,
        number=None,
        recording="recording",
        caller_id=None,
        events=None,
        recording_url=None,
        video=False,
    ):
        """Ring ``user``: browser phone, SIP extension and phone, screening, voicemail.

        ``recording`` names the audio a recorded call keeps: ``recording``, or
        ``transfer_recording`` for the part after a transfer. ``caller_id``
        is what the user's phone is shown, for a call that has no number of
        its own (an internal call from a browser). ``events`` receives the
        legs' progress, which such a call has no other source of. ``video``
        rings the browser alone, and has the provider join the two browsers
        directly: it must not be recorded.
        """
        user = user.sudo()  # the webhook user has no access to res.users
        if not user._voiceml_eligible(company):
            return hangup(env, env._("Sorry, this number cannot take calls right now."))
        # the schedule first: a closed number plays its message to everyone
        if number and not number._voiceml_open():
            return self._voiceml_closed(env, company, user, number)
        if user._voiceml_dnd():  # nothing rings a user who asked for quiet
            return self._voicemail(env, company, user)
        phone = not video and user.voiceml_phone
        identity = user._voiceml_browser_client(company.sudo())
        extension = not video and user._voiceml_extension(company)
        uri = extension._voiceml_sip_uri(company) if extension else False
        if not (phone or identity or uri):
            return self._voicemail(env, company, user)
        screen = user.voiceml_screen and company._voiceml_signed_url(
            f"/voiceml/webhook/screen/{user.id}"
        )
        dial = {
            "timeout": user.voiceml_ring_timeout,
            "action": company._voiceml_signed_url(f"/voiceml/webhook/dial/{user.id}"),
        }
        if caller_id:
            dial["callerId"] = caller_id
        if record:
            dial["record"] = "record-from-answer"
            dial["recordingStatusCallback"] = recording_url or recording_callback(
                company, recording
            )
        if video:
            # the caller's camera starts once they are answered, which without
            # this is as soon as the colleague's browser rings
            dial["answerOnBridge"] = True
        # the browser and the phone ring together; the first to answer takes it
        legs = []
        progress = (
            {"statusCallback": events, "statusCallbackEvent": "answered"}
            if events
            else {}
        )
        if identity and video:
            legs.append(
                E(
                    "Client",
                    E("Identity", identity),
                    # VoiceML leaves the media to the two browsers on this one
                    E("Parameter", name="BypassMedia", value="true"),
                    # and this one tells the colleague's panel
                    E("Parameter", name="Video", value="true"),
                    url=screen or None,
                    **progress,
                )
            )
        elif identity:
            legs.append(E("Client", identity, url=screen or None, **progress))
        if uri:
            legs.append(E("Sip", uri, url=screen or None, **progress))
        if phone:
            legs.append(E("Number", phone, url=screen or None, **progress))
        return response(E("Dial", *legs, **dial))

    def _voiceml_closed(self, env, company, user, number):
        if number.closed_action == "voicemail":
            return self._voicemail(env, company, user)
        message = (number.closed_message or "").strip() or env._(
            "We are closed right now. Please call back during business hours."
        )
        return response(E("Say", message[:500]), E("Hangup"))

    def _dial_group(self, env, company, number):
        """Every member at once, on their phone and their browser phone.

        The provider dials up to ten <Number> and ten <Client> nouns in one
        <Dial>, and a ring group has at most ten members.
        """
        company = company.sudo()
        members = number.sudo().ring_user_ids.filtered(
            lambda member: member._voiceml_reachable(company)
        )
        if not members:
            greeting = number.ring_greeting or env._(
                "No one is available right now. Please leave a message after the tone."
            )
            return self._voicemail_document(env, company, greeting)
        action = company._voiceml_signed_url(f"/voiceml/webhook/ring/dial/{number.id}")
        legs = []
        for member in members:
            screen = (
                member.voiceml_screen
                and company._voiceml_signed_url(f"/voiceml/webhook/screen/{member.id}")
            ) or None
            identity = member._voiceml_browser_client(company)
            if identity:
                legs.append(E("Client", identity, url=screen))
            extension = member._voiceml_extension(company)
            uri = extension._voiceml_sip_uri(company) if extension else False
            if uri:
                legs.append(E("Sip", uri, url=screen))
            if member.voiceml_phone:
                legs.append(E("Number", member.voiceml_phone, url=screen))
        return response(E("Dial", *legs, timeout=number.ring_timeout, action=action))

    def _voicemail_document(self, env, company, greeting):
        url = company._voiceml_signed_url("/voiceml/webhook/voicemail")
        record = {"maxLength": 120, "action": url, "recordingStatusCallback": url}
        if company.sudo().voiceml_transcribe_voicemail:
            record["transcribe"] = True
            record["transcribeCallback"] = company._voiceml_signed_url(
                "/voiceml/webhook/transcription"
            )
        return response(E("Say", greeting[:500]), E("Record", **record))

    def _voicemail(self, env, company, user):
        greeting = user.voiceml_greeting or env._(
            "Please leave a message after the tone."
        )
        return self._voicemail_document(env, company, greeting)

    def _render_app(self, env, app, params):
        """The app's document; an app that fails must not fail the call."""
        try:
            with env.cr.savepoint():
                return self._run_app(env, app, params)
        except Exception:
            _logger.exception("App %s failed", app.id)
            return hangup(env)

    def _run_app(self, env, app, params):
        if app.app_type == "markup":
            xml = JINJA.from_string(app.markup or "").render(params=params).encode()
            try:
                valid = ET.fromstring(xml).tag == "Response"
            except ET.ParseError:
                valid = False
            if not valid:
                _logger.warning("App %s rendered invalid markup", app.id)
            return xml if valid else hangup(env)
        if app.app_type == "python":
            scope = {"E": E, "params": dict(params), "response": None}
            safe_eval(app.code or "", scope, mode="exec")
            result = scope.get("response")
        else:
            model = app.sudo().method_model_id.model  # app configuration
            result = getattr(env[model], app.method_name)(dict(params))
        verbs = result if isinstance(result, list) else [result]
        if not all(isinstance(verb, ET.Element) for verb in verbs):
            _logger.warning("App %s returned something other than elements", app.id)
            return hangup(env)
        return response(*verbs)

    @webhook("/voiceml/webhook/app/<int:app_id>")
    def app(self, env, company, params, app_id):
        app = env["voiceml.app"].search(
            [("id", "=", app_id), ("company_id", "=", company.id)], limit=1
        )
        if not app:
            return hangup(env)
        return self._render_app(env, app, params)

    @webhook("/voiceml/webhook/screen/<int:user_id>")
    def screen(self, env, company, params, user_id):
        digits = params.get("Digits")
        if digits is None:
            url = company._voiceml_signed_url(f"/voiceml/webhook/screen/{user_id}")
            call = _call(env, params.get("ParentCallSid"))
            # the other party: who called, or on a call Odoo placed, who was
            # called (a transferred one)
            # who called, or on a call Odoo placed, who was called
            other = (
                call.to_number
                if call.direction == "outbound"
                else call._voiceml_caller_label()
            )
            caller = call.partner_id.name or other or env._("an unknown number")
            prompt = env._("Call from %s. Press 1 to accept.", caller)
            gather = E(
                "Gather", E("Say", prompt[:300]), numDigits=1, timeout=10, action=url
            )
            return response(gather, E("Hangup"))
        if digits != "1":
            return hangup(env)
        click = env["voiceml.call"].search(
            [("sid", "=", params.get("CallSid", "")), ("direction", "=", "outbound")],
            limit=1,
        )
        if click and click.user_id.id == user_id:
            return env["voiceml.call"]._voiceml_dial_twiml(
                click.from_number, click.to_number
            )
        return response()

    @webhook("/voiceml/webhook/dial/<int:user_id>")
    def dial(self, env, company, params, user_id):
        call = _call(env, params.get("CallSid"))
        if call.direction == "internal" and params.get("DialCallStatus") in STATUS_RANK:
            # an internal call has no leg events of its own: the dial tells it
            call._voiceml_status(
                {
                    "CallStatus": params["DialCallStatus"],
                    "CallDuration": params.get("DialCallDuration", ""),
                }
            )
        # an answered leg that declined screening is "completed" but never bridged
        missed = params.get("DialCallStatus") in ("no-answer", "busy", "failed")
        if missed or params.get("DialBridged") == "false":
            user = env["res.users"].sudo().browse(user_id).exists()
            if user and user._voiceml_eligible(company):
                if missed:  # a declined screening is not a miss
                    call = _call(env, params.get("CallSid"))
                    if call:
                        call._voiceml_notify_missed(user)
                return self._voicemail(env, company, user)
            call = _call(env, params.get("CallSid"))
            if missed and call:
                call.missed = True
            return hangup(env)
        return hangup(env)

    @webhook("/voiceml/webhook/ring/dial/<int:number_id>")
    def ring_dial(self, env, company, params, number_id):
        number = env["voiceml.number"].search(
            [("id", "=", number_id), ("company_id", "=", company.id)], limit=1
        )
        if not number:
            return hangup(env)
        missed = params.get("DialCallStatus") in ("no-answer", "busy", "failed")
        if missed:
            _call(env, params.get("CallSid")).missed = True
        if missed or params.get("DialBridged") == "false":
            greeting = number.ring_greeting or env._(
                "No one is available right now. Please leave a message after the tone."
            )
            return self._voicemail_document(env, company, greeting)
        return hangup(env)

    @webhook("/voiceml/webhook/menu/<int:menu_id>")
    def menu(self, env, company, params, menu_id):
        menu = env["voiceml.menu"].search(
            [("id", "=", menu_id), ("company_id", "=", company.id)], limit=1
        )
        if not menu:
            return hangup(env)
        digit = params.get("Digits")
        if digit is not None:
            # the first match: a doubled key in the data must not fail the call
            option = menu.option_ids.filtered(lambda item: item.digit == digit)[:1]
            if option:
                return self._menu_destination(env, company, option, params)
        return menu._voiceml_document(company, invalid=digit is not None)

    def _menu_destination(self, env, company, option, params):
        option = option.sudo()  # user_id is a res.users link
        if option.user_id:
            if not option.user_id._voiceml_eligible(company):
                return hangup(env, env._("Sorry, this option is not available."))
            call = _call(env, params.get("CallSid"))
            if call:
                # the call is now this user's: to see, and to be told about
                call.user_id = option.user_id
            return self._dial_user(env, company, option.user_id)
        if option.phone:
            return response(E("Dial", E("Number", option.phone)))
        if option.submenu_id.company_id == company:
            return option.submenu_id._voiceml_document(company)
        if option.submenu_id:  # a menu of another company is never played
            return hangup(env, env._("Sorry, this option is not available."))
        return hangup(env)

    @webhook("/voiceml/webhook/agent/<int:agent_id>/done")
    def agent_done(self, env, company, params, agent_id):
        agent = env["voiceml.agent"].search(
            [("id", "=", agent_id), ("company_id", "=", company.id)], limit=1
        )
        call = _call(env, params.get("CallSid"))
        if not agent or not agent.active or not call or call.agent_id != agent:
            # an unknown or archived agent, or a call that is not this agent's
            return hangup(env, env._("Thank you for calling, goodbye."))
        if params.get("SessionStatus") == "failed" and not call.agent_outcome:
            _logger.warning(
                "Agent session of %s failed: %s", call.sid, params.get("ErrorCode", "")
            )
            call.agent_outcome = "error"
        try:  # this form value is already capped at 1600 characters
            handoff = validate(json.loads(params.get("HandoffData") or "null"), HANDOFF)
        except (ValueError, SchemaError, RecursionError):
            handoff = None
        # a transfer goes only to this agent's targets, in this company, who can
        # be rung on a phone or the browser phone
        target = agent.sudo().handoff_user_ids.filtered(
            lambda user: handoff
            and handoff.get("user_id") == user.id
            and company in user.company_ids
            and user._voiceml_reachable(company.sudo())
        )
        if not (handoff and handoff["action"] == "transfer" and target):
            return hangup(env, env._("Thank you for calling, goodbye."))
        call.handoff_target_id = target.id
        return self._dial_user(env, company, target)

    @webhook("/voiceml/webhook/voicemail")
    def voicemail(self, env, company, params):
        call = _call(env, params.get("CallSid"))
        if params.get("RecordingStatus") == "completed" and call:
            call._voiceml_store_audio("voicemail", params.get("RecordingSid"))
        if "RecordingStatus" in params:
            return None
        return hangup(env, env._("Thank you, goodbye."))

    @webhook("/voiceml/webhook/recording")
    def recording(self, env, company, params):
        call = _call(env, params.get("CallSid"))
        transferred = request.httprequest.args.get("part") == "transfer"
        if params.get("RecordingStatus") == "completed" and call:
            call._voiceml_store_audio(
                "transfer_recording" if transferred else "recording",
                params.get("RecordingSid"),
            )

    @webhook("/voiceml/webhook/transcription")
    def transcription(self, env, company, params):
        if params.get("TranscriptionStatus") != "completed":
            return None
        call = _call(env, params.get("CallSid"))
        if call and params.get("TranscriptionText"):
            call._voiceml_transcribe(params.get("TranscriptionText"))

    @webhook("/voiceml/webhook/call-status")
    def call_status(self, env, company, params):
        sid, status = params.get("CallSid", ""), params.get("CallStatus")
        if not CALL_SID.match(sid) or status not in STATUS_RANK:
            return None
        call = _call(env, sid)
        if (
            not call
            and params.get("Direction") == "inbound"
            and env["voiceml.number"].search(
                [("phone", "=", params.get("To", "")), ("company_id", "=", company.id)],
                limit=1,
            )
        ):
            call = env["voiceml.call"]._voiceml_log(
                company, sid, "inbound", params.get("From"), params.get("To"), call=call
            )
        if call:
            call._voiceml_status(params)
        else:
            _logger.info("Status for unknown call %s ignored", sid)
        if STATUS_RANK[status] == 4:
            # a caller who hangs up while on hold, or talking to a browser
            env["voiceml.phone.call"].sudo()._other_ended(company, sid)

    @webhook("/voiceml/webhook/amd")
    def amd(self, env, company, params):
        """AsyncAmdStatusCallback: hang up when a machine took an agent call."""
        call = _call(env, params.get("CallSid"))
        if call.agent_id and params.get("AnsweredBy", "").startswith(MACHINE_ANSWERS):
            call._voiceml_machine_answer()

    @webhook("/voiceml/webhook/caller-id")
    def caller_id(self, env, company, params):
        caller_id_id = request.httprequest.args.get("caller_id", "")
        caller_id = env["voiceml.caller.id"].search(
            [
                ("id", "=", int(caller_id_id) if RECORD_ID.match(caller_id_id) else 0),
                ("company_id", "=", company.id),
                ("state", "=", "pending"),
            ]
        )
        status = params.get("VerificationStatus")
        if caller_id and status in ("success", "failed"):
            remote_sid = params.get("OutgoingCallerIdSid", "")
            success = status == "success" and PHONE_SID.match(remote_sid)
            caller_id.write(
                {
                    "state": "validated" if success else "failed",
                    "sid": remote_sid if success else False,
                    "validation_code": False,
                }
            )


class VoiceMLAudio(http.Controller):
    @http.route(
        "/voiceml/audio/<int:call_id>/<any(recording,voicemail,transfer_recording,conference_recording):kind>",
        type="http",
        auth="user",
        methods=["GET"],
    )
    def audio(self, call_id, kind):
        call = request.env["voiceml.call"].browse(call_id).exists()
        if not call:
            raise request.not_found()
        call.check_access("read")
        recording_sid = call[f"{kind}_sid"]
        if not recording_sid:
            raise request.not_found()
        try:
            with client.client(call.company_id) as sdk:
                audio = sdk.recordings.get_audio(recording_sid)
        except UserError as exc:
            if isinstance(exc.__cause__, (voiceml.GoneError, voiceml.NotFoundError)):
                return self._plain(
                    request.env._("This recording is gone from the provider."), 410
                )
            _logger.warning("Recording %s not played: %s", recording_sid, exc)
            return self._plain(
                request.env._("The provider did not deliver this recording."), 502
            )
        # the client hands over the whole file, so its size is known only now
        if len(audio.content) > call._voiceml_max_recording_bytes():
            return self._plain(
                request.env._("This recording is too large to play here."), 413
            )
        return request.make_response(audio.content, [("Content-Type", "audio/wav")])

    def _plain(self, message, status):
        return request.make_response(
            message, [("Content-Type", "text/plain; charset=utf-8")], status=status
        )


class VoiceMLMessaging(http.Controller):
    @webhook("/voiceml/webhook/sms")
    def sms(self, env, company, params):
        env["voiceml.number"]._voiceml_receive_sms(company, params)
        return response()

    @http.route(
        "/voiceml/media/<int:company_id>/<string:sms_uuid>/<int:attachment_id>",
        type="http",
        auth="public",
        methods=["GET", "HEAD"],
        csrf=False,
        save_session=False,
    )
    def mms_media(self, company_id, sms_uuid, attachment_id, expires=None, token=None):
        company = request.env["res.company"].sudo().browse(company_id).exists()
        if (
            not company
            or not SMS_UUID.match(sms_uuid)
            or not company._voiceml_mms_token_valid(
                sms_uuid, attachment_id, expires, token
            )
        ):
            raise request.not_found()
        attachment = request.env["ir.attachment"].sudo().browse(attachment_id).exists()
        if (
            not attachment
            or attachment.type != "binary"
            or attachment.voiceml_sms_uuid != sms_uuid
        ):
            raise request.not_found()
        sms = request.env["sms.sms"].sudo().search([("uuid", "=", sms_uuid)], limit=1)
        if sms and attachment not in sms.voiceml_attachment_ids:
            raise request.not_found()
        mimetype = media_tools.resolved_mimetype(attachment.name, attachment.mimetype)
        if not mimetype or attachment.file_size > media_tools.MAX_MEDIA_BYTES:
            raise request.not_found()
        filename = (
            re.sub(r"[^A-Za-z0-9._-]+", "_", attachment.name or "").strip("._")
            or f"attachment-{attachment.id}"
        )[:100]
        stream = request.env["ir.binary"]._get_stream_from(
            attachment, "raw", filename=filename, mimetype=mimetype
        )
        size = stream.size if stream.size is not None else attachment.file_size
        if not size or size > media_tools.MAX_MEDIA_BYTES:
            raise request.not_found()
        stream.public = False
        return stream.get_response(
            as_attachment=False,
            content_security_policy="default-src 'none'",
            max_age=300,
        )

    @webhook("/voiceml/webhook/sms-status/<string:uuid>")
    def sms_status(self, env, company, params, uuid):
        status = params.get("MessageStatus") or params.get("SmsStatus")
        message_sid = params.get("MessageSid") or params.get("SmsSid") or ""
        if (
            not SMS_UUID.match(uuid)
            or not MESSAGE_SID.match(message_sid)
            or (status not in SMS_STATES and status not in SMS_ERRORS)
        ):
            return None
        # These technical records are administrator-only. The stored company and
        # provider SID keep the callback bound after the sms.sms row is deleted.
        tracker = (
            env["sms.tracker"]
            .sudo()
            .search(
                [
                    ("sms_uuid", "=", uuid),
                    ("voiceml_company_id", "=", company.id),
                    "|",
                    ("voiceml_sid", "=", message_sid),
                    ("voiceml_sid", "=", False),
                ],
                limit=1,
            )
        )
        if not tracker:
            return None
        if not tracker.voiceml_sid:
            tracker.voiceml_sid = message_sid
        tracker._voiceml_status(
            status, params.get("ErrorCode"), params.get("ErrorMessage")
        )
        env["sms.sms"].sudo().search(
            [("uuid", "=", uuid), ("to_delete", "=", False)]
        ).to_delete = True
