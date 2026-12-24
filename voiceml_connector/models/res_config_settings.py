import logging

import voiceml
from voiceml.models import CreateApplicationRequest, UpdateApplicationRequest

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import client
from .res_company import APP_PATH, APP_SID

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    @api.model_create_multi
    def create(self, vals_list):
        # The form writes the provider, the SID and the key one field at a time,
        # in no set order: check the switch here, where all three are known.
        for vals in vals_list:
            company = self.env["res.company"].browse(
                vals.get("company_id") or self.env.company.id
            )
            company._voiceml_check_provider_switch(vals)
        return super(
            ResConfigSettings, self.with_context(voiceml_provider_checked=True)
        ).create(vals_list)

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
    voiceml_spoken_language = fields.Selection(
        related="company_id.voiceml_spoken_language", readonly=False
    )
    voiceml_transcribe_voicemail = fields.Boolean(
        related="company_id.voiceml_transcribe_voicemail", readonly=False
    )
    voiceml_sms = fields.Boolean(related="company_id.voiceml_sms", readonly=False)
    voiceml_sms_number_id = fields.Many2one(
        related="company_id.voiceml_sms_number_id", readonly=False
    )

    voiceml_sip_sync = fields.Selection(
        related="company_id.voiceml_sip_sync", readonly=False, required=True
    )
    voiceml_sip_synced_at = fields.Datetime(related="company_id.voiceml_sip_synced_at")

    voiceml_phone_enabled = fields.Boolean(
        related="company_id.voiceml_phone_enabled", readonly=False
    )
    voiceml_signing_key_sid = fields.Char(
        related="company_id.voiceml_signing_key_sid", readonly=False
    )
    voiceml_signing_key_secret = fields.Char(
        related="company_id.voiceml_signing_key_secret", readonly=False
    )
    voiceml_phone_app_sid = fields.Char(
        related="company_id.voiceml_phone_app_sid", readonly=False
    )
    voiceml_browser_recording = fields.Selection(
        related="company_id.voiceml_browser_recording", readonly=False
    )
    voiceml_park_slots = fields.Integer(
        related="company_id.voiceml_park_slots", readonly=False
    )
    voiceml_phone_video = fields.Boolean(
        related="company_id.voiceml_phone_video", readonly=False
    )
    voiceml_recording_beep = fields.Boolean(
        related="company_id.voiceml_recording_beep", readonly=False
    )

    def action_voiceml_sync(self):
        return self.company_id.action_voiceml_sync()

    def action_voiceml_balance(self):
        return self.company_id.action_voiceml_balance()

    def action_voiceml_phone_route_app(self):
        """Point the TwiML App at this Odoo, creating the app when there is none."""
        company = self.company_id
        company._voiceml_check_admin()
        url = company._voiceml_signed_url(APP_PATH)
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https."))
        settings = company.sudo()
        # the browser legs' own status: an internal call has no other events
        events = {
            "StatusCallback": company._voiceml_signed_url(
                "/voiceml/webhook/call-status"
            ),
            "StatusCallbackMethod": "POST",
        }
        with client.client(company) as sdk:
            known = settings.voiceml_phone_app_sid
            if known:
                try:
                    sdk.applications.update(
                        known,
                        UpdateApplicationRequest(
                            VoiceUrl=url, VoiceMethod="POST", **events
                        ),
                    )
                    known = True
                except voiceml.NotFoundError:
                    # gone from the account (another provider, say): a new one
                    _logger.info("TwiML App %s is gone, creating one", known)
                    known = False
            if not known:
                app = sdk.applications.create(
                    CreateApplicationRequest(
                        FriendlyName=f"Odoo browser phone: {company.name}"[:64],
                        VoiceUrl=url,
                        VoiceMethod="POST",
                        **events,
                    )
                )
                if not APP_SID.fullmatch(app.sid or ""):
                    # Odoo cannot keep it: remove it rather than leave it behind
                    try:
                        sdk.applications.delete(app.sid)
                    except voiceml.VoiceMLError as exc:
                        _logger.warning("TwiML App %s left behind: %s", app.sid, exc)
                    raise UserError(
                        self.env._(
                            "The provider answered a TwiML App SID Odoo cannot use: %s",
                            app.sid,
                        )
                    )
                settings.voiceml_phone_app_sid = app.sid
        return company._voiceml_notify(
            self.env._("The TwiML App now routes browser calls to Odoo.")
        )
