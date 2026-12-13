import base64
import hashlib
import hmac
import json
import re
import secrets
import time

from odoo import api, fields, models
from odoo.exceptions import ValidationError

TOKEN_TTL = 300


def _encoded(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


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
        db_uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid")
        namespace = hashlib.sha256(db_uuid.encode()).hexdigest()[:16]
        identity = f"odoo_{namespace}_{company.id}_{user.id}"
        return {"provider": "twilio", "token": company._twilio_phone_token(identity)}
