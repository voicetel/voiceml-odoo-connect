import re
import secrets

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..tools import client, profile

DOMAIN_SID = re.compile(r"^SD[0-9A-Za-z]{32}$")
LIST_SID = re.compile(r"^CL[0-9A-Za-z]{32}$")
CREDENTIAL_SID = re.compile(r"^CR[0-9A-Za-z]{32}$")
# SIP usernames are alphanumeric plus a few separators; be permissive but safe
USERNAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
HOSTNAME = re.compile(
    r"^(?=.{1,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class VoiceMLSipDomain(models.Model):
    """A VoiceML SIP domain (SD…); the browser phone registers on it."""

    _name = "voiceml.sip.domain"
    _description = "VoiceML SIP Domain"
    _order = "domain_name"

    sid = fields.Char("SID", readonly=True, copy=False, index=True)
    domain_name = fields.Char(required=True)
    friendly_name = fields.Char()
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )

    _domain_uniq = models.Constraint(
        "UNIQUE (company_id, domain_name)", "This domain is already synced."
    )

    @api.constrains("domain_name")
    def _check_domain(self):
        for domain in self:
            if not HOSTNAME.match(domain.domain_name or ""):
                raise ValidationError(self.env._("The domain is a bare hostname."))

    def _voiceml_push(self):
        """Route this domain's SIP calls to Odoo, then to the mapped user."""
        url = self.company_id._voiceml_signed_url("/voiceml/webhook/sip")
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https for VoiceML."))
        with client.client(self.company_id) as sdk:
            sdk.sip.domains.update(
                self.sid,
                friendly_name=(self.friendly_name or "")[:64] or None,
                voice_url=url,
                voice_method="POST",
            )

    def _voiceml_push_name(self):
        """Rename the domain at the provider; its call routing is left alone."""
        for domain in self.filtered(lambda d: d.sid and d.friendly_name):
            with client.client(domain.company_id) as sdk:
                sdk.sip.domains.update(
                    domain.sid, friendly_name=domain.friendly_name[:64]
                )

    def action_push(self):
        self.ensure_one()
        self.check_access("write")
        self._voiceml_push()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": self.env._("This domain now routes calls to Odoo."),
                "type": "info",
            },
        }

    def write(self, vals):
        result = super().write(vals)
        # only Route Calls points the domain's calls at Odoo; a rename is a rename
        if not self.env.context.get("voiceml_sync") and "friendly_name" in vals:
            self._voiceml_push_name()
        return result


class VoiceMLSipCredentialList(models.Model):
    """A named bag of SIP credentials (CL…)."""

    _name = "voiceml.sip.credential.list"
    _description = "VoiceML SIP Credential List"
    _order = "friendly_name"

    sid = fields.Char("SID", readonly=True, copy=False, index=True)
    friendly_name = fields.Char(required=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    credential_ids = fields.One2many(
        "voiceml.sip.credential", "credential_list_id", "Credentials"
    )


class VoiceMLSipCredential(models.Model):
    """A SIP user (CR…) = one extension; map it to a user to enable the phone."""

    _name = "voiceml.sip.credential"
    _description = "VoiceML SIP Credential"
    _order = "username"

    sid = fields.Char("SID", readonly=True, copy=False, index=True)
    username = fields.Char(required=True, readonly=True)
    password = fields.Char(groups="base.group_system", copy=False)
    credential_list_id = fields.Many2one(
        "voiceml.sip.credential.list", required=True, ondelete="cascade"
    )
    domain_id = fields.Many2one("voiceml.sip.domain", ondelete="set null")
    user_id = fields.Many2one(
        "res.users", "Extension User", domain=[("share", "=", False)]
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )

    @api.constrains(
        "username", "domain_id", "credential_list_id", "user_id", "company_id"
    )
    def _check_credential(self):
        for credential in self:
            if not USERNAME.match(credential.username or ""):
                raise ValidationError(
                    self.env._("The username is up to 64 letters, digits, . _ and -.")
                )
            if (
                credential.domain_id
                and credential.domain_id.company_id != credential.company_id
            ):
                raise ValidationError(
                    self.env._("The domain must belong to the credential's company.")
                )
            if credential.credential_list_id.company_id != credential.company_id:
                raise ValidationError(
                    self.env._("The list must belong to the credential's company.")
                )
            taken = self.search(
                [
                    ("user_id", "=", credential.user_id.id),
                    ("company_id", "=", credential.company_id.id),
                    ("id", "!=", credential.id),
                ]
            )
            if credential.user_id and taken:
                raise ValidationError(self.env._("That user already has an extension."))

    def write(self, vals):
        # the stored password belongs to the extension's user: handing the
        # extension to someone else must not hand them the password as well
        remapped = self.browse()
        if "user_id" in vals and "password" not in vals:
            remapped = self.sudo().filtered(
                lambda c: c.password and c.user_id.id != (vals["user_id"] or False)
            )
        result = super().write(vals)
        if remapped:
            remapped.password = False
        return result

    def action_rotate_password(self):
        """Generate a password, push it to VoiceML and keep it for the phone."""
        self.ensure_one()
        self.check_access("write")
        password = secrets.token_urlsafe(12)
        with client.client(self.company_id) as sdk:
            sdk.sip.credential_lists.credentials(self.credential_list_id.sid).update(
                self.sid, password=password
            )
        self.sudo().password = password
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": self.env._("The extension password was rotated."),
                "type": "info",
            },
        }

    def _voiceml_webphone(self):
        """The registration values for this credential's user."""
        self.ensure_one()
        if not (self.username and self.password and self.domain_id):
            return {}
        domain = self.domain_id.domain_name
        port = profile.get(self.env, self.company_id.voiceml_provider)["sip_wss_port"]
        return {
            "username": self.username,
            "password": self.password,
            "domain": domain,
            "wss_url": f"wss://{domain}:{port}" if port != 443 else f"wss://{domain}",
        }
