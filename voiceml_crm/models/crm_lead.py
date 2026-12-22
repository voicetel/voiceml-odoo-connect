from odoo import api, fields, models
from odoo.exceptions import UserError


class CrmLead(models.Model):
    _inherit = "crm.lead"

    voiceml_call_count = fields.Integer(
        compute="_compute_voiceml_call_count",
        groups="voiceml_connector.group_voiceml_user",
    )
    voiceml_latest_recorded_summary = fields.Text(
        string="Latest Recorded Call Summary",
        compute="_compute_voiceml_latest_recorded_summary",
        groups="voiceml_connector.group_voiceml_user",
    )

    def _voiceml_call_domain(self):
        return [
            ("record_model_id", "=", self.env["ir.model"]._get_id(self._name)),
            ("record_res_id", "in", self.ids),
        ]

    @api.depends_context("uid", "company", "allowed_company_ids")
    def _compute_voiceml_call_count(self):
        counts = dict(
            self.env["voiceml.call"]._read_group(
                self._voiceml_call_domain(), ["record_res_id"], ["__count"]
            )
        )
        for lead in self:
            lead.voiceml_call_count = counts.get(lead.id, 0)

    @api.depends_context("uid", "company", "allowed_company_ids")
    def _compute_voiceml_latest_recorded_summary(self):
        summaries = {}
        if self:
            calls = self.env["voiceml.call"].search_fetch(
                self._voiceml_call_domain() + [("analysis_state", "=", "completed")],
                ["record_res_id", "summary"],
                order="date_end desc, id desc",
            )
            for call in calls:
                summaries.setdefault(call.record_res_id, call.summary)
        for lead in self:
            lead.voiceml_latest_recorded_summary = summaries.get(lead.id)

    def action_voiceml_calls(self):
        self.ensure_one()
        self.check_access("read")
        self.env["voiceml.call"].check_access("read")
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("VoiceML Calls"),
            "res_model": "voiceml.call",
            "view_mode": "list,form",
            "domain": self._voiceml_call_domain(),
        }

    def action_voiceml_callback(self):
        self.ensure_one()
        self.check_access("read")
        if self.company_id and self.company_id != self.env.company:
            raise UserError(self.env._("Switch to the lead's company before calling."))
        return self.env["voiceml.call"]._voiceml_click_to_call(
            self.phone_sanitized or self.phone, record=self
        )
