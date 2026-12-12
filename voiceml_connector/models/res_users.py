from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .voiceml_number import E164

USER_FIELDS = [
    "voiceml_phone",
    "voiceml_ring_timeout",
    "voiceml_caller_id_id",
    "voiceml_greeting",
    "voiceml_screen",
]


class ResUsers(models.Model):
    _inherit = "res.users"

    voiceml_phone = fields.Char("VoiceML Phone", help="Your own phone, in E.164 form.")
    voiceml_ring_timeout = fields.Integer("Ring Timeout", default=20)
    voiceml_caller_id_id = fields.Many2one(
        "voiceml.caller.id",
        "Outgoing Caller ID",
        domain="[('state', '=', 'validated'), ('company_id', 'in', company_ids)]",
    )
    voiceml_greeting = fields.Text("Voicemail Greeting")
    voiceml_screen = fields.Boolean(
        "Screen Calls",
        default=True,
        help="Hear who is calling and press 1 to accept, so your mobile's "
        "voicemail never takes the call.",
    )

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + USER_FIELDS

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + USER_FIELDS

    @api.onchange("voiceml_phone")
    def _onchange_voiceml_phone(self):
        if self.voiceml_phone:
            self.voiceml_phone = (
                self._phone_format(number=self.voiceml_phone) or self.voiceml_phone
            )

    @api.constrains("voiceml_phone", "voiceml_ring_timeout")
    def _check_voiceml(self):
        for user in self:
            if user.voiceml_phone and not E164.match(user.voiceml_phone):
                raise ValidationError(
                    self.env._("Use an E.164 number, such as +15005550006.")
                )
            if not 5 <= user.voiceml_ring_timeout <= 600:
                raise ValidationError(
                    self.env._("The ring timeout is 5 to 600 seconds.")
                )

    @api.model
    def voiceml_webphone(self):
        """The current user's own webphone registration, and nothing else."""
        if not self.env.user.has_group("voiceml_connector.group_voiceml_user"):
            return {}
        credential = self._voiceml_webphone_credential()
        return credential._voiceml_webphone() if credential else {}

    @api.model
    def _voiceml_webphone_credential(self):
        return (
            self.env["voiceml.sip.credential"]
            .sudo()
            .search(
                [
                    ("user_id", "=", self.env.uid),
                    ("company_id", "=", self.env.company.id),
                    ("domain_id", "!=", False),
                    ("password", "!=", False),
                ],
                limit=1,
            )
        )
