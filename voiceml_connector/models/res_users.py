import hashlib

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .voiceml_number import E164

# colleagues the panel lists for one search
MAX_COLLEAGUES = 15
# calls the panel's recent list shows at most
MAX_RECENT = 100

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
    voiceml_ring_browser = fields.Boolean(
        "Ring Browser Phone",
        company_dependent=True,
        copy=False,
        groups="voiceml_connector.group_voiceml_admin",
        help="Ring this user's browser phone for calls to them, alongside their "
        "VoiceML Phone when they have one.",
    )
    # where the SIP phone before 19.0.2.0.0 kept this user's favorites in the
    # browser; set by the upgrade, so each browser of the user moves its own
    voiceml_phone_favorites_from = fields.Char(copy=False, groups="base.group_system")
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
        country).
        """
        if not self.env.user.has_group(
            "voiceml_connector.group_voiceml_user"
        ) or not isinstance(number, str):
            return False
        number = number.strip()[:64]
        destination = number and self._phone_format(number=number)
        return destination if destination and E164.match(destination) else False

    @api.model
    def voiceml_phone_registration(self):
        """The current user's browser phone: which SDK, a token, the held call.

        Empty for a user who may not have a phone; without a token when the
        company has not set the phone up.
        """
        user = self.env.user
        if not (
            user._is_internal()
            and user.has_group("voiceml_connector.group_voiceml_user")
        ):
            return {}
        company = self.env.company
        answer = {"sdk": company.sudo().voiceml_provider}
        if not company._voiceml_phone_ready():
            return answer
        answer["token"] = company._voiceml_phone_token(
            user._voiceml_phone_identity(company)
        )
        answer["held"] = self.env["voiceml.phone.call"].sudo()._held_for(user, company)
        legacy = user.sudo().voiceml_phone_favorites_from
        if legacy:
            answer["favorites_from"] = legacy
        return answer

    @api.model
    def voiceml_phone_held(self):
        """The current user's call on hold in this company, or False."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return False
        return self.env["voiceml.phone.call"].sudo()._held_for(user, self.env.company)

    def _voiceml_phone_identity(self, company=None):
        """The client address of this user in ``company``, else the current one.

        It names the database too, so two databases on one account never ring
        each other's users. It is also the name of the user's hold queue.
        """
        user = self.ensure_one()
        company = company or self.env.company
        namespace = hashlib.sha256(
            self.env["ir.config_parameter"].sudo().get_param("database.uuid").encode()
        ).hexdigest()[:16]
        return f"odoo_{namespace}_{company.id}_{user.id}"

    def _voiceml_reachable(self, company):
        """Whether a call can ring this user in ``company``: phone or browser."""
        self.ensure_one()
        return bool(self.voiceml_phone or self._voiceml_browser_client(company))

    def _voiceml_browser_client(self, company):
        """The identity to ring for calls to this user, or False."""
        self.ensure_one()
        if (
            self.active
            and not self.share
            and company in self.company_ids
            and self.with_company(company).voiceml_ring_browser
            and self.with_user(self)
            .with_context(allowed_company_ids=[company.id])
            .has_group("voiceml_connector.group_voiceml_user")
            and company._voiceml_phone_ready()
        ):
            return self._voiceml_phone_identity(company)
        return False

    @api.model
    def voiceml_phone_colleagues(self, query=""):
        """Colleagues the current user can transfer a call to, by name."""
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        company = self.env.company
        query = query.strip()[:64] if isinstance(query, str) else ""
        domain = [
            ("share", "=", False),
            ("company_ids", "in", company.id),
            ("id", "!=", user.id),
            (
                "group_ids",
                "in",
                self.env.ref("voiceml_connector.group_voiceml_user").id,
            ),
        ]
        if query:
            domain.append(("name", "ilike", query))
        colleagues = self.sudo().search(domain, order="name, id", limit=100)
        return [
            {"id": colleague.id, "name": colleague.name}
            for colleague in colleagues.filtered(
                lambda colleague: colleague._voiceml_reachable(company)
            )[:MAX_COLLEAGUES]
        ]

    def _voiceml_transfer_target(self, user_id, company):
        """The colleague ``user_id`` a call may be transferred to, or an error."""
        self.ensure_one()
        target = self.sudo().browse(user_id if isinstance(user_id, int) else 0).exists()
        if not (
            target
            and target != self
            and target.active
            and not target.share
            and company in target.company_ids
            and target.with_user(target)
            .with_context(allowed_company_ids=[company.id])
            .has_group("voiceml_connector.group_voiceml_user")
            and target._voiceml_reachable(company)
        ):
            raise UserError(self.env._("This colleague cannot take a call right now."))
        return target

    @api.model
    def voiceml_phone_recent(self, limit=40):
        """The current user's latest calls in this company, for the panel.

        Each outcome is named from the user's side: a call to them was
        answered, missed, or left a voicemail; one they placed was answered,
        not answered, busy, cancelled or failed.
        """
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            return []
        limit = limit if isinstance(limit, int) and 0 < limit <= MAX_RECENT else 40
        calls = self.env["voiceml.call"].search(
            [
                ("company_id", "=", self.env.company.id),
                # the calls the user may read as a VoiceML user (rule_call_own)
                "|",
                "|",
                ("user_id", "=", user.id),
                ("handoff_target_id", "=", user.id),
                ("ring_user_ids", "in", user.ids),
            ],
            order="create_date desc, id desc",
            limit=limit,
        )
        return [call._voiceml_recent_line() for call in calls]
