from odoo import api, fields, models


class SmsComposer(models.TransientModel):
    _inherit = "sms.composer"

    voiceml_number_id = fields.Many2one(
        "voiceml.number",
        "Send From",
        domain=lambda self: [
            ("company_id", "=", self.env.company.id),
            ("ignored", "=", False),
        ],
        help="Leave empty to use the company's default VoiceML number.",
    )
    voiceml_sms = fields.Boolean(compute="_compute_voiceml_sms")

    @api.depends_context("company")
    def _compute_voiceml_sms(self):
        self.voiceml_sms = self.env.company.sudo().voiceml_sms

    def _action_send_sms(self):
        # the SMS records are created deep inside mail; Odoo's default_* context
        # keys reach them, and no other model has a field of this name
        composer = self
        if self.voiceml_number_id:
            composer = self.with_context(
                default_voiceml_number_id=self.voiceml_number_id.id
            )
        return super(SmsComposer, composer)._action_send_sms()
