from odoo import api, fields, models
from odoo.exceptions import UserError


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
    voiceml_attachment_ids = fields.Many2many(
        "ir.attachment",
        "voiceml_sms_composer_attachment_rel",
        "composer_id",
        "attachment_id",
        string="Attachments",
    )

    @api.depends_context("company")
    def _compute_voiceml_sms(self):
        self.voiceml_sms = self.env.company.sudo().voiceml_sms

    def _prepare_mass_sms_values(self, records):
        values = super()._prepare_mass_sms_values(records)
        for record in records:
            if record.id not in values:
                continue
            record_company = (
                record.company_id
                if "company_id" in record._fields and record.company_id
                else self.env.company
            )
            values[record.id]["voiceml_company_id"] = record_company.id
        return values

    def _action_send_sms(self):
        company = self.env.company
        attachments = self.voiceml_attachment_ids
        if attachments and not self.voiceml_sms:
            raise UserError(
                self.env._("Attachments require VoiceML SMS for this company.")
            )
        if attachments:
            companies = company
            if self.composition_mode in ("comment", "mass"):
                records = self._get_records()
                if records and "company_id" in records._fields:
                    companies = records.mapped("company_id")
                    if any(not record.company_id for record in records):
                        companies |= company
                    companies = companies or company
            for target_company in companies:
                self.env["sms.sms"]._voiceml_checked_media(
                    attachments, self.env.user, target_company
                )
        # the SMS records are created deep inside mail; Odoo's default_* context
        # keys reach them, and no other model has a field of this name
        context = {}
        if self.voiceml_number_id:
            context["default_voiceml_number_id"] = self.voiceml_number_id.id
        if self.voiceml_sms:
            context["voiceml_company_id"] = company.id
        if attachments:
            context["voiceml_attachment_ids"] = attachments.ids
            context["voiceml_defer_mms"] = True
        composer = self.with_context(**context) if context else self
        result = super(SmsComposer, composer)._action_send_sms()
        if attachments:
            messages = self.env["mail.message"]
            if getattr(result, "_name", None) == "mail.message":
                messages = result
            elif hasattr(result, "mapped"):
                messages = result.mapped("mail_message_id")
            if messages:
                self.env["sms.sms"]._voiceml_link_message_attachments(
                    messages, attachments, self.env.user, company
                )
        return result
