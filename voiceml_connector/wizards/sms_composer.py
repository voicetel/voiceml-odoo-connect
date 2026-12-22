from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools.sms_api import VOICEML_SMS_CONTEXT_KEYS


class SmsComposer(models.TransientModel):
    _inherit = "sms.composer"

    voiceml_number_id = fields.Many2one(
        "voiceml.number",
        "Send From",
        domain=lambda self: [
            ("company_id", "=", self.env.company.id),
            ("ignored", "=", False),
        ],
        help="Leave empty to use the company's Default SMS Number.",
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

    def _voiceml_clean_context(self):
        """Caller context without VoiceML routing and media flags."""
        return {
            key: value
            for key, value in self.env.context.items()
            if key not in VOICEML_SMS_CONTEXT_KEYS
            and key != "default_voiceml_number_id"
        }

    def _action_send_sms(self):
        company = self.env.company
        user = self.env.user
        if company.id not in user._get_company_ids():
            raise UserError(self.env._("Unknown company."))
        attachments = self.voiceml_attachment_ids
        if attachments and not self.voiceml_sms:
            raise UserError(
                self.env._(
                    "Attachments need Send SMS via the Voice Provider for this company."
                )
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
                    attachments, user, target_company
                )
        # the SMS records are created deep inside mail through sudo(); pass only
        # context derived from this validated composer, never incoming flags
        context = self._voiceml_clean_context()
        if self.voiceml_number_id:
            # default_* keys are stripped when sudo() elevates a non-superuser.
            context["default_voiceml_number_id"] = self.voiceml_number_id.id
            context["voiceml_number_id"] = self.voiceml_number_id.id
        context["voiceml_company_id"] = company.id
        if attachments:
            context["voiceml_attachment_ids"] = attachments.ids
            context["voiceml_defer_mms"] = True
        composer = self.with_env(self.env(context=context))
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
