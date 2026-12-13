import re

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
EXTENSION = re.compile(r"[0-9]{1,6}")


class ResUsers(models.Model):
    _inherit = "res.users"

    voiceml_phone = fields.Char("VoiceML Phone", help="Your own phone, in E.164 form.")
    voiceml_ring_sip = fields.Boolean(
        "Ring VoiceML Browser",
        company_dependent=True,
        copy=False,
        groups="voiceml_connector.group_voiceml_admin",
        help="Ring the mapped SIP extension alongside the forwarding phone, if set.",
    )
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

    @api.constrains("voiceml_caller_id_id")
    def _check_voiceml_caller_id(self):
        # users write this field on themselves: the view domain is not enough
        for user in self.sudo():
            caller_id = user.voiceml_caller_id_id
            if caller_id and (
                caller_id.state != "validated"
                or caller_id.company_id not in user.company_ids
            ):
                raise ValidationError(
                    self.env._("Choose a validated caller ID of one of your companies.")
                )

    @api.model
    def voiceml_dial_number(self, number):
        """What the browser phone dials for ``number``, or False.

        An E.164 number, formatted like click-to-call does (from the company's
        country), or a short internal extension as it is.
        """
        if not self.env.user.has_group(
            "voiceml_connector.group_voiceml_user"
        ) or not isinstance(number, str):
            return False
        number = number.strip()[:64]
        if EXTENSION.fullmatch(number):
            return number
        destination = number and self._phone_format(number=number)
        return destination if destination and E164.match(destination) else False

    @api.model
    def voiceml_webphone(self):
        """The current user's own webphone registration, and nothing else."""
        if not self.env.user.has_group("voiceml_connector.group_voiceml_user"):
            return {}
        credential = self._voiceml_webphone_credential()
        return credential._voiceml_webphone() if credential else {}

    def _voiceml_inbound_uri(self, company):
        """Use the same company and credential as the user's browser registration."""
        self.ensure_one()
        if not (
            company.sudo().voiceml_provider == "voiceml"
            and self.active
            and not self.share
            and company in self.company_ids
            and self.with_company(company).voiceml_ring_sip
        ):
            return False
        user = self.with_user(self).with_context(allowed_company_ids=[company.id])
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        credential = user._voiceml_webphone_credential()
        if not credential or credential.domain_id.company_id != company:
            return False
        return f"sip:{credential.username}@{credential.domain_id.domain_name}"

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
