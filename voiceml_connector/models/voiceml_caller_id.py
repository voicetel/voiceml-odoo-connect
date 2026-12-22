from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import mute_logger

from ..tools import client
from .voiceml_number import E164


class VoiceMLCallerId(models.Model):
    _name = "voiceml.caller.id"
    _description = "VoiceML Caller ID"
    _order = "phone"
    _rec_name = "phone"

    phone = fields.Char("Number", required=True)
    name = fields.Char()
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    kind = fields.Selection(
        [("did", "Account Number"), ("external", "External Number")],
        required=True,
        default="external",
    )
    sid = fields.Char("SID", readonly=True, copy=False)
    state = fields.Selection(
        [
            ("new", "New"),
            ("pending", "Calling"),
            ("validated", "Validated"),
            ("failed", "Failed"),
        ],
        default="new",
        readonly=True,
        copy=False,
    )
    validation_code = fields.Char(readonly=True, copy=False)
    is_default = fields.Boolean("Default", copy=False)

    _phone_uniq = models.Constraint(
        "UNIQUE (company_id, phone)", "This caller ID already exists."
    )
    _default_uniq = models.UniqueIndex(
        "(company_id) WHERE is_default",
        "Each company has one default caller ID.",
    )

    @api.constrains("phone")
    def _check_phone(self):
        for caller_id in self:
            if not E164.fullmatch(caller_id.phone):
                raise ValidationError(
                    self.env._("Use an E.164 number, such as +15005550006.")
                )

    @api.constrains("is_default", "state", "company_id")
    def _check_default(self):
        for caller_id in self.filtered("is_default"):
            if caller_id.state != "validated":
                raise ValidationError(
                    self.env._("Only a validated caller ID can be the default.")
                )
            if (
                self.search_count(
                    [
                        ("company_id", "=", caller_id.company_id.id),
                        ("is_default", "=", True),
                    ]
                )
                > 1
            ):
                raise ValidationError(
                    self.env._("Each company has one default caller ID.")
                )

    def _unique_error(self, exc):
        if exc.diag.constraint_name == self._default_uniq.full_name(self):
            message = "Each company has one default caller ID."
        elif exc.diag.constraint_name == self._phone_uniq.full_name(self):
            message = "This caller ID already exists."
        else:
            message = "The caller ID violates a uniqueness constraint."
        return self.env._(message)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("phone"):
                vals["phone"] = (
                    self._phone_format(number=vals["phone"]) or vals["phone"]
                )
        try:
            with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                records = super().create(vals_list)
                records.flush_recordset()
        except UniqueViolation as exc:
            raise ValidationError(self._unique_error(exc)) from exc
        return records

    def write(self, vals):
        if "phone" in vals and self.filtered(lambda c: c.state != "new"):
            raise UserError(self.env._("Add a new caller ID to use another number."))
        if vals.get("phone"):
            # formatted as on creation, so that the same number is the same text
            phone = self.browse()._phone_format(number=vals["phone"])
            vals = {**vals, "phone": phone or vals["phone"]}
        if not ({"is_default", "company_id"} & set(vals)):
            return super().write(vals)
        try:
            with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                result = super().write(vals)
                self.flush_recordset()
        except UniqueViolation as exc:
            raise ValidationError(self._unique_error(exc)) from exc
        return result

    def action_set_default(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            self.search(
                [("company_id", "=", self.company_id.id), ("is_default", "=", True)]
            ).write({"is_default": False})
            self.write({"is_default": True})

    def action_verify(self):
        self.ensure_one()
        self.check_access("write")
        if self.kind != "external" or self.state == "validated":
            raise UserError(
                self.env._("Only an unverified external number can be verified.")
            )
        callback = self.company_id._voiceml_signed_url(
            "/voiceml/webhook/caller-id", f"caller_id={self.id}"
        )
        if not callback:
            raise UserError(
                self.env._("Odoo's base URL must use https for the voice provider.")
            )
        with client.client(self.company_id) as sdk:
            request = sdk.outgoing_caller_ids.create(
                phone_number=self.phone,
                friendly_name=(self.name or self.phone)[:64],
                status_callback=callback,
                status_callback_method="POST",
            )
        self.write(
            {
                "state": "pending",
                "validation_code": (request.validation_code or "")[:12],
            }
        )
