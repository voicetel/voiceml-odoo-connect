"""The user names and passwords that SIP devices sign in and call with."""

import re
import secrets

from odoo import api, fields, models
from odoo.exceptions import ValidationError

USERNAME = re.compile(r"[^\s@:;<>\"]{1,32}")
# characters that are told apart when a password is typed into a phone
LETTERS = "abcdefghijkmnopqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789"
PASSWORD_LENGTH = 20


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
    caller_id_state = fields.Selection(
        [("known", "Known"), ("unknown", "Unknown")],
        compute="_compute_caller_id_state",
        help="Set when the name is a phone number, which VoiceML presents as the "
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

    @api.constrains("username")
    def _check_username(self):
        if self._voiceml_silent():
            return
        for credential in self:
            if not USERNAME.fullmatch(credential.username):
                raise ValidationError(
                    self.env._(
                        "A user name has 1 to 32 characters, without spaces or "
                        'any of @ : ; < > ".'
                    )
                )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.sip.credential_lists.credentials(parent_sid)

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
                "default_password": password,
            },
        }
