from odoo import fields, models
from odoo.exceptions import UserError


class VoiceMLSipCredentialWizard(models.TransientModel):
    _name = "voiceml.sip.credential.wizard"
    _description = "New SIP Credential"

    credential_list_id = fields.Many2one("voiceml.sip.credential.list", required=True)
    username = fields.Char("User Name", required=True)

    def action_create(self):
        self.ensure_one()
        Credential = self.env["voiceml.sip.credential"]
        credential, password = Credential._voiceml_create_shown(
            {
                "credential_list_id": self.credential_list_id.id,
                "username": self.username,
            }
        )
        return credential._voiceml_show_password(password)


class VoiceMLSipPassword(models.TransientModel):
    """The dialog that shows a password once: the field has no column to keep it."""

    _name = "voiceml.sip.password"
    _description = "SIP Password"

    username = fields.Char("User Name", readonly=True)
    server = fields.Char(readonly=True, help="The domain to register with.")
    password = fields.Char(readonly=True, store=False)


class VoiceMLSipActivationWizard(models.TransientModel):
    """Choose the domain of an extension that registers on several."""

    _name = "voiceml.sip.activation.wizard"
    _description = "SIP Activation Code"

    credential_id = fields.Many2one(
        "voiceml.sip.credential", required=True, readonly=True
    )
    company_id = fields.Many2one(related="credential_id.company_id")
    domain_id = fields.Many2one(
        "voiceml.sip.domain",
        required=True,
        domain="[('company_id', '=', company_id), ('sip_registration', '=', True)]",
    )

    def action_create(self):
        self.ensure_one()
        credential = self.credential_id
        credential.check_access("write")
        if not credential._voiceml_profile()["sip_devices"]:
            raise UserError(
                self.env._("Activation codes are available with VoiceTel only.")
            )
        if self.domain_id not in credential._voiceml_activation_domains():
            raise UserError(
                self.env._(
                    "Devices do not register with this extension on that domain."
                )
            )
        return credential._voiceml_show_activation_code(self.domain_id)


class VoiceMLSipActivationCode(models.TransientModel):
    """The dialog that shows an activation code once; the code has no column."""

    _name = "voiceml.sip.activation.code"
    _description = "SIP Activation Code"

    username = fields.Char("Extension", readonly=True)
    server = fields.Char(readonly=True, help="The SIP domain to enter in the device.")
    code = fields.Char(readonly=True, store=False)
    expires_at = fields.Datetime("Valid Until", readonly=True, store=False)
