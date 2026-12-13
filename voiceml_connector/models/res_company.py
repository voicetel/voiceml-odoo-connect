import logging
import re
from urllib.parse import urlsplit

from voiceml.webhooks import validate_request

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..tools import client, profile
from ..tools.sms_api import SmsApiVoiceML
from .voiceml_number import E164, PHONE_SID
from .voiceml_sip import CREDENTIAL_SID, DOMAIN_SID, LIST_SID, USERNAME

_logger = logging.getLogger(__name__)

ACCOUNT_SID = re.compile(r"^AC[0-9A-Za-z]{32}$")
HOSTNAME = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)
TECHNICAL_USERS = ("user_voiceml_webhook", "user_voiceml_relay")
# where the API key and the LLM key are sent: as sensitive as the keys
ENDPOINT_FIELDS = (
    "voiceml_provider",  # changing it moves the API host to the profile's
    "voiceml_api_host",
    "voiceml_llm_url",
    "voiceml_relay_url",
)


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
        [("voiceml", "VoiceML"), ("twilio", "Twilio")],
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
    voiceml_account_sid = fields.Char(
        "VoiceML Account SID", index="btree_not_null", copy=False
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
    voiceml_balance = fields.Char("Balance", readonly=True, copy=False)
    voiceml_transcribe_voicemail = fields.Boolean(
        "Transcribe Voicemail",
        help="Ask the provider to transcribe voicemail recordings (US English).",
    )
    voiceml_sms = fields.Boolean("Send SMS via VoiceML")
    voiceml_sms_number_id = fields.Many2one(
        "voiceml.number", "Default SMS Number", check_company=True
    )

    _voiceml_account_sid_uniq = models.Constraint(
        "UNIQUE (voiceml_account_sid)",
        "Each VoiceML account can be linked to one company only.",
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
            if sid and not ACCOUNT_SID.match(sid):
                raise ValidationError(
                    self.env._(
                        "The Account SID is AC followed by 32 letters or digits."
                    )
                )
            if host and not HOSTNAME.match(host):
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
        if not isinstance(account_sid, str) or not ACCOUNT_SID.match(account_sid):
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
                    "API host, the LLM base URL and the relay URL."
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
        return super().write(vals)

    def _voiceml_check_admin(self):
        if not self.env.user.has_group("voiceml_connector.group_voiceml_admin"):
            raise AccessError(self.env._("Only VoiceML administrators can do this."))

    def action_voiceml_balance(self):
        self.ensure_one()
        self._voiceml_check_admin()
        with client.client(self) as sdk:
            balance = sdk.balance.fetch()
        amount, currency = (
            str(balance.balance or "")[:20],
            str(balance.currency or "")[:3],
        )
        self.sudo().voiceml_balance = f"{amount} {currency}".strip()
        return self._voiceml_notify(self.env._("Balance: %s", self.voiceml_balance))

    def action_voiceml_sync(self):
        """Apps, then numbers, then caller IDs; idempotent, never pushes back."""
        self.ensure_one()
        self._voiceml_check_admin()
        env = self.with_context(voiceml_sync=True).with_company(self).env
        with client.client(self) as sdk:
            apps = env["voiceml.app"].search([("company_id", "=", self.id)])
            for app in apps:
                app._voiceml_mirror(sdk)
            remote = {
                n.sid: n
                for n in sdk.incoming_phone_numbers.iter()
                if PHONE_SID.match(n.sid or "") and E164.match(n.phone_number or "")
            }
            removed, added = self._voiceml_sync_numbers(env, remote)
            caller_ids = [
                c
                for c in sdk.outgoing_caller_ids.iter()
                if E164.match(c.phone_number or "")
            ]
        self._voiceml_sync_caller_ids(env, caller_ids)
        sip, sip_error = None, None
        try:
            # all or nothing: a failure half way leaves the SIP records as they were
            with client.client(self) as sdk, self.env.cr.savepoint():
                sip = self._voiceml_sip_sync(env, sdk)
        except UserError as exc:  # an account without SIP still syncs its numbers
            sip_error = str(exc.args[0] if exc.args else exc)[:300]
            _logger.warning(
                "SIP sync failed for company %s, nothing changed: %s",
                self.id,
                sip_error,
            )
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
        if sip:
            message += " " + self.env._(
                "%(domains)s domains, %(lists)s lists, %(credentials)s credentials.",
                domains=sip[0],
                lists=sip[1],
                credentials=sip[2],
            )
            if sip[3]:
                message += " " + self.env._(
                    "Skipped %s SIP records with an invalid domain or username; "
                    "see the server log.",
                    sip[3],
                )
        if sip_error:
            message += " " + self.env._(
                "SIP domains and extensions were not synced: %s", sip_error
            )
        sticky = bool(removed or sip_error or (sip and sip[3]))
        return self._voiceml_notify(message, sticky=sticky)

    def _voiceml_sip_sync(self, env, sdk):
        """Sync SIP domains, credential lists and credentials; never push back."""
        Domain = env["voiceml.sip.domain"]
        List = env["voiceml.sip.credential.list"]
        Credential = env["voiceml.sip.credential"]
        skipped = 0
        remote_domains = {
            d.sid: d for d in sdk.sip.domains.iter() if DOMAIN_SID.match(d.sid or "")
        }
        # an item the local constraints would refuse is skipped on its own, and
        # stays as it is locally, so that it cannot abort the rest of the sync
        domains = {
            sid: d
            for sid, d in remote_domains.items()
            if HOSTNAME.match(d.domain_name or "")
        }
        for sid in remote_domains.keys() - domains.keys():
            skipped += 1
            _logger.warning("SIP sync skipped domain %s: invalid domain name", sid)
        local = {d.sid: d for d in Domain.search([("company_id", "=", self.id)])}
        for sid, item in domains.items():
            values = {
                "domain_name": item.domain_name,
                "friendly_name": item.friendly_name,
            }
            if sid in local:
                local[sid].write(values)
            else:
                Domain.create({**values, "sid": sid, "company_id": self.id})
        Domain.browse(
            [d.id for d in local.values() if d.sid not in remote_domains]
        ).unlink()
        lists = {
            c.sid: c
            for c in sdk.sip.credential_lists.list(page_size=1000).credential_lists
            if LIST_SID.match(c.sid or "")
        }
        local_lists = {c.sid: c for c in List.search([("company_id", "=", self.id)])}
        for sid, item in lists.items():
            values = {"friendly_name": (item.friendly_name or "")[:64]}
            if sid in local_lists:
                local_lists[sid].write(values)
            else:
                List.create({**values, "sid": sid, "company_id": self.id})
        List.browse([c.id for c in local_lists.values() if c.sid not in lists]).unlink()
        local_credentials = {
            c.sid: c for c in Credential.search([("company_id", "=", self.id)])
        }
        seen, synced = set(), 0
        for list_item in List.search([("company_id", "=", self.id)]):
            for item in (
                sdk.sip.credential_lists.credentials(list_item.sid)
                .list(page_size=1000)
                .credentials
            ):
                if not CREDENTIAL_SID.match(item.sid or ""):
                    continue
                seen.add(item.sid)
                if not USERNAME.match(item.username or ""):
                    skipped += 1
                    _logger.warning(
                        "SIP sync skipped credential %s: invalid username", item.sid
                    )
                    continue
                synced += 1
                values = {
                    "username": item.username,
                    "credential_list_id": list_item.id,
                }
                credential = local_credentials.get(item.sid)
                if credential:
                    credential.write(values)
                else:
                    Credential.create(
                        {**values, "sid": item.sid, "company_id": self.id}
                    )
        Credential.browse(
            [c.id for c in local_credentials.values() if c.sid not in seen]
        ).unlink()
        return len(domains), len(lists), synced, skipped

    def _voiceml_sync_numbers(self, env, remote):
        local = env["voiceml.number"].search([("company_id", "=", self.id)])
        gone = local.filtered(lambda n: not n.ignored and n.sid not in remote)
        removed = gone.mapped("phone")
        gone.unlink()
        by_sid = {n.sid: n for n in local - gone}
        added = 0
        for sid, item in remote.items():
            values = {
                "phone": item.phone_number,
                "friendly_name": (item.friendly_name or "")[:64],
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
