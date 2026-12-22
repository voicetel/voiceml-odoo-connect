from odoo import api, models
from odoo.exceptions import UserError

from odoo.addons.voiceml_connector.models.voiceml_call import STATUS_RANK

# Terminal statuses share the last rank in the connector's lifecycle ordering.
TERMINAL_STATUSES = frozenset(
    status for status, rank in STATUS_RANK.items() if rank == max(STATUS_RANK.values())
)


class VoiceMLCall(models.Model):
    _inherit = "voiceml.call"

    @api.model
    def _voiceml_browser_origin(self, number, lead_id, user):
        if not isinstance(lead_id, int) or lead_id <= 0:
            return super()._voiceml_browser_origin(number, lead_id, user)
        company = self.env.company
        leads = (
            self.env["crm.lead"]
            .with_user(user)
            .with_context(allowed_company_ids=[company.id])
        )
        if company not in user.sudo().company_ids or not leads.has_access("read"):
            return leads.browse()
        return leads.search(
            [
                ("id", "=", lead_id),
                ("company_id", "in", [False, company.id]),
                ("phone_sanitized", "=", number),
            ],
            limit=1,
        )

    def _voiceml_matching_lead(self):
        self.ensure_one()
        # Webhook users do not have CRM access. Restrict the elevated lookup to
        # active records of the call's exact company and the other party's number.
        leads = self.env["crm.lead"].sudo()
        number = self.from_number if self.direction == "inbound" else self.to_number
        if not number:
            return leads.browse()
        matches = leads.search(
            [
                ("company_id", "=", self.company_id.id),
                ("phone_sanitized", "=", number),
                ("active", "=", True),
                ("stage_id.is_won", "!=", True),
            ],
            limit=2,
        )
        return matches if len(matches) == 1 else leads.browse()

    def _voiceml_link_lead(self, lead):
        self.ensure_one()
        self.sudo().write(
            {
                "record_model_id": self.env["ir.model"]._get_id("crm.lead"),
                "record_res_id": lead.id,
            }
        )

    def _voiceml_lead_note_audience_ok(self, lead):
        """Whether the lead's assignee may read the call details in chatter.

        Everyone who can read a lead reads its chatter. Unassigned leads are
        shared with all salespeople and company-less leads across companies,
        so call metadata is only logged when the lead is of the call's company
        and its assignee is allowed to read the call itself.
        """
        self.ensure_one()
        if not lead or not lead.company_id or lead.company_id != self.company_id:
            return False
        viewer = lead.user_id.sudo()
        if not viewer or not viewer.has_group("voiceml_connector.group_voiceml_user"):
            return False
        if self.company_id not in viewer.company_ids:
            return False
        if viewer.has_group("voiceml_connector.group_voiceml_admin"):
            return True
        call = self.sudo()
        participants = (
            call.user_id
            | call.handoff_target_id
            | call.peer_user_id
            | call.ring_user_ids
        )
        return viewer in participants

    def _voiceml_post_crm_summary(self, lead):
        if self._voiceml_lead_note_audience_ok(lead):
            lead.sudo()._message_log(body=self._voiceml_summary_body())

    def _voiceml_post_summary(self):
        super()._voiceml_post_summary()
        if not self.record_model_id:
            lead = self._voiceml_matching_lead()
            if lead:
                self._voiceml_link_lead(lead)
        elif self.record_model_id.id == self.env["ir.model"]._get_id("crm.lead"):
            lead = self.env["crm.lead"].sudo().browse(self.record_res_id).exists()
            if not lead:
                # The linked lead was deleted or merged away: drop the dangling
                # link instead of keeping an unusable reference or reposting
                # this call's summary onto another lead with the same number.
                self.sudo().write({"record_model_id": False, "record_res_id": False})
                self.invalidate_recordset(["record_model_id", "record_res_id"])
        else:
            return
        self._voiceml_post_crm_summary(lead)

    def action_voiceml_create_lead(self):
        self.ensure_one()
        self.check_access("read")
        self.lock_for_update()
        if self.record_model_id:
            if self.record_model_id.id == self.env["ir.model"]._get_id("crm.lead"):
                if self.env["crm.lead"].sudo().browse(self.record_res_id).exists():
                    return self.action_open_record()
                # The linked lead is gone: replace the dangling link below.
            else:
                raise UserError(self.env._("This call is already linked to a record."))

        number = self.from_number if self.direction == "inbound" else self.to_number
        if self.direction not in ("inbound", "outbound") or not number:
            raise UserError(
                self.env._(
                    "Only an inbound or outbound call with an external number "
                    "can create a lead."
                )
            )
        lead = (
            self.env["crm.lead"]
            .with_company(self.company_id)
            .create(
                {
                    "name": self.env._(
                        "Call with %s", self.partner_id.name or number or self.sid
                    ),
                    "type": "lead",
                    "company_id": self.company_id.id,
                    "partner_id": self.partner_id.id,
                    "phone": number,
                }
            )
        )
        self._voiceml_link_lead(lead)
        if self.status in TERMINAL_STATUSES:
            self._voiceml_post_crm_summary(lead)
        return self.action_open_record()
