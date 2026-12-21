from odoo import api, fields, models
from odoo.exceptions import AccessError


class VoiceMLSmsRead(models.Model):
    """How far a user has read a conversation with a number."""

    _name = "voiceml.sms.read"
    _description = "Read SMS Conversation"

    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    number = fields.Char(required=True)
    # the newest message of the conversation the user has seen
    last_message_id = fields.Integer(required=True, default=0)

    _user_number_uniq = models.Constraint(
        "UNIQUE (user_id, company_id, number)", "A conversation is read once per user."
    )

    def write(self, vals):
        company_id = vals.get("company_id")
        if company_id and not self.env.su and company_id not in self.env.companies.ids:
            raise AccessError(
                self.env._("The SMS read position company must be active.")
            )
        return super().write(vals)

    @api.model
    def _marks(self, user, company, numbers):
        rows = self.search(
            [
                ("user_id", "=", user.id),
                ("company_id", "=", company.id),
                ("number", "in", list(numbers)),
            ]
        )
        return {row.number: row.last_message_id for row in rows}

    @api.model
    def _mark(self, user, company, number, message_id):
        row = self.search(
            [
                ("user_id", "=", user.id),
                ("company_id", "=", company.id),
                ("number", "=", number),
            ],
            limit=1,
        )
        if not row:
            self.create(
                {
                    "user_id": user.id,
                    "company_id": company.id,
                    "number": number,
                    "last_message_id": message_id,
                }
            )
        elif row.last_message_id < message_id:
            row.last_message_id = message_id
