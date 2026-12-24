import base64
import hmac
import json
import logging
import re
import secrets
import time
from datetime import timedelta
from urllib.parse import urlsplit

import psycopg2
import voiceml
from voiceml.webhooks import validate_request

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.base.models.res_partner import _lang_get

from ..tools import client, profile
from ..tools.sms_api import SmsApiVoiceML
from ..tools.spoken import LANGUAGE_KEY, spoken_tag
from .voiceml_number import E164, PHONE_SID

_logger = logging.getLogger(__name__)

MAX_PARK_SLOTS = 20

ACCOUNT_SID = re.compile(r"^AC[0-9A-Za-z]{32}$")
HOSTNAME = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)
# the browser phone's access token: its lifetime, and what signs it
TOKEN_TTL = 3600
MMS_MEDIA_TTL = 3600
SIGNING_KEY_SID = re.compile(r"^SK[0-9a-fA-F]{32}$")
APP_SID = re.compile(r"^AP[0-9a-fA-F]{32}$")
# an Application SID as the provider's listings may give it (cf. the sync mixin)
LISTED_APP_SID = re.compile(r"^AP[0-9A-Za-z]{32}$")
MMS_TOKEN = re.compile(r"^[0-9a-f]{64}$")
APP_PATH = "/voiceml/webhook/phone/app"
TECHNICAL_USERS = ("user_voiceml_webhook", "user_voiceml_relay")
# where the API key and the LLM key are sent: as sensitive as the keys
ENDPOINT_FIELDS = (
    "voiceml_provider",  # changing it moves the API host to the profile's
    "voiceml_api_host",
    "voiceml_llm_url",
    # which model at that host receives the transcripts
    "voiceml_llm_model",
    "voiceml_relay_url",
    # whether call audio goes to the model API at all, and as what
    "voiceml_analyze_calls",
    "voiceml_speech_model",
)


def _encoded(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _plain_url(value, scheme):
    """True for scheme://host[/path] with no credentials, query or fragment."""
    parts = urlsplit(value or "")
    return bool(
        parts.scheme == scheme
        and parts.hostname
        and not (parts.username or parts.password or parts.query or parts.fragment)
    )


class ResCompany(models.Model):
    _inherit = "res.company"

    voiceml_provider = fields.Selection(
        [("voiceml", "VoiceTel"), ("twilio", "Twilio")],
        string="Voice Provider",
        default="voiceml",
        required=True,
    )
    voiceml_api_host = fields.Char(
        "API Host",
        compute="_compute_voiceml_api_host",
        store=True,
        readonly=False,
        help="Bare hostname of the REST API; requests always use https.",
    )
    # Not plain "Account SID": Odoo warns about two fields of a model with one
    # label, and mail and sms_twilio have theirs. The settings view shortens it.
    voiceml_account_sid = fields.Char(
        "Voice Provider Account SID", index="btree_not_null", copy=False
    )
    voiceml_api_key = fields.Char("API Key", groups="base.group_system", copy=False)
    voiceml_relay_url = fields.Char(
        "Relay URL", help="Public wss:// base URL of the voiceml_relay service."
    )
    voiceml_llm_url = fields.Char("LLM Base URL", help="OpenAI-compatible https URL.")
    voiceml_llm_model = fields.Char("LLM Model")
    voiceml_llm_key = fields.Char("LLM API Key", groups="base.group_system", copy=False)
    voiceml_analyze_calls = fields.Boolean("Transcribe and Summarize Recorded Calls")
    voiceml_speech_model = fields.Char("Speech-to-Text Model")
    voiceml_fetch_prices = fields.Boolean("Fetch Call Prices")
    voiceml_spoken_language = fields.Selection(
        _lang_get,
        "Spoken Language",
        help="The language callers hear the built-in prompts in, read by a voice "
        "of that language: Spanish, French, German, Portuguese (Brazil), Italian "
        "or Dutch. Any other language gets English prompts, read by the account's "
        "default voice. Empty: the company's own language (its contact's).",
    )
    voiceml_balance = fields.Char("Balance", readonly=True, copy=False)
    voiceml_transcribe_voicemail = fields.Boolean(
        "Transcribe Voicemail",
        help="Ask the provider to transcribe voicemail recordings (US English).",
    )
    voiceml_sms = fields.Boolean("Send SMS via the Voice Provider")
    voiceml_sms_number_id = fields.Many2one(
        "voiceml.number", "Default SMS Number", check_company=True
    )

    voiceml_sip_sync = fields.Selection(
        [("off", "Off"), ("hourly", "Every Hour"), ("daily", "Every Day")],
        "Load SIP Configuration",
        default="off",
        required=True,
        help="Bring what changed at the provider into Odoo by itself.",
    )
    voiceml_sip_synced_at = fields.Datetime(
        "SIP Configuration Loaded", readonly=True, copy=False
    )

    voiceml_phone_enabled = fields.Boolean(
        "Browser Phone", groups="base.group_system", copy=False
    )
    voiceml_signing_key_sid = fields.Char(
        "Signing Key SID", groups="base.group_system", copy=False
    )
    voiceml_signing_key_secret = fields.Char(
        "Signing Key Secret", groups="base.group_system", copy=False
    )
    voiceml_phone_app_sid = fields.Char(
        "TwiML App SID", groups="base.group_system", copy=False
    )
    voiceml_park_slots = fields.Integer(
        "Parking Slots",
        default=6,
        help="Slots any browser phone user of the company can park a call in, "
        "for another to pick it up. 0 turns parking off.",
    )
    voiceml_browser_recording = fields.Selection(
        [("off", "Off"), ("choice", "User's Choice"), ("always", "Always")],
        "Record Browser Calls",
        default="off",
        required=True,
        help="Off: the browser phone records nothing. User's Choice: a button "
        "starts and stops a recording. Always: every call placed or answered in "
        "the browser is recorded from the answer, and cannot be stopped.",
    )
    voiceml_phone_video = fields.Boolean(
        "Video Calls Between Colleagues",
        help="A Video call button beside a colleague in the browser phone. The "
        "two browsers exchange picture and sound directly, so a video call cannot "
        "be recorded. VoiceTel only; not offered to a company that always records.",
    )
    voiceml_recording_beep = fields.Boolean(
        "Tone When Recording Starts",
        default=True,
        help="Play a short tone to both parties when a recording starts, where "
        "the provider can.",
    )

    _voiceml_account_sid_uniq = models.Constraint(
        "UNIQUE (voiceml_account_sid)",
        "Each provider account can be linked to one company only.",
    )

    def _get_sms_api_class(self):
        self.ensure_one()
        return SmsApiVoiceML if self.voiceml_sms else super()._get_sms_api_class()

    @api.depends("voiceml_provider")
    def _compute_voiceml_api_host(self):
        for company in self:
            company.voiceml_api_host = profile.get(self.env, company.voiceml_provider)[
                "api_host"
            ]

    @api.constrains(
        "voiceml_account_sid",
        "voiceml_api_host",
        "voiceml_relay_url",
        "voiceml_llm_url",
    )
    def _check_voiceml_settings(self):
        for company in self:
            sid, host = company.voiceml_account_sid, company.voiceml_api_host
            if sid and not ACCOUNT_SID.fullmatch(sid):
                raise ValidationError(
                    self.env._(
                        "The Account SID is AC followed by 32 letters or digits."
                    )
                )
            if host and not HOSTNAME.fullmatch(host):
                raise ValidationError(
                    self.env._(
                        "The API host is a bare hostname, such as %s.",
                        "api.example.com",
                    )
                )
            if company.voiceml_relay_url and not _plain_url(
                company.voiceml_relay_url, "wss"
            ):
                raise ValidationError(self.env._("The relay URL must be a wss:// URL."))
            if company.voiceml_llm_url and not _plain_url(
                company.voiceml_llm_url, "https"
            ):
                raise ValidationError(
                    self.env._("The LLM base URL must be an https:// URL.")
                )

    @api.model
    def _voiceml_from_account_sid(self, account_sid):
        if not isinstance(account_sid, str) or not ACCOUNT_SID.fullmatch(account_sid):
            return self.browse()
        # one query for the search and the key the signature check needs
        return self.sudo().search_fetch(
            [("voiceml_account_sid", "=", account_sid)], ["voiceml_api_key"], limit=1
        )

    def _voiceml_signed_url(self, path, query_string=""):
        self.ensure_one()
        base = self.get_base_url().rstrip("/")
        if not base.startswith("https://"):
            return None
        return f"{base}{path}?{query_string}" if query_string else f"{base}{path}"

    def _voiceml_verify(self, url, params, signature):
        """Check X-Twilio-Signature against the API key; False on any doubt."""
        self.ensure_one()
        key = self.sudo().voiceml_api_key
        if not (url and key and isinstance(signature, str)) or len(signature) > 128:
            return False
        return validate_request(key, url, params, signature)

    def _voiceml_mms_token(self, sms_uuid, attachment_id, expires):
        key = self.sudo().voiceml_api_key
        if not key:
            return ""
        payload = f"mms:{self.id}:{sms_uuid}:{int(attachment_id)}:{int(expires)}"
        return hmac.new(key.encode(), payload.encode(), "sha256").hexdigest()

    def _voiceml_mms_media_url(self, sms_uuid, attachment_id, ttl=MMS_MEDIA_TTL):
        """A signed, expiring public URL the provider can fetch for one file."""
        self.ensure_one()
        expires = int(time.time()) + ttl
        base = self._voiceml_signed_url(
            f"/voiceml/media/{self.id}/{sms_uuid}/{attachment_id}"
        )
        token = self._voiceml_mms_token(sms_uuid, attachment_id, expires)
        if not (base and token):
            return None
        return f"{base}?expires={expires}&token={token}"

    def _voiceml_mms_token_valid(self, sms_uuid, attachment_id, expires, token):
        self.ensure_one()
        if not (
            isinstance(sms_uuid, str)
            and sms_uuid
            and isinstance(token, str)
            and MMS_TOKEN.fullmatch(token)
        ):
            return False
        try:
            expires = int(expires)
        except (TypeError, ValueError):
            return False
        if expires < int(time.time()):
            return False
        expected = self._voiceml_mms_token(sms_uuid, attachment_id, expires)
        return bool(expected and hmac.compare_digest(expected, token))

    def _voiceml_spoken_language(self):
        """The Odoo language callers hear, or None for English prompts."""
        self.ensure_one()
        company = self.sudo()
        code = company.voiceml_spoken_language or company.partner_id.lang
        # an installed language whose prompts the add-on translates
        if spoken_tag(code) and self.env["res.lang"]._get_data(code=code).code:
            return code
        return None

    def _voiceml_spoken(self, env=None):
        """``env`` (else this one) speaking to this company's callers.

        Its ``_`` translates into the company's spoken language, and each <Say>
        built from it with ``tools.spoken.say`` carries that language.
        """
        self.ensure_one()
        env = env if env is not None else self.env
        code = self._voiceml_spoken_language()
        context = dict(env.context, lang=code or "en_US")
        context[LANGUAGE_KEY] = spoken_tag(code)
        return env(context=context)

    def _voiceml_technical_env(self, xmlid):
        self.ensure_one()
        user = self.env.ref(f"voiceml_connector.{xmlid}")
        return self.env(
            user=user.id, su=False, context={"allowed_company_ids": [self.id]}
        )

    @api.model
    def _voiceml_sync_technical_users(self):
        companies = self.sudo().search([("active", "in", (True, False))])
        for xmlid in TECHNICAL_USERS:
            user = self.env.ref(f"voiceml_connector.{xmlid}", raise_if_not_found=False)
            if user:
                user.sudo().company_ids = companies

    def _voiceml_check_endpoints(self, changed):
        """Only system administrators may move where the keys are sent."""
        if changed and not (
            self.env.is_superuser() or self.env.user.has_group("base.group_system")
        ):
            raise AccessError(
                self.env._(
                    "Only system administrators can change the provider, the "
                    "API host, the LLM base URL, the relay URL and the "
                    "transcription of recorded calls."
                )
            )

    @api.model_create_multi
    def create(self, vals_list):
        self._voiceml_check_endpoints(
            any(vals.get(name) for vals in vals_list for name in ENDPOINT_FIELDS)
        )
        companies = super().create(vals_list)
        self._voiceml_sync_technical_users()
        return companies

    def write(self, vals):
        self._voiceml_check_endpoints(
            any(
                (company[name] or False) != (vals[name] or False)
                for name in ENDPOINT_FIELDS
                if name in vals
                for company in self
            )
        )
        if not self.env.context.get("voiceml_provider_checked"):
            self._voiceml_check_provider_switch(vals)
        return super().write(vals)

    def _voiceml_check_admin(self):
        if not self.env.user.has_group("voiceml_connector.group_voiceml_admin"):
            raise AccessError(self.env._("Only VoiceML administrators can do this."))

    def _voiceml_check_provider_switch(self, vals):
        """A new provider needs the new account's SID or key in the same save.

        The stored ones belong to the other company: the next request (a job
        every few minutes) would send them to the new provider's host.
        """
        provider = vals.get("voiceml_provider")
        if not provider:
            return
        for company in self.sudo():
            if company.voiceml_provider == provider or not company.voiceml_account_sid:
                continue
            sid = vals.get("voiceml_account_sid", company.voiceml_account_sid)
            key = vals.get("voiceml_api_key", company.voiceml_api_key)
            if sid == company.voiceml_account_sid and key == company.voiceml_api_key:
                raise UserError(
                    self.env._(
                        "Enter the Account SID and API key of the new voice provider "
                        "with it."
                    )
                )

    def _voiceml_check_account_admin(self):
        """The account itself, for a system administrator of this company."""
        self.ensure_one()
        if self.env.su:
            return
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(
                self.env._("Only system administrators can use the account.")
            )
        if self not in self.env.user.company_ids:
            raise AccessError(
                self.env._("You can only use the account of your own companies.")
            )

    def action_voiceml_balance(self):
        self.ensure_one()
        self._voiceml_check_account_admin()
        with client.client(self) as sdk:
            balance = sdk.balance.fetch()
        amount, currency = (
            str(balance.balance or "")[:20],
            str(balance.currency or "")[:3],
        )
        self.sudo().voiceml_balance = f"{amount} {currency}".strip()
        return self._voiceml_notify(self.env._("Balance: %s", self.voiceml_balance))

    def action_voiceml_sync(self):
        """Numbers, caller IDs, then apps and SIP; one sync of an account at once.

        Each listing is read whole, within ``MAX_PAGES``, before Odoo changes
        anything from it. The apps are mirrored last: the only step that
        creates something at the provider comes after every step that could
        still fail, and an app a failed run created is found again by its Voice
        URL instead of being created twice.
        """
        self.ensure_one()
        self._voiceml_check_account_admin()
        self._voiceml_account_lock()
        env = self.with_context(voiceml_sync=True).with_company(self).env
        pages = env["voiceml.sync.mixin"]._voiceml_pages
        with client.client(self) as sdk:
            remote = {
                n.sid: n
                for n in pages(sdk.incoming_phone_numbers, "incoming_phone_numbers")
                if PHONE_SID.fullmatch(n.sid or "")
                and E164.fullmatch(n.phone_number or "")
            }
            caller_ids = [
                c
                for c in pages(sdk.outgoing_caller_ids, "outgoing_caller_ids")
                if E164.fullmatch(c.phone_number or "")
            ]
            removed, added = self._voiceml_sync_numbers(env, remote)
            self._voiceml_sync_caller_ids(env, caller_ids)
            apps = env["voiceml.app"].search([("company_id", "=", self.id)])
            if apps:
                known = {
                    a.voice_url: a.sid
                    for a in pages(sdk.applications, "applications")
                    if getattr(a, "voice_url", None)
                    and LISTED_APP_SID.fullmatch(a.sid or "")
                }
                for app in apps:
                    app._voiceml_mirror(sdk, known)
        message = self.env._(
            "Synced %(apps)s apps and %(numbers)s numbers (%(added)s new).",
            apps=len(apps),
            numbers=len(remote),
            added=added,
        )
        if removed:
            message += " " + self.env._(
                "Removed numbers no longer on the account: %s", ", ".join(removed)
            )
        sticky = bool(removed)
        try:
            summary, failed = self._voiceml_sip_summary(self._voiceml_load_sip())
        except UserError as exc:
            summary, failed = exc.args[0], True
        return self._voiceml_notify(f"{message}\n{summary}", sticky=sticky or failed)

    @api.model
    def _voiceml_sip_kinds(self):
        """The synced SIP models, each after those its records point at."""
        return [
            "voiceml.sip.credential.list",
            "voiceml.sip.credential",
            "voiceml.sip.ip.list",
            "voiceml.sip.ip.address",
            "voiceml.sip.domain",
            "voiceml.sip.ip.record",
            "voiceml.sip.source.mapping",
            "voiceml.connection.policy",
            "voiceml.connection.policy.target",
            "voiceml.byoc.trunk",
        ]

    def _voiceml_account_lock(self):
        """One Sync Account of an account at a time; two would create apps twice."""
        self.env.cr.execute(
            "SELECT pg_try_advisory_xact_lock(hashtext(%s))",
            [f"voiceml_account_sync:{self.id}"],
        )
        if not self.env.cr.fetchone()[0]:
            raise UserError(self.env._("The account is being synced already."))

    def _voiceml_sync_lock(self):
        """One load of an account at a time; two would create everything twice."""
        self.env.cr.execute(
            "SELECT pg_try_advisory_xact_lock(hashtext(%s))",
            [f"voiceml_sip_load:{self.id}"],
        )
        if not self.env.cr.fetchone()[0]:
            raise UserError(
                self.env._("The SIP configuration is being loaded already.")
            )

    def action_voiceml_load_sip(self):
        """Make Odoo's copy of the account's SIP configuration the provider's."""
        self.ensure_one()
        self._voiceml_check_admin()
        self.check_access("read")
        message, failed = self._voiceml_sip_summary(self._voiceml_load_sip())
        action = self._voiceml_notify(message, sticky=failed)
        if failed:
            action["params"]["type"] = "warning"
        action["params"]["next"] = {"type": "ir.actions.client", "tag": "soft_reload"}
        return action

    def _voiceml_load_sip(self):
        """Load every kind, and note how it went; return the report's lines.

        A kind that cannot be loaded keeps what Odoo has of it and does not stop the
        others, unless the account cannot be asked at all.
        """
        self.ensure_one()
        self._voiceml_sync_lock()
        Sync = self.env["voiceml.sip.sync"].sudo()
        lines = Sync
        for sequence, kind in enumerate(self._voiceml_sip_kinds()):
            Kind, counts, error = self.env[kind], (0, 0, 0), False
            try:
                with (
                    self.env.cr.savepoint(),
                    client.client(self, voice=Kind._voiceml_voice) as sdk,
                ):
                    counts = Kind._voiceml_load(self, sdk)
            except UserError as exc:
                if isinstance(
                    exc.__cause__,
                    (voiceml.AuthenticationError, voiceml.APIConnectionError),
                ):
                    raise
                error = exc.args[0]
            except ValidationError as exc:
                error = exc.args[0]
            except (psycopg2.IntegrityError, psycopg2.DataError) as exc:
                # what the provider sent cannot be stored: the other kinds still load
                diag = getattr(exc, "diag", None)
                error = self.env._(
                    "Odoo could not store what the provider sent: %s",
                    (diag and diag.message_primary) or str(exc).splitlines()[0],
                )
            lines |= Sync._note(self, kind, sequence, counts, error)
        # found by SID, and the trunks came after the domains
        self.env["voiceml.sip.domain"].invalidate_model(["byoc_trunk_id"])
        self.sudo().voiceml_sip_synced_at = fields.Datetime.now()
        return lines

    def _voiceml_sip_summary(self, lines):
        """What to tell the user of a load, and whether some of it failed."""
        message = self.env._(
            "SIP configuration loaded: %(added)s added, %(changed)s changed, "
            "%(removed)s removed.",
            added=sum(lines.mapped("added")),
            changed=sum(lines.mapped("changed")),
            removed=sum(lines.mapped("removed")),
        )
        failed = lines.filtered("error")
        for line in failed:
            message += "\n" + self.env._(
                "Not loaded: %(kind)s. %(error)s", kind=line.name, error=line.error
            )
        return message, bool(failed)

    @api.model
    def _cron_voiceml_load_sip(self):
        """Load the companies that asked for it. A company that fails is noted in
        its report and does not stop the next one."""
        yesterday = fields.Datetime.now() - timedelta(hours=23)
        for company in self.search(
            [
                ("voiceml_account_sid", "!=", False),
                "|",
                ("voiceml_sip_sync", "=", "hourly"),
                "&",
                ("voiceml_sip_sync", "=", "daily"),
                "|",
                ("voiceml_sip_synced_at", "=", False),
                ("voiceml_sip_synced_at", "<", yesterday),
            ]
        ):
            try:
                with self.env.cr.savepoint():
                    company.with_company(company)._voiceml_load_sip()
                continue
            except UserError as exc:
                _logger.info("SIP configuration of company %s: %s", company.id, exc)
                error = exc.args[0]
            except Exception:
                _logger.exception("SIP configuration of company %s", company.id)
                error = self.env._("Something went wrong; the server's log says what.")
            for sequence, kind in enumerate(company._voiceml_sip_kinds()):
                self.env["voiceml.sip.sync"]._note(
                    company, kind, sequence, (0, 0, 0), error
                )

    def action_voiceml_extensions(self, quiet=True):
        """The extensions, with who is registered now where the provider says it."""
        self.ensure_one()
        self._voiceml_check_admin()
        self.check_access("read")
        shown = profile.get(self.env, self.sudo().voiceml_provider)["sip_devices"]
        if shown:
            try:
                with client.client(self) as sdk:
                    self.env["voiceml.sip.credential"]._voiceml_refresh(self, sdk)
            except UserError:
                # the list is of use without it; the button says what is wrong
                if not quiet:
                    raise
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "voiceml_connector.action_voiceml_sip_extension"
        )
        action["context"] = {"voiceml_registrations": shown}
        action["target"] = "main"
        return action

    def _voiceml_sync_numbers(self, env, remote):
        local = env["voiceml.number"].search([("company_id", "=", self.id)])
        gone = local.filtered(lambda n: not n.ignored and n.sid not in remote)
        removed = gone.mapped("phone")
        gone.unlink()
        by_sid = {n.sid: n for n in local - gone}
        added = 0
        for sid, item in remote.items():
            caps = item.capabilities
            values = {
                "phone": item.phone_number,
                "friendly_name": (item.friendly_name or "")[:64],
                "voiceml_sms_capable": bool(caps and caps.sms),
                "voiceml_mms_capable": bool(caps and caps.mms),
                "voiceml_capabilities_synced": caps is not None,
            }
            number = by_sid.get(sid)
            if not number:
                env["voiceml.number"].create(
                    {**values, "sid": sid, "company_id": self.id}
                )
                added += 1
            elif not number.ignored and any(number[k] != v for k, v in values.items()):
                number.write(values)
        return removed, added

    def _voiceml_sync_caller_ids(self, env, external):
        CallerId = env["voiceml.caller.id"]
        numbers = env["voiceml.number"].search([("company_id", "=", self.id)])
        local = {c.phone: c for c in CallerId.search([("company_id", "=", self.id)])}
        wanted = {n.phone: ("did", n.sid) for n in numbers}
        wanted.update({c.phone_number: ("external", c.sid) for c in external})
        for phone, (kind, sid) in wanted.items():
            values = {
                "kind": kind,
                "sid": sid,
                "state": "validated",
                "validation_code": False,
            }
            caller_id = local.get(phone)
            if not caller_id:
                CallerId.create({**values, "phone": phone, "company_id": self.id})
            elif any(caller_id[k] != v for k, v in values.items()):
                caller_id.write(values)
        stale = [
            c
            for phone, c in local.items()
            if phone not in wanted and c.state == "validated"
        ]
        CallerId.browse([c.id for c in stale]).unlink()

    def _voiceml_notify(self, message, sticky=False):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"message": message, "sticky": sticky, "type": "info"},
        }

    @api.constrains("voiceml_park_slots")
    def _check_voiceml_park_slots(self):
        for company in self:
            if not 0 <= company.voiceml_park_slots <= MAX_PARK_SLOTS:
                raise ValidationError(
                    self.env._(
                        "A company has between 0 and %s parking slots.",
                        MAX_PARK_SLOTS,
                    )
                )

    @api.constrains("voiceml_signing_key_sid", "voiceml_phone_app_sid")
    def _check_voiceml_phone(self):
        for company in self.sudo():
            key = company.voiceml_signing_key_sid
            app = company.voiceml_phone_app_sid
            if (key and not SIGNING_KEY_SID.fullmatch(key)) or (
                app and not APP_SID.fullmatch(app)
            ):
                raise ValidationError(
                    self.env._(
                        "The signing key SID is SK and the TwiML App SID is AP, "
                        "each followed by 32 hexadecimal digits."
                    )
                )

    def _voiceml_phone_configured(self):
        self.ensure_one()
        company = self.sudo()
        return bool(
            company.voiceml_account_sid
            and SIGNING_KEY_SID.fullmatch(company.voiceml_signing_key_sid or "")
            and (company.voiceml_signing_key_secret or "").strip()
            and APP_SID.fullmatch(company.voiceml_phone_app_sid or "")
        )

    @api.model
    def _voiceml_phone_sdks(self):
        """The providers whose browser SDK is installed; add-ons add theirs."""
        return {"voiceml"}

    def _voiceml_phone_ready(self):
        """Whether this company's users register a browser phone."""
        self.ensure_one()
        return bool(
            self.sudo().voiceml_phone_enabled
            and self.sudo().voiceml_provider in self._voiceml_phone_sdks()
            and self._voiceml_phone_configured()
            and self._voiceml_signed_url(APP_PATH)
        )

    def _voiceml_phone_video(self):
        """Whether colleagues may place video calls. A recorded call has no video."""
        company = self.ensure_one().sudo()
        return bool(
            company.voiceml_phone_video
            and profile.get(self.env, company.voiceml_provider)["video_calls"]
            and company.voiceml_browser_recording != "always"
            and company._voiceml_phone_ready()
        )

    def _voiceml_phone_token(self, identity, params=None, ttl=TOKEN_TTL):
        """An access token for ``identity``, signed with the company's signing key.

        ``params`` reach the TwiML App with every call placed with the token, and
        win over what the browser sends under the same names.
        """
        self.ensure_one()
        company = self.sudo()
        key = company.voiceml_signing_key_sid
        now = int(time.time())
        segments = (
            {"alg": "HS256", "typ": "JWT", "cty": "twilio-fpa;v=1"},
            {
                "iss": key,
                "sub": company.voiceml_account_sid,
                "iat": now,
                "exp": now + ttl,
                "jti": f"{key}-{secrets.token_hex(16)}",
                "grants": {
                    "identity": identity,
                    "voice": {
                        "incoming": {"allow": True},
                        "outgoing": {
                            "application_sid": company.voiceml_phone_app_sid,
                            **({"params": params} if params else {}),
                        },
                    },
                },
            },
        )
        claims = ".".join(
            _encoded(json.dumps(segment).encode()) for segment in segments
        )
        signature = hmac.digest(
            company.voiceml_signing_key_secret.strip().encode(),
            claims.encode(),
            "sha256",
        )
        return f"{claims}.{_encoded(signature)}"
