from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    voiceml_provider = fields.Selection(
        related="company_id.voiceml_provider", readonly=False, required=True
    )
    voiceml_api_host = fields.Char(
        related="company_id.voiceml_api_host", readonly=False
    )
    voiceml_account_sid = fields.Char(
        related="company_id.voiceml_account_sid", readonly=False
    )
    voiceml_api_key = fields.Char(
        related="company_id.voiceml_api_key", readonly=False, groups="base.group_system"
    )
    voiceml_relay_url = fields.Char(
        related="company_id.voiceml_relay_url", readonly=False
    )
    voiceml_llm_url = fields.Char(related="company_id.voiceml_llm_url", readonly=False)
    voiceml_analyze_calls = fields.Boolean(
        related="company_id.voiceml_analyze_calls", readonly=False
    )
    voiceml_speech_model = fields.Char(
        related="company_id.voiceml_speech_model", readonly=False
    )
    voiceml_llm_model = fields.Char(
        related="company_id.voiceml_llm_model", readonly=False
    )
    voiceml_llm_key = fields.Char(
        related="company_id.voiceml_llm_key", readonly=False, groups="base.group_system"
    )
    voiceml_fetch_prices = fields.Boolean(
        related="company_id.voiceml_fetch_prices", readonly=False
    )
    voiceml_balance = fields.Char(related="company_id.voiceml_balance")
    voiceml_transcribe_voicemail = fields.Boolean(
        related="company_id.voiceml_transcribe_voicemail", readonly=False
    )
    voiceml_sms = fields.Boolean(related="company_id.voiceml_sms", readonly=False)
    voiceml_sms_number_id = fields.Many2one(
        related="company_id.voiceml_sms_number_id", readonly=False
    )

    def action_voiceml_sync(self):
        return self.company_id.action_voiceml_sync()

    def action_voiceml_balance(self):
        return self.company_id.action_voiceml_balance()
