"""The account's SIP configuration."""

from urllib.parse import urlsplit

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .res_company import HOSTNAME

METHODS = [("POST", "POST"), ("GET", "GET")]
RECORDING_MODES = [
    ("do-not-record", "Off"),
    ("record-from-ringing", "From the First Ring"),
    ("record-from-answer", "From the Answer"),
    ("record-from-ringing-dual", "From the First Ring, Two Channels"),
    ("record-from-answer-dual", "From the Answer, Two Channels"),
]
URLS = ("voice_url", "voice_fallback_url", "status_callback_url")


def is_web_url(value):
    parts = urlsplit(value)
    return parts.scheme in ("http", "https") and bool(parts.hostname)


class VoiceMLSipDomain(models.Model):
    _name = "voiceml.sip.domain"
    _description = "VoiceML SIP Domain"
    _inherit = ["voiceml.sync.mixin"]
    _order = "domain_name"
    _rec_name = "domain_name"

    _voiceml_prefix = "SD"
    _voiceml_items = "domains"
    _voiceml_map = {
        "domain_name": "domain_name",
        "friendly_name": "friendly_name",
        "sip_registration": "sip_registration",
        "secure": "secure",
        "voice_url": "voice_url",
        "voice_method": "voice_method",
        "voice_fallback_url": "voice_fallback_url",
        "voice_fallback_method": "voice_fallback_method",
        "status_callback_url": "voice_status_callback_url",
        "status_callback_method": "voice_status_callback_method",
        "transfer_mode": "transfer_mode",
        "transfer_caller_id": "transfer_caller_id",
        "emergency_calling_enabled": "emergency_calling_enabled",
        "emergency_caller_sid": "emergency_caller_sid",
        "byoc_trunk_sid": "byoc_trunk_sid",
    }
    _voiceml_fixed = ("domain_name",)
    _voiceml_extras = ("recording_mode", "recording_trim")

    domain_name = fields.Char("Domain", required=True)
    friendly_name = fields.Char("Description")
    sip_registration = fields.Boolean(
        "Devices Register",
        help="Phones and softphones may sign in to this domain. Which ones is "
        "decided by the credential lists mapped for registration.",
    )
    secure = fields.Boolean("Require Encryption", help="Accept TLS and SRTP only.")
    voice_url = fields.Char(
        "Voice URL", help="Answers a call into the domain with TwiML."
    )
    voice_method = fields.Selection(METHODS, default="POST")
    voice_fallback_url = fields.Char(
        "Fallback URL", help="Asked instead when the Voice URL fails."
    )
    voice_fallback_method = fields.Selection(METHODS, "Fallback Method", default="POST")
    status_callback_url = fields.Char("Status URL")
    status_callback_method = fields.Selection(METHODS, "Status Method", default="POST")
    transfer_mode = fields.Selection(
        [
            ("enable-all", "To Any Number or Device"),
            ("sip-only", "To SIP Devices Only"),
            ("disable-all", "Not Allowed"),
        ],
        "Transfers",
        default="enable-all",
        help="Whether the domain's devices may transfer a call.",
    )
    transfer_caller_id = fields.Selection(
        [
            ("from-transferee", "The Transferred Party"),
            ("from-transferor", "The Device That Transfers"),
        ],
        "Transfer Caller ID",
        default="from-transferee",
    )
    recording_mode = fields.Selection(
        RECORDING_MODES,
        "Record Device Calls",
        default="do-not-record",
        required=True,
        help="Whether the provider records the calls that the domain's devices "
        "place. Two channels keep the voices apart.",
    )
    recording_trim = fields.Selection(
        [("do-not-trim", "Keep"), ("trim-silence", "Cut")],
        "Silence at Start and End",
        default="do-not-trim",
        required=True,
    )
    emergency_calling_enabled = fields.Boolean("Emergency Calls")
    emergency_caller_sid = fields.Char(
        "Emergency Caller SID",
        help="The number (PN…) presented to the emergency services.",
    )
    byoc_trunk_sid = fields.Char("BYOC Trunk SID")
    has_device_settings = fields.Boolean(compute="_compute_has_device_settings")

    @api.depends("company_id")
    def _compute_has_device_settings(self):
        for domain in self:
            domain.has_device_settings = domain._voiceml_profile()["sip_devices"]

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.sip.domains

    def _voiceml_params(self, names, creating=False):
        if not self._voiceml_profile()["sip_devices"]:
            names = [name for name in names if not name.startswith("transfer_")]
        return super()._voiceml_params(names, creating)

    def _voiceml_read_extras(self, sdk, sid, links):
        if not self._voiceml_profile()["sip_devices"]:
            return {}
        recording = sdk.sip.domains.recording(sid).fetch()
        return {
            "recording_mode": self._voiceml_choice("recording_mode", recording.mode)
            or "do-not-record",
            "recording_trim": self._voiceml_choice("recording_trim", recording.trim)
            or "do-not-trim",
        }

    def _voiceml_send_extras(self, sdk, old):
        yield from super()._voiceml_send_extras(sdk, old)
        recording = {
            remote: self[name]
            for name, remote in (("recording_mode", "mode"), ("recording_trim", "trim"))
            if name in old and self[name] != old[name]
        }
        if recording and self._voiceml_profile()["sip_devices"]:
            sdk.sip.domains.recording(self.sid).update(**recording)
            yield

    @api.constrains("domain_name", *URLS)
    def _check_domain(self):
        if self._voiceml_silent():
            return  # what the provider has is shown as it is
        for domain in self:
            if not HOSTNAME.match(domain.domain_name):
                raise ValidationError(
                    self.env._(
                        "A domain is a host name in small letters, such as %s.",
                        "example.vml.voice.tel",
                    )
                )
            for name in URLS:
                if domain[name] and not is_web_url(domain[name]):
                    raise ValidationError(
                        self.env._("%s is not an http or https URL.", domain[name])
                    )
