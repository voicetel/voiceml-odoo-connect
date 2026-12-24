from datetime import datetime
from zoneinfo import ZoneInfo

from voiceml.models import CreateCallRequest

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from ..tools import client
from .voiceml_call import CALL_SID
from .voiceml_number import E164


class ResPartner(models.Model):
    _inherit = "res.partner"

    voiceml_ai_consent = fields.Selection(
        [("express", "Prior Express"), ("written", "Prior Express Written")],
        "AI Call Consent",
        tracking=True,
    )
    voiceml_ai_consent_source = fields.Char("Consent Source", tracking=True)
    voiceml_ai_consent_date = fields.Datetime("Consent Date", tracking=True)
    voiceml_ai_consent_scope = fields.Char("Consent Scope", tracking=True)
    voiceml_ai_consent_revoked = fields.Datetime("Consent Revoked", tracking=True)

    def action_voiceml_agent_call(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Call with an AI Agent"),
            "res_model": "voiceml.agent",
            "view_mode": "list,form",
            "domain": [("active", "=", True)],
            "context": {"voiceml_partner_id": self.id},
        }

    def _voiceml_check_consent(self, now):
        self.ensure_one()
        complete = (
            self.voiceml_ai_consent
            and (self.voiceml_ai_consent_source or "").strip()
            and self.voiceml_ai_consent_date
            and (self.voiceml_ai_consent_scope or "").strip()
        )
        if not complete or self.voiceml_ai_consent_revoked:
            raise UserError(
                self.env._("Record complete, unrevoked AI-call consent before calling.")
            )
        if self.voiceml_ai_consent_date > now.replace(tzinfo=None):
            raise UserError(
                self.env._("The AI-call consent date cannot be in the future.")
            )

    def voiceml_agent_call(self, agent):
        self.ensure_one()
        agent.ensure_one()
        if not self.env.user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users can place agent calls."))
        self.check_access("read")
        agent.check_access("read")
        company = agent.company_id
        if (
            not agent.active
            or company != self.env.company
            or (self.company_id and self.company_id != company)
        ):
            raise UserError(
                self.env._("Choose an active agent of the current company.")
            )
        now = datetime.now(ZoneInfo("UTC"))
        self._voiceml_check_consent(now)
        if not agent._voiceml_window_open(self, now):
            raise UserError(
                self.env._("The partner is outside the agent's calling window.")
            )
        destination = self._phone_format()
        if not destination or not E164.fullmatch(destination):
            raise UserError(self.env._("The partner needs a valid E.164 phone number."))
        caller = self.env["voiceml.caller.id"].search(
            [
                ("company_id", "=", company.id),
                ("state", "=", "validated"),
                ("is_default", "=", True),
            ],
            limit=1,
        )
        line = self.env["voiceml.number"].search(
            [("company_id", "=", company.id), ("ignored", "=", False)], limit=1
        )
        sender = caller.phone or line.phone
        status_url = company._voiceml_signed_url("/voiceml/webhook/call-status")
        if not (sender and status_url):
            raise UserError(
                self.env._("Sync a number and use an https base URL first.")
            )
        # the call's relay secret: made before the call, which has no SID yet
        binding = self.env["voiceml.call"]._voiceml_relay_new_binding()
        with client.client(company) as sdk:
            remote = sdk.calls.create(
                CreateCallRequest(
                    to=destination,
                    from_=sender,
                    twiml=agent._voiceml_twiml(binding).decode(),
                    status_callback=status_url,
                    status_callback_method="POST",
                    status_callback_event=["answered", "completed"],
                    machine_detection="Enable",
                    async_amd=True,
                    async_amd_status_callback=company._voiceml_signed_url(
                        "/voiceml/webhook/amd"
                    ),
                    async_amd_status_callback_method="POST",
                    time_limit=agent.max_duration,
                )
            )
        if not CALL_SID.fullmatch(remote.sid or ""):
            raise UserError(self.env._("The provider returned no valid Call SID."))
        return (
            self.env["voiceml.call"]
            .sudo()
            ._voiceml_log(
                company,
                remote.sid,
                "outbound",
                sender,
                destination,
                partner_id=self.id,
                user_id=self.env.user.id,
                agent_id=agent.id,
                relay_binding=binding,
            )
        )
