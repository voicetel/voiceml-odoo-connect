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

    def _voiceml_relink(self, target):
        """Point the calls and browser calls of these leads at ``target``.

        Calls refer to a lead by model and id, which Odoo's merge and delete do
        not follow; ``target`` empty clears the link.
        """
        model = self.env["ir.model"]._get_id(self._name)
        links = [("record_model_id", "=", model), ("record_res_id", "in", self.ids)]
        unlink = {"record_model_id": False, "record_res_id": 0}
        for kind in ("voiceml.call", "voiceml.phone.call"):
            calls = self.env[kind].sudo().search(links)
            # a call follows only into a lead its company may have: a merge
            # across companies leaves the other company's calls unlinked
            moved = calls.filtered(
                lambda call: target
                and (not target.company_id or call.company_id == target.company_id)
            )
            if moved:
                moved.write({"record_res_id": target.id})
            (calls - moved).write(unlink)

    def _merge_dependences(self, opportunities):
        result = super()._merge_dependences(opportunities)
        # the merged leads' calls follow their messages to the lead that is kept
        opportunities._voiceml_relink(self)
        return result

    def unlink(self):
        # a deleted lead's calls become unlinked again, so a lead can be made anew
        self._voiceml_relink(self.browse())
        return super().unlink()

    def action_voiceml_callback(self):
        self.ensure_one()
        self.check_access("read")
        if self.company_id and self.company_id != self.env.company:
            raise UserError(self.env._("Switch to the lead's company before calling."))
        return self.env["voiceml.call"]._voiceml_click_to_call(
            self.phone_sanitized or self.phone, record=self
        )
