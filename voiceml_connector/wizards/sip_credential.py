from odoo import fields, models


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
