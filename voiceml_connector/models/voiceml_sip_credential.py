"""The user names and passwords that SIP devices sign in and call with."""

import logging
import re
import secrets
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..tools import client

_logger = logging.getLogger(__name__)

# the characters a SIP URI's user part takes unescaped, without a leading "+",
# which routing reads as a phone number
USERNAME = re.compile(r"(?!\+)[A-Za-z0-9._~!$&'()*+=,-]{1,32}")
# characters that are told apart when a password is typed into a phone
LETTERS = "abcdefghijkmnopqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789"
PASSWORD_LENGTH = 20


def _moment(value):
    """The naive UTC time of an RFC 1123 date, or False."""
    try:
        return (
            parsedate_to_datetime(value).astimezone(timezone.utc).replace(tzinfo=None)
        )
    except (TypeError, ValueError):
        return False


def _iso_moment(value):
    """The naive UTC time of an ISO 8601 date, or False."""
    try:
        return (
            datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )
    except (TypeError, ValueError):
        return False


def new_password():
    """A password the provider calls strong: a digit, a small and a capital letter."""
    alphabet = "".join(LETTERS)
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(PASSWORD_LENGTH))
        if all(set(password) & set(kind) for kind in LETTERS):
            return password


class VoiceMLSipCredentialList(models.Model):
    _name = "voiceml.sip.credential.list"
    _description = "VoiceML SIP Credential List"
    _inherit = ["voiceml.sync.mixin"]
    _order = "friendly_name, id"
    _rec_name = "friendly_name"

    _voiceml_prefix = "CL"
    _voiceml_items = "credential_lists"
    _voiceml_map = {"friendly_name": "friendly_name"}

    friendly_name = fields.Char("Name", required=True)
    credential_ids = fields.One2many(
        "voiceml.sip.credential", "credential_list_id", "Credentials"
    )
    register_domain_ids = fields.Many2many(
        "voiceml.sip.domain",
        "voiceml_sip_domain_register_credential_list_rel",
        "credential_list_id",
        "domain_id",
        "Domains to Register With",
        readonly=True,
    )
    caller_id_state = fields.Selection(
        [("known", "Known"), ("unknown", "Unknown")],
        compute="_compute_caller_id_state",
        help="Set when the name is a phone number, which VoiceTel presents as the "
        "caller ID of the list's devices.",
    )

    @api.depends("friendly_name", "company_id")
    def _compute_caller_id_state(self):
        CallerId = self.env["voiceml.caller.id"]
        for item in self:
            number = re.sub(r"[^\d+]", "", item.friendly_name or "")
            text = re.sub(r"[\d\s()+.-]", "", item.friendly_name or "")
            item.caller_id_state = False
            if not text and len(number) > 6 and item._voiceml_profile()["sip_devices"]:
                known = CallerId.search_count(
                    [
                        ("company_id", "=", item.company_id.id),
                        ("state", "=", "validated"),
                        ("phone", "=like", f"%{number.lstrip('+')}"),
                    ],
                    limit=1,
                )
                item.caller_id_state = "known" if known else "unknown"

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.sip.credential_lists

    def action_new_credential(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("New Credential"),
            "res_model": "voiceml.sip.credential.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_credential_list_id": self.id},
        }


class VoiceMLSipCredential(models.Model):
    """One user name of a list. Its password is made here, sent to the provider and
    shown once: it is stored nowhere in Odoo, and the provider does not return it."""

    _name = "voiceml.sip.credential"
    _description = "VoiceML SIP Credential"
    _inherit = ["voiceml.sync.mixin"]
    _order = "username, id"
    _rec_name = "username"

    _voiceml_prefix = "CR"
    _voiceml_items = "credentials"
    _voiceml_map = {"username": "username"}
    _voiceml_fixed = ("username",)
    _voiceml_parent = "credential_list_id"

    username = fields.Char("User Name", required=True)
    credential_list_id = fields.Many2one(
        "voiceml.sip.credential.list", required=True, ondelete="cascade", index=True
    )
    company_id = fields.Many2one(
        related="credential_list_id.company_id",
        store=True,
        index=True,
        required=False,
        default=None,
    )

    # an extension is a credential that a device registers with: what follows is
    # Odoo's own and is never sent. A load leaves it alone
    user_id = fields.Many2one(
        "res.users",
        domain="[('share', '=', False), ('company_ids', 'in', company_id)]",
        ondelete="set null",
        index="btree_not_null",
        help="Whose phone it is.",
    )
    register_domain_ids = fields.Many2many(
        related="credential_list_id.register_domain_ids", string="Domains"
    )
    registered = fields.Boolean(readonly=True, copy=False)
    device = fields.Char(
        readonly=True, copy=False, help="What the device calls itself."
    )
    last_registered = fields.Datetime(readonly=True, copy=False)
    has_activation_codes = fields.Boolean(compute="_compute_has_activation_codes")

    @api.depends("company_id")
    def _compute_has_activation_codes(self):
        for credential in self:
            credential.has_activation_codes = credential._voiceml_profile()[
                "sip_devices"
            ]

    @api.constrains("user_id", "credential_list_id")
    def _check_user(self):
        for credential in self:
            user = credential.user_id
            if user and credential.company_id not in user.company_ids:
                raise ValidationError(
                    self.env._("The user must belong to the extension's company.")
                )

    @api.constrains("username")
    def _check_username(self):
        if self._voiceml_silent():
            return
        for credential in self:
            if not USERNAME.fullmatch(credential.username):
                raise ValidationError(credential._voiceml_username_rule())

    def _voiceml_username_rule(self):
        return self.env._(
            "A user name has 1 to 32 letters, digits or any of . _ ~ ! $ & ' ( ) * + "
            "= , - and does not start with +."
        )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.sip.credential_lists.credentials(parent_sid)

    def _voiceml_call_domains(self, company):
        """The domains on which this credential can be called, in stable order."""
        self.ensure_one()
        return self.register_domain_ids.filtered(
            lambda domain: domain.company_id == company
            and domain.sip_registration
            and self.credential_list_id in domain.call_credential_list_ids
        ).sorted(key=lambda domain: (domain.domain_name, domain.id))

    def _voiceml_trusted_caller(self, domain):
        """Whether a call from this extension into ``domain`` is its own.

        Both providers let a call from an address in one of the domain's IP access
        lists for calls in unchallenged, whatever user ``From`` names, and send the
        calls of an IP record's address to the record's domain likewise: such a
        domain trusts no extension. Otherwise the provider has authenticated the
        caller by its credentials; where it reports registrations (VoiceTel), the
        extension must also be registered."""
        self.ensure_one()
        if self._voiceml_profile()["sip_devices"] and not self.registered:
            return False
        # Odoo's copy of the domain can be out of date: ask the provider now, and
        # trust nothing it cannot answer
        try:
            with client.client(domain.company_id) as sdk:
                lists = (
                    (
                        sdk.sip.domains.ip_access_control_list_mappings,
                        "ip_access_control_list_mappings",
                    ),
                    (
                        sdk.sip.domains.auth.calls.ip_access_control_list_mappings,
                        "contents",
                    ),
                )
                for resource, member in lists:
                    found = getattr(
                        resource(domain.sid).list(page_size=1), member, None
                    )
                    if found is None:
                        # an answer of another shape says nothing: not trusted
                        raise ValueError(f"no {member} in the provider's answer")
                    if found:
                        return False
                # every IP record of the account, for the list has no domain filter
                records = self.env["voiceml.sip.source.mapping"]._voiceml_pages(
                    sdk.voice_v1.source_ip_mappings
                )
                return not any(
                    getattr(item, "sip_domain_sid", None) == domain.sid
                    for item in records
                )
        except Exception as exc:  # noqa: BLE001 - any doubt refuses the call
            _logger.warning(
                "Call from extension %s refused: domain %s not checked: %s",
                self.username,
                domain.domain_name,
                exc,
            )
            return False

    def _voiceml_call_domain(self, company):
        """The first domain on which this extension can be called."""
        return self._voiceml_call_domains(company)[:1]

    def _voiceml_sip_uri(self, company):
        """The server-side SIP address of this extension, if it can be called."""
        domain = self._voiceml_call_domain(company)
        return f"sip:{self.username}@{domain.domain_name}" if domain else False

    def _voiceml_call_allowed(self, company, caller):
        """Whether ``caller`` may place a browser call to this extension."""
        self.ensure_one()
        if not self._voiceml_sip_uri(company):
            return False
        if not self.user_id:
            return True
        try:
            caller._voiceml_transfer_target(self.user_id.id, company)
        except UserError:
            return False
        return True

    @api.model
    def voiceml_phone_extensions(self, query=""):
        """Unassigned extensions for the panel's dial field."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        company = self.env.company
        query = query.strip()[:64] if isinstance(query, str) else ""
        domain = [("company_id", "=", company.id), ("user_id", "=", False)]
        if query:
            domain.append(("username", "ilike", query))
        extensions = self.sudo().search(domain, order="username, id", limit=20)
        return [
            {
                "id": extension.id,
                "extensionId": extension.id,
                "key": f"extension:{extension.id}",
                "name": extension.username,
                "username": extension.username,
                "domain": extension._voiceml_call_domain(company).domain_name or False,
                "status": "available"
                if extension._voiceml_sip_uri(company)
                else "unreachable",
            }
            for extension in extensions
        ]

    def _voiceml_create_remote(self, sdk):
        password = new_password()
        credential = self._voiceml_resource(sdk, self._voiceml_parent_sid()).create(
            username=self.username, password=password
        )
        # the caller's own dictionary: the only way out for a password
        self.env.context.get("voiceml_passwords", {})[self.id] = password
        return credential

    @api.model
    def _voiceml_create_shown(self, vals):
        """Create one credential; return it with the password it was given."""
        passwords = {}
        credential = self.with_context(voiceml_passwords=passwords).create(vals)
        return credential.with_env(self.env), passwords[credential.id]

    def action_set_password(self):
        """Give the credential a new password, and show it."""
        self.ensure_one()
        self.check_access("write")
        password = new_password()

        def job(sdk):
            self._voiceml_resource(sdk, self._voiceml_parent_sid()).update(
                self.sid, password=password
            )
            yield

        self._voiceml_push([(self.company_id, job)])
        return self._voiceml_show_password(password)

    def action_new_extension(self):
        """The button above the list of extensions."""
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("New Extension"),
            "res_model": "voiceml.sip.extension.wizard",
            "view_mode": "form",
            "target": "new",
        }

    def action_refresh_registrations(self):
        """The other one."""
        return self.env.company.action_voiceml_extensions(quiet=False)

    def _voiceml_activation_domains(self):
        """The domains on which this extension can be provisioned."""
        self.ensure_one()
        if not self._voiceml_profile()["sip_devices"]:
            return self.env["voiceml.sip.domain"]
        return self.register_domain_ids.filtered(
            lambda domain: domain.company_id == self.company_id
            and domain.sip_registration
        ).sorted(key=lambda domain: (domain.domain_name, domain.id))

    def _voiceml_activation_code(self, domain):
        """Ask the provider for a single-use activation code for ``domain``."""
        self.ensure_one()
        if not self.sid:
            raise UserError(self.env._("Load the extension from the provider first."))
        answer = {}

        def job(sdk):
            resources = self._voiceml_resource(sdk, self._voiceml_parent_sid())
            provision = getattr(resources, "provision_code", None)
            if provision:
                result = provision(self.sid, domain=domain.domain_name)
                if hasattr(result, "model_dump"):
                    result = result.model_dump()
            else:
                # an SDK older than the method: same endpoint through its transport
                path = (
                    f"/2010-04-01/Accounts/{quote(sdk.account_sid, safe='')}"
                    f"/SIP/CredentialLists/"
                    f"{quote(self.credential_list_id.sid, safe='')}"
                    f"/Credentials/{quote(self.sid, safe='')}/ProvisionCodes.json"
                )
                result = sdk._transport.request(
                    "POST", path, data={"Domain": domain.domain_name}
                )
            answer.update(result or {})
            yield

        self._voiceml_push([(self.company_id, job)])
        if not answer.get("code") or not answer.get("expires_at"):
            raise UserError(self.env._("The provider returned no activation code."))
        return answer

    def action_activation_code(self):
        """Make an activation code for a phone or app, and show it once."""
        self.ensure_one()
        self.check_access("write")
        if not self._voiceml_profile()["sip_devices"]:
            raise UserError(
                self.env._("Activation codes are available with VoiceTel only.")
            )
        domains = self._voiceml_activation_domains()
        if not domains:
            raise UserError(
                self.env._(
                    "This extension is not on a domain that devices register with."
                )
            )
        preferred = self._voiceml_call_domain(self.company_id)
        domain = preferred if preferred in domains else domains[0]
        if len(domains) > 1:
            return {
                "type": "ir.actions.act_window",
                "name": self.env._("Activation Code for %s", self.username),
                "res_model": "voiceml.sip.activation.wizard",
                "view_mode": "form",
                "target": "new",
                "context": {
                    "default_credential_id": self.id,
                    "default_domain_id": domain.id,
                },
            }
        return self._voiceml_show_activation_code(domain)

    def _voiceml_show_activation_code(self, domain):
        self.ensure_one()
        self.check_access("write")
        answer = self._voiceml_activation_code(domain)
        context = {
            "default_username": self.username,
            "default_server": domain.domain_name,
            "default_code": answer["code"],
        }
        expires = _iso_moment(answer["expires_at"])
        if expires:
            context["default_expires_at"] = expires.strftime("%Y-%m-%d %H:%M:%S")
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Activation Code"),
            "res_model": "voiceml.sip.activation.code",
            "view_mode": "form",
            "target": "new",
            "context": context,
        }

    @api.model
    def _voiceml_refresh(self, company, sdk):
        """Which of the company's credentials a device is registered with now."""
        found = {
            (item.domain_sid, (item.username or "").lower()): item
            for item in self._voiceml_pages(sdk.sip.registrations, "registrations")
        }
        for credential in self.with_context(voiceml_sync=True).search(
            [("company_id", "=", company.id)]
        ):
            item = None
            for domain in credential.credential_list_id.register_domain_ids:
                item = item or found.get((domain.sid, credential.username.lower()))
            values = {"registered": bool(item and item.status == "registered")}
            if item:
                values["device"] = (item.user_agent or "")[:128] or credential.device
                values["last_registered"] = (
                    _moment(item.last_registered) or credential.last_registered
                )
            if any(credential[name] != value for name, value in values.items()):
                credential.write(values)

    def _voiceml_show_password(self, password):
        """A dialog with the password, which travels in the action and is not stored:
        closing the dialog is the end of it in Odoo."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Password of %s", self.username),
            "res_model": "voiceml.sip.password",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_username": self.username,
                "default_server": ", ".join(
                    self.register_domain_ids.mapped("domain_name")
                ),
                "default_password": password,
            },
        }
