import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import timedelta

from psycopg2.errors import UniqueViolation
from voiceml.models import UpdateApplicationRequest

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.voiceml_connector.models.voiceml_call import CALL_SID
from odoo.addons.voiceml_connector.models.voiceml_number import E164
from odoo.addons.voiceml_connector.tools import client

_logger = logging.getLogger(__name__)

TOKEN_TTL = 300
TICKET_TTL = timedelta(minutes=2)
TICKET_KEEP = timedelta(days=1)
TICKET = re.compile(r"^[A-Za-z0-9_-]{32}$")


def _encoded(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _validated_in(caller_id, company):
    """A caller ID only this company may present."""
    return caller_id.state == "validated" and caller_id.company_id == company


class ResCompany(models.Model):
    _inherit = "res.company"

    voiceml_twilio_phone_enabled = fields.Boolean(
        "Twilio Browser Transport", groups="base.group_system", copy=False
    )
    voiceml_twilio_signing_sid = fields.Char("API Key SID", groups="base.group_system")
    voiceml_twilio_signing_secret = fields.Char(
        "API Key Secret", groups="base.group_system", copy=False
    )
    voiceml_twilio_phone_app_sid = fields.Char(
        "TwiML App SID", groups="base.group_system"
    )

    @api.constrains(
        "voiceml_twilio_signing_sid",
        "voiceml_twilio_phone_app_sid",
    )
    def _check_twilio_phone(self):
        for company in self:
            company = company.sudo()
            key = company.voiceml_twilio_signing_sid
            app = company.voiceml_twilio_phone_app_sid
            if (key and not re.fullmatch(r"SK[0-9a-fA-F]{32}", key)) or (
                app and not re.fullmatch(r"AP[0-9a-fA-F]{32}", app)
            ):
                raise ValidationError(
                    self.env._("Enter valid Twilio API Key and TwiML App SIDs.")
                )

    def _twilio_phone_configured(self):
        self.ensure_one()
        return (
            re.fullmatch(r"AC[0-9a-fA-F]{32}", self.voiceml_account_sid or "")
            and re.fullmatch(
                r"SK[0-9a-fA-F]{32}", self.voiceml_twilio_signing_sid or ""
            )
            and bool((self.voiceml_twilio_signing_secret or "").strip())
            and re.fullmatch(
                r"AP[0-9a-fA-F]{32}", self.voiceml_twilio_phone_app_sid or ""
            )
        )

    def _voiceml_twilio_ready(self):
        """Whether this company's users place calls from their browser."""
        self.ensure_one()
        settings = self.sudo()
        return bool(
            self.voiceml_provider == "twilio"
            and settings.voiceml_twilio_phone_enabled
            and settings._twilio_phone_configured()
            and self._voiceml_signed_url("/voiceml/webhook/twilio/app")
        )

    def _twilio_phone_token(self, identity):
        self.ensure_one()
        now = int(time.time())
        segments = (
            {"alg": "HS256", "typ": "JWT", "cty": "twilio-fpa;v=1"},
            {
                "iss": self.voiceml_twilio_signing_sid,
                "sub": self.voiceml_account_sid,
                "iat": now,
                "exp": now + TOKEN_TTL,
                "jti": f"{self.voiceml_twilio_signing_sid}-{secrets.token_hex(16)}",
                "grants": {
                    "identity": identity,
                    "voice": {
                        "incoming": {"allow": True},
                        "outgoing": {
                            "application_sid": self.voiceml_twilio_phone_app_sid
                        },
                    },
                },
            },
        )
        claims = ".".join(
            _encoded(json.dumps(segment).encode()) for segment in segments
        )
        signature = hmac.digest(
            self.voiceml_twilio_signing_secret.strip().encode(),
            claims.encode(),
            "sha256",
        )
        return f"{claims}.{_encoded(signature)}"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    voiceml_twilio_phone_enabled = fields.Boolean(
        related="company_id.voiceml_twilio_phone_enabled", readonly=False
    )
    voiceml_twilio_signing_sid = fields.Char(
        related="company_id.voiceml_twilio_signing_sid", readonly=False
    )
    voiceml_twilio_signing_secret = fields.Char(
        related="company_id.voiceml_twilio_signing_secret", readonly=False
    )
    voiceml_twilio_phone_app_sid = fields.Char(
        related="company_id.voiceml_twilio_phone_app_sid", readonly=False
    )

    def action_voiceml_twilio_route_app(self):
        """Point the TwiML App's Voice URL at this Odoo, so browsers can call."""
        company = self.company_id
        company._voiceml_check_admin()
        url = company._voiceml_signed_url("/voiceml/webhook/twilio/app")
        if not (url and company._twilio_phone_configured()):
            raise UserError(
                self.env._(
                    "Set the Twilio browser transport and use an https base URL."
                )
            )
        with client.client(company) as sdk:
            sdk.applications.update(
                company.voiceml_twilio_phone_app_sid,
                UpdateApplicationRequest(VoiceUrl=url, VoiceMethod="POST"),
            )
        return company._voiceml_notify(
            self.env._("The TwiML App now routes browser calls to Odoo.")
        )


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def voiceml_twilio_registration(self):
        user = self.env.user
        if not (
            user._is_internal()
            and user.has_group("voiceml_connector.group_voiceml_user")
        ):
            return {}
        company = self.env.company.sudo()
        if company.voiceml_provider != "twilio":
            return {}
        if not (
            company.voiceml_twilio_phone_enabled and company._twilio_phone_configured()
        ):
            return {"provider": "twilio"}
        return {
            "provider": "twilio",
            "token": company._twilio_phone_token(
                self.env.user._voiceml_twilio_identity(self.env.company)
            ),
        }

    def _voiceml_twilio_identity(self, company=None):
        """The client address of this user in ``company``, else the current one."""
        user = self.ensure_one()
        company = company or self.env.company
        namespace = hashlib.sha256(
            self.env["ir.config_parameter"].sudo().get_param("database.uuid").encode()
        ).hexdigest()[:16]
        return f"odoo_{namespace}_{company.id}_{user.id}"


class VoiceMLCall(models.Model):
    _inherit = "voiceml.call"

    @api.model
    def action_twilio_browser_call(self, number, lead_id=False):
        """Authorize one browser call. The browser gets a ticket, nothing else.

        The provider sends the ticket back when the browser calls, so the
        destination is read from Odoo, never from the browser's request.
        """
        user = self.env.user
        company = self.env.company
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users can place calls."))
        if not company._voiceml_twilio_ready():
            return False
        number = number.strip() if isinstance(number, str) else ""
        destination = number and self._phone_format(number=number)
        if not destination or not E164.match(destination):
            raise UserError(self.env._("%s is not a valid phone number.", number))
        caller_ids = self.env["voiceml.caller.id"].sudo()
        caller_id = user.sudo().voiceml_caller_id_id
        if not _validated_in(caller_id, company):
            # the preference is the user's own to write, so it is not trusted
            caller_id = caller_ids.search(
                [("company_id", "=", company.id), ("is_default", "=", True)], limit=1
            )
        if not _validated_in(caller_id, company):
            raise UserError(
                self.env._(
                    "Sync a number, choose a caller ID and use an https base URL first."
                )
            )
        record = self._voiceml_browser_origin(destination, lead_id, user)
        ticket = (
            self.env["voiceml.twilio.call"]
            .sudo()
            ._issue(company, user, destination, caller_id, record)
        )
        return {"ticket": ticket, "to": destination}


class VoiceMLTwilioCall(models.Model):
    """A dial ticket until the provider reports the leg it dials."""

    _name = "voiceml.twilio.call"
    _description = "Twilio Browser Call"
    _order = "id desc"

    ticket = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    destination = fields.Char(required=True)
    caller_id = fields.Char("Caller ID", required=True)
    record_model_id = fields.Many2one("ir.model", "Record Type", ondelete="cascade")
    record_res_id = fields.Integer("Record ID")
    # the browser leg, once the ticket has been used
    parent_sid = fields.Char("Browser Leg", readonly=True)
    # the leg to the destination, once the provider has named it
    call_sid = fields.Char("Dialed Leg", readonly=True)
    done = fields.Boolean("Finished", readonly=True)

    _ticket_uniq = models.Constraint("UNIQUE (ticket)", "A ticket is issued once.")
    _parent_uniq = models.Constraint(
        "UNIQUE (parent_sid)", "A browser leg dials one destination."
    )

    @api.model
    def _issue(self, company, user, destination, caller_id, record):
        # tickets that were never used, and rows of finished calls, go first
        self.search(
            [("create_date", "<", fields.Datetime.now() - TICKET_KEEP)]
        ).unlink()
        ticket = secrets.token_urlsafe(24)
        self.create(
            {
                "ticket": ticket,
                "company_id": company.id,
                "user_id": user.id,
                "destination": destination,
                "caller_id": caller_id.phone,
                "record_model_id": self.env["ir.model"]._get_id(record._name)
                if record
                else False,
                "record_res_id": record.id if record else 0,
            }
        )
        return ticket

    def _fresh(self):
        """A ticket lives just long enough for the browser to dial."""
        self.ensure_one()
        return self.create_date >= fields.Datetime.now() - TICKET_TTL

    @api.model
    def _for_ticket(self, company, ticket):
        if not TICKET.fullmatch(ticket):
            return self.browse()
        return self.search(
            [("ticket", "=", ticket), ("company_id", "=", company.id)], limit=1
        )

    @api.model
    def _for_leg(self, company, parent):
        """The ticket whose browser leg is ``parent``."""
        if not CALL_SID.fullmatch(parent):
            return self.browse()
        return self.search(
            [("parent_sid", "=", parent), ("company_id", "=", company.id)], limit=1
        )

    def _log(self, env, sid, params):
        """The call log entry of the leg ``sid``, made the first time."""
        self.ensure_one()
        calls = env["voiceml.call"]
        call = calls.search([("sid", "=", sid)], limit=1)
        if call:
            return call
        values = {"parent_sid": self.parent_sid, "user_id": self.user_id.id}
        if self.record_model_id:
            values.update(
                record_model_id=self.record_model_id.id,
                record_res_id=self.record_res_id,
            )
        try:
            with env.cr.savepoint():
                return calls._voiceml_log(
                    self.company_id,
                    sid,
                    "outbound",
                    params.get("From"),
                    params.get("To"),
                    **values,
                )
        except UniqueViolation:  # two events named the leg at once
            return calls.search([("sid", "=", sid)], limit=1)
