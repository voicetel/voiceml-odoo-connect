import inspect
import json
import logging
import re
from xml.etree import ElementTree as ET

import voiceml

from odoo import Command, http
from odoo.exceptions import LockError, UserError
from odoo.http import request
from odoo.sql_db import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY
from odoo.tools.safe_eval import safe_eval

from ..models.res_users import IDENTITY
from ..models.sms import SMS_ERRORS, SMS_STATES
from ..models.voiceml_app import MAX_DOCUMENT, render_markup
from ..models.voiceml_call import CALL_SID, MACHINE_ANSWERS, STATUS_RANK, _validated_in
from ..models.voiceml_menu import MAX_SILENT
from ..models.voiceml_number import (
    E164,
    MESSAGE_SID,
    PHONE_SID,
    default_closed_message,
    default_ring_greeting,
)
from ..tools import audio as audio_tools
from ..tools import client
from ..tools import media as media_tools
from ..tools.jsonschema import SchemaError, validate
from ..tools.markup import E, clean, response
from ..tools.media import MediaRetry
from ..tools.spoken import say, spoken_text

_logger = logging.getLogger(__name__)
PARAM_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,40}$")
SIP_URI = re.compile(
    r"^sip:([^@\s:;?]+)@([A-Za-z0-9.-]+)(?::[0-9]{1,5})?(?:;[^?\s]*)?(?:\?\S*)?$"
)
# Twilio and VoiceTel ring at most ten nouns of any kind in one <Dial>
MAX_DIAL_LEGS = 10
SMS_UUID = re.compile(r"^[0-9a-f]{32}$")
SIP_DOMAIN_SID = re.compile(r"^SD[0-9a-fA-F]{32}$")
RECORD_ID = re.compile(r"^[0-9]{1,9}$")  # ASCII digits only, unlike str.isdigit
MAX_PARAMS = 100
MAX_VALUE = 1600  # the longest concatenated SMS body
# reject oversized webhook forms before form parsing and signature work
MAX_WEBHOOK_BYTES = 64 * 1024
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
        # characters XML 1.0 cannot carry: a markup app would render them
        key: clean(value)[: MAX_VALUES.get(key, MAX_VALUE)]
        for key, value in list(form.items())[:MAX_PARAMS]
        if PARAM_NAME.fullmatch(key)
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
            length = raw.content_length
            if length is not None and length > MAX_WEBHOOK_BYTES:
                return request.make_response("", status=413)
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
            # what callers hear is in the company's spoken language
            env = company._voiceml_spoken(
                company._voiceml_technical_env("user_voiceml_webhook")
            )
            args = {key: kwargs[key] for key in path_args}
            try:
                with env.cr.savepoint():
                    result = handler(self, env, env.company, _params(), **args)
            except (LockError, MediaRetry):
                # Contention and temporary media failures are retryable; never
                # commit a partial post before asking the provider to retry.
                env.transaction.clear()
                request.env.transaction.clear()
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
            max_content_length=MAX_WEBHOOK_BYTES,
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
    return response(say(env, text) if text else None, E("Hangup"))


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
            # retry: nothing has been asked of the provider yet
            call = env["voiceml.call"]._voiceml_log(
                company,
                sid,
                "inbound",
                params.get("From"),
                number.phone,
                retry=True,
                **values,
            )
            if call and number.call_record:
                if number.target_model_id:
                    call._voiceml_link_record(number, sudo=True)
                else:
                    # Existing configurations and a removed model can leave
                    # a missing target. Keep routing the inbound call.
                    _logger.warning(
                        "Skipping call record for number %s: missing target model",
                        number.id,
                    )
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
            # the members are kept on the call: each may see it and its voicemail,
            # also one in Do Not Disturb or without a phone, who is not rung
            # (the webhook user has no access to res.users)
            members = configured.filtered(
                lambda member: member._voiceml_eligible(company.sudo())
            )
            call = log().sudo()
            if call and not call.ring_user_ids and members:
                call.ring_user_ids = [Command.set(members.ids)]
            return self._dial_group(env, company, number)
        return hangup(env, env._("Sorry, this number cannot take calls right now."))

    def _sip_identity_user(self, env, company, value):
        """Resolve a browser identity without relying on the webhook user's groups."""
        match = IDENTITY.fullmatch(value or "")
        if not match:
            return env["res.users"]
        namespace = env["res.users"]._voiceml_phone_namespace(company)
        if (
            match.group(1) != namespace.split("_")[1]
            or int(match.group(2)) != company.id
        ):
            return env["res.users"]
        user = env["res.users"].sudo().browse(int(match.group(3))).exists()
        if not (
            user
            and user.active
            and not user.share
            and company in user.company_ids
            and user.with_user(user).has_group("voiceml_connector.group_voiceml_user")
        ):
            return env["res.users"]
        return user

    def _sip_credential(self, env, company, value):
        """Find a credential by its SIP user and domain in this company."""
        match = SIP_URI.fullmatch(value or "")
        if not match:
            return env["voiceml.sip.credential"]
        username, domain_name = match.groups()
        credentials = (
            env["voiceml.sip.credential"]
            .sudo()
            .search([("username", "=", username), ("company_id", "=", company.id)])
        )
        return credentials.filtered(
            lambda credential: any(
                domain.domain_name.lower() == domain_name.lower()
                for domain in credential.register_domain_ids
            )
        )[:1]

    def _sip_caller(self, env, company, params):
        """The extension placing this call, and the domain the call arrived on.

        The domain is the one the provider names, never the host in ``From``,
        which the caller writes. Of ``From`` only the user is read, and it must
        name one credential of the domain's lists for calls.
        """
        Credential = env["voiceml.sip.credential"].sudo()
        Domain = env["voiceml.sip.domain"].sudo()
        domain_sid = params.get("SipDomainSid", "")
        match = SIP_URI.fullmatch(params.get("From", ""))
        if not SIP_DOMAIN_SID.fullmatch(domain_sid) or not match:
            return Credential, Domain
        domain = Domain.search(
            [("sid", "=", domain_sid), ("company_id", "=", company.id)], limit=1
        )
        if not domain:
            return Credential, Domain
        credentials = Credential.search(
            [
                ("username", "=", match.group(1)),
                ("company_id", "=", company.id),
                ("credential_list_id", "in", domain.call_credential_list_ids.ids),
            ]
        )
        # two lists with the same user name: which one authenticated is unknown
        if len(credentials) != 1 or domain not in credentials._voiceml_call_domains(
            company
        ):
            return Credential, Domain
        return credentials, domain

    def _sip_caller_id(self, env, company, user):
        """The user's validated caller ID, or the company's validated default."""
        caller_id = user.sudo().voiceml_caller_id_id
        if not _validated_in(caller_id, company):
            caller_id = (
                env["voiceml.caller.id"]
                .sudo()
                .search(
                    [
                        ("company_id", "=", company.id),
                        ("state", "=", "validated"),
                        ("is_default", "=", True),
                    ],
                    limit=1,
                )
            )
        return (
            caller_id if _validated_in(caller_id, company) else env["voiceml.caller.id"]
        )

    def _sip_record_attributes(self, company):
        if company.sudo().voiceml_browser_recording == "always":
            return {
                "record": "record-from-answer",
                "recordingStatusCallback": recording_callback(company),
            }
        return {}

    def _dial_sip_number(self, env, company, destination, caller_id):
        status = company._voiceml_signed_url("/voiceml/webhook/call-status")
        if not status:
            return hangup(
                env, env._("Odoo's base URL must use https for the voice provider.")
            )
        return response(
            E(
                "Dial",
                E(
                    "Number",
                    destination,
                    statusCallback=status,
                    statusCallbackEvent="initiated completed",
                ),
                action=status,
                callerId=caller_id.phone,
                **self._sip_record_attributes(company),
            )
        )

    def _dial_sip_extension(
        self, env, company, extension, caller_id, domain_name=False
    ):
        domains = extension._voiceml_call_domains(company)
        if domain_name:
            domains = domains.filtered(
                lambda domain: domain.domain_name.lower() == domain_name.lower()
            )
        domain = domains[:1]
        if not domain:
            return hangup(env)
        uri = f"sip:{extension.username}@{domain.domain_name}"
        if extension.user_id:
            return self._dial_user(
                env,
                company,
                extension.user_id,
                caller_id=caller_id.phone,
                events=company._voiceml_signed_url("/voiceml/webhook/call-status"),
                record=company.sudo().voiceml_browser_recording == "always",
                recording_url=recording_callback(company),
                extension=extension,
                sip_uri=uri,
            )
        status = company._voiceml_signed_url("/voiceml/webhook/call-status")
        if not status:
            return hangup(
                env, env._("Odoo's base URL must use https for the voice provider.")
            )
        return response(
            E(
                "Dial",
                E(
                    "Sip",
                    uri,
                    statusCallback=status,
                    statusCallbackEvent="initiated completed",
                ),
                timeout=20,
                action=status,
                callerId=caller_id.phone,
                **self._sip_record_attributes(company),
            )
        )

    def _sip_destination(self, env, company, raw_to):
        """Resolve a destination without logging or dialing anything."""
        if raw_to.startswith("tel:"):
            raw_to = raw_to[4:]
        target_user = env["res.users"]
        target_extension = env["voiceml.sip.credential"]
        target_domain = False
        destination = False
        if raw_to.startswith("client:"):
            target_user = self._sip_identity_user(env, company, raw_to)
            if not target_user or not target_user._voiceml_reachable(company):
                return None
            return destination, target_user, target_extension, target_domain
        match = SIP_URI.fullmatch(raw_to)
        if not match:
            try:
                destination = env["voiceml.call"]._voiceml_destination(raw_to)
            except UserError:
                return None
            return destination, target_user, target_extension, target_domain
        username, domain_name = match.groups()
        target_domain = domain_name
        if E164.fullmatch(username):
            if (
                not env["voiceml.sip.domain"]
                .sudo()
                .search_count(
                    [
                        ("company_id", "=", company.id),
                        ("domain_name", "=", domain_name.lower()),
                    ]
                )
            ):
                return None
            destination = username
            return destination, target_user, target_extension, target_domain
        target_extension = self._sip_credential(env, company, raw_to)
        if not target_extension or not target_extension._voiceml_call_domains(
            company
        ).filtered(lambda domain: domain.domain_name.lower() == domain_name.lower()):
            return None
        if target_extension.user_id:
            target_user = target_extension.user_id
            if not target_user._voiceml_eligible(company) or not target_user.with_user(
                target_user
            ).has_group("voiceml_connector.group_voiceml_user"):
                return None
        return destination, target_user, target_extension, target_domain

    @webhook("/voiceml/webhook/sip")
    def sip(self, env, company, params):
        """Route a registered extension's call to a number, extension or colleague."""
        if not CALL_SID.fullmatch(params.get("CallSid", "")):
            return hangup(env)
        caller, domain = self._sip_caller(env, company, params)
        if not caller or not caller.user_id:
            return hangup(env)
        if not caller._voiceml_trusted_caller(domain):
            return hangup(env)
        user = caller.user_id
        if not user._voiceml_eligible(company) or not user.with_user(user).has_group(
            "voiceml_connector.group_voiceml_user"
        ):
            return hangup(env)
        caller_id = self._sip_caller_id(env, company, user)
        if not caller_id or not company._voiceml_signed_url(
            "/voiceml/webhook/call-status"
        ):
            return hangup(
                env,
                env._(
                    "Sync a number, choose a caller ID and use an https base URL first."
                ),
            )
        resolved = self._sip_destination(env, company, params.get("To", ""))
        if resolved is None:
            return hangup(env)
        destination, target_user, target_extension, target_domain = resolved
        if destination and not E164.fullmatch(destination):
            return hangup(env)
        partner = target_user.partner_id if target_user else self.env["res.partner"]
        if not target_user and destination:
            partner = env["voiceml.call"]._voiceml_partner(destination)
            if not partner:
                partner = (
                    env["res.partner"]
                    .sudo()
                    .create({"name": destination, "phone": destination})
                )
        values = {"user_id": user.id, "partner_id": partner.id if partner else False}
        if target_user:
            values["peer_user_id"] = target_user.id
        call = env["voiceml.call"]._voiceml_log(
            company,
            params["CallSid"],
            "outbound",
            caller_id.phone,
            destination,
            retry=True,
            **values,
        )
        if not call:
            return hangup(env)
        if destination:
            return self._dial_sip_number(env, company, destination, caller_id)
        if target_extension:
            return self._dial_sip_extension(
                env, company, target_extension, caller_id, target_domain
            )
        if target_user:
            return self._dial_user(
                env,
                company,
                target_user,
                caller_id=caller_id.phone,
                events=company._voiceml_signed_url("/voiceml/webhook/call-status"),
                record=company.sudo().voiceml_browser_recording == "always",
                recording_url=recording_callback(company),
            )
        return hangup(env)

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
        extension=None,
        sip_uri=False,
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
        extension = extension or (not video and user._voiceml_extension(company))
        uri = sip_uri or (extension._voiceml_sip_uri(company) if extension else False)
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
        message = spoken_text(env, number.closed_message, default_closed_message)
        return response(say(env, message[:500]), E("Hangup"))

    def _dial_group(self, env, company, number):
        """Every member at once, on their browser phone, extension and phone.

        Both providers ring at most ten nouns in one <Dial>, whatever their kind,
        and refuse more. A group has at most ten members: each gets a first leg,
        then the others' further legs fill what room is left.
        """
        company = company.sudo()
        members = number.sudo().ring_user_ids.filtered(
            lambda member: member._voiceml_reachable(company)
        )
        if not members:
            greeting = spoken_text(env, number.ring_greeting, default_ring_greeting)
            return self._voicemail_document(env, company, greeting)
        action = company._voiceml_signed_url(f"/voiceml/webhook/ring/dial/{number.id}")
        per_member = []
        for member in members:
            screen = (
                member.voiceml_screen
                and company._voiceml_signed_url(f"/voiceml/webhook/screen/{member.id}")
            ) or None
            own = []
            identity = member._voiceml_browser_client(company)
            if identity:
                own.append(E("Client", identity, url=screen))
            extension = member._voiceml_extension(company)
            uri = extension._voiceml_sip_uri(company) if extension else False
            if uri:
                own.append(E("Sip", uri, url=screen))
            if member.voiceml_phone:
                own.append(E("Number", member.voiceml_phone, url=screen))
            per_member.append(own)
        # chosen round by round, first legs for everyone, within the limit; kept
        # in each member's order
        chosen = set()
        rounds = max(map(len, per_member), default=0)
        for index in range(rounds):
            for own in per_member:
                if index < len(own) and len(chosen) < MAX_DIAL_LEGS:
                    chosen.add(id(own[index]))
        legs = [leg for own in per_member for leg in own if id(leg) in chosen]
        return response(E("Dial", *legs, timeout=number.ring_timeout, action=action))

    def _voicemail_document(self, env, company, greeting):
        url = company._voiceml_signed_url("/voiceml/webhook/voicemail")
        record = {"maxLength": 120, "action": url, "recordingStatusCallback": url}
        if company.sudo().voiceml_transcribe_voicemail:
            record["transcribe"] = True
            record["transcribeCallback"] = company._voiceml_signed_url(
                "/voiceml/webhook/transcription"
            )
        return response(say(env, greeting[:500]), E("Record", **record))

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
        except (LockError, MediaRetry, *PG_CONCURRENCY_EXCEPTIONS_TO_RETRY):
            # Retryable conditions must reach the outer handler (503), or Odoo,
            # which runs the request again in a fresh transaction.
            raise
        except Exception:
            _logger.exception("App %s failed", app.id)
            return hangup(env)

    def _run_app(self, env, app, params):
        if app.app_type == "markup":
            xml = render_markup(app.markup, params)
            if xml is None:
                _logger.warning(
                    "App %s rendered more than %s bytes", app.id, MAX_DOCUMENT
                )
                return hangup(env)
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
        document = response(*verbs)
        if len(document) > MAX_DOCUMENT:
            _logger.warning("App %s returned more than %s bytes", app.id, MAX_DOCUMENT)
            return hangup(env)
        return document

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
                "Gather", say(env, prompt[:300]), numDigits=1, timeout=10, action=url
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
            greeting = spoken_text(env, number.ring_greeting, default_ring_greeting)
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
            # back to the menu when nobody takes the call
            action = company._voiceml_signed_url(
                f"/voiceml/webhook/menu/{option.menu_id.id}/dialed"
            )
            return response(E("Dial", E("Number", option.phone), action=action))
        if option.submenu_id.company_id == company:
            return option.submenu_id._voiceml_document(company)
        if option.submenu_id:  # a menu of another company is never played
            return hangup(env, env._("Sorry, this option is not available."))
        if option.action == "hangup":
            return hangup(env)
        # its user was deleted: the key is not offered any more
        return option.menu_id._voiceml_document(company, invalid=True)

    @webhook("/voiceml/webhook/menu/<int:menu_id>/dialed")
    def menu_dialed(self, env, company, params, menu_id):
        """A number a menu dialed: the menu again when it did not answer."""
        menu = env["voiceml.menu"].search(
            [("id", "=", menu_id), ("company_id", "=", company.id)], limit=1
        )
        status = params.get("DialCallStatus")
        unanswered = status in ("no-answer", "busy", "failed") or (
            status == "completed" and params.get("DialBridged") == "false"
        )
        if not menu or not unanswered:
            # talked, or the caller hung up: nothing more to say
            return hangup(env)
        return menu._voiceml_document(
            company, notice=env._("Sorry, that number did not answer.")
        )

    @webhook("/voiceml/webhook/menu/<int:menu_id>/silent/<int:attempt>")
    def menu_silent(self, env, company, params, menu_id, attempt):
        """The caller pressed nothing: the menu again, then goodbye."""
        menu = env["voiceml.menu"].search(
            [("id", "=", menu_id), ("company_id", "=", company.id)], limit=1
        )
        if not menu or attempt >= MAX_SILENT:
            return hangup(env, env._("Goodbye."))
        return menu._voiceml_document(company, silent=attempt)

    @webhook("/voiceml/webhook/agent/<int:agent_id>/done")
    def agent_done(self, env, company, params, agent_id):
        agent = env["voiceml.agent"].search(
            [("id", "=", agent_id), ("company_id", "=", company.id)], limit=1
        )
        call = _call(env, params.get("CallSid"))
        if not agent or not agent.active or not call or call.agent_id != agent:
            # an unknown or archived agent, or a call that is not this agent's
            return hangup(env, env._("Thank you for calling, goodbye."))
        # a session the relay only saw disconnect failed, if the provider says so
        failed = params.get("SessionStatus") == "failed"
        if failed and not call._voiceml_agent_settled():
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
        self._call_status(env, company, params)
        # It is also the <Dial action> of SIP numbers and extensions: the caller
        # may still be on the line. An empty answer there is a document error
        # (12100) and the provider plays its application error; hang up instead.
        if "DialCallStatus" in params:
            return hangup(env)
        return None

    def _call_status(self, env, company, params):
        sid, status = params.get("CallSid", ""), params.get("CallStatus")
        if not CALL_SID.fullmatch(sid) or status not in STATUS_RANK:
            return None
        call = _call(env, sid) or _call(env, params.get("ParentCallSid"))
        if (
            not call
            and params.get("Direction") == "inbound"
            and env["voiceml.number"].search(
                [("phone", "=", params.get("To", "")), ("company_id", "=", company.id)],
                limit=1,
            )
        ):
            call = env["voiceml.call"]._voiceml_log(
                company,
                sid,
                "inbound",
                params.get("From"),
                params.get("To"),
                call=call,
                retry=True,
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
                (
                    "id",
                    "=",
                    int(caller_id_id) if RECORD_ID.fullmatch(caller_id_id) else 0,
                ),
                ("company_id", "=", company.id),
                ("state", "=", "pending"),
            ]
        )
        status = params.get("VerificationStatus")
        if caller_id and status in ("success", "failed"):
            remote_sid = params.get("OutgoingCallerIdSid", "")
            success = status == "success" and PHONE_SID.fullmatch(remote_sid)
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
                content = audio_tools.fetch(
                    sdk, recording_sid, call._voiceml_max_recording_bytes()
                )
        except UserError as exc:
            if isinstance(exc.__cause__, (voiceml.GoneError, voiceml.NotFoundError)):
                return self._plain(
                    request.env._("This recording is gone from the provider."), 410
                )
            _logger.warning("Recording %s not played: %s", recording_sid, exc)
            return self._plain(
                request.env._("The provider did not deliver this recording."), 502
            )
        if content is None:
            return self._plain(
                request.env._("This recording is too large to play here."), 413
            )
        return request.make_response(content, [("Content-Type", "audio/wav")])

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
            or not SMS_UUID.fullmatch(sms_uuid)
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
            not SMS_UUID.fullmatch(uuid)
            or not MESSAGE_SID.fullmatch(message_sid)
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
