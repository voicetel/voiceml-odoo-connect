from contextlib import suppress

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..models.voiceml_sip_credential import USERNAME

MAX_DIGITS = 6


class VoiceMLSipExtensionWizard(models.TransientModel):
    """One step from a user to a phone that signs in and calls."""

    _name = "voiceml.sip.extension.wizard"
    _description = "New SIP Extension"

    company_id = fields.Many2one("res.company", default=lambda s: s.env.company)
    domain_id = fields.Many2one(
        "voiceml.sip.domain",
        required=True,
        domain="[('company_id', '=', company_id), ('sip_registration', '=', True)]",
        default=lambda s: s._default_domain(),
    )
    username = fields.Char("Extension", required=True)
    user_id = fields.Many2one(
        "res.users",
        domain="[('share', '=', False), ('company_ids', 'in', company_id)]",
    )
    credential_list_id = fields.Many2one(
        "voiceml.sip.credential.list",
        compute="_compute_credential_list_id",
        store=True,
        readonly=False,
        domain="[('register_domain_ids', 'in', domain_id)]",
        help="Where the extension is kept. With VoiceTel a list named after a phone "
        "number gives its extensions that caller ID.",
    )

    def _default_domain(self):
        return self.env["voiceml.sip.domain"].search(
            [
                ("company_id", "=", self.env.company.id),
                ("sip_registration", "=", True),
            ],
            limit=1,
        )

    @api.depends("domain_id")
    def _compute_credential_list_id(self):
        for wizard in self:
            lists = wizard.domain_id.register_credential_list_ids
            # rather one whose devices can call as well as be rung
            calling = lists & wizard.domain_id.call_credential_list_ids
            wizard.credential_list_id = (calling or lists)[:1]

    def action_create(self):
        self.ensure_one()
        domain, name = self.domain_id, (self.username or "").strip()
        if not domain.sip_registration:
            raise UserError(self.env._("Devices do not register with this domain."))
        if not USERNAME.fullmatch(name):
            # before anything is made at the provider
            raise ValidationError(
                self.env["voiceml.sip.credential"]._voiceml_username_rule()
            )
        if name.isdigit() and len(name) > MAX_DIGITS:
            raise UserError(
                self.env._(
                    "An extension has at most %s digits: a longer one can be taken "
                    "for a phone number.",
                    MAX_DIGITS,
                )
            )
        lists = domain.register_credential_list_ids
        if name.lower() in [
            taken.lower() for taken in lists.credential_ids.mapped("username")
        ]:
            raise UserError(self.env._("The domain already has an extension %s.", name))
        chosen = self.credential_list_id
        if chosen and chosen not in lists:
            raise UserError(
                self.env._("Devices do not register with this domain by that list.")
            )
        made = self.env["voiceml.sip.credential.list"]
        if not chosen:
            chosen = made = made.create({"friendly_name": domain.domain_name})
        try:
            if made:
                # to be rung, and to call
                domain.write(
                    {
                        "register_credential_list_ids": [fields.Command.link(made.id)],
                        "call_credential_list_ids": [fields.Command.link(made.id)],
                    }
                )
            extension, password = self.env[
                "voiceml.sip.credential"
            ]._voiceml_create_shown(
                {
                    "credential_list_id": chosen.id,
                    "username": name,
                    "user_id": self.user_id.id,
                }
            )
        except UserError:
            # Odoo forgets the list with the error; the provider has to be told
            with suppress(UserError):
                made.unlink()
            raise
        return extension._voiceml_show_password(password)
