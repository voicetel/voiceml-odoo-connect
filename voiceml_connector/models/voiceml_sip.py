"""The account's SIP configuration."""

from contextlib import suppress
from urllib.parse import urlsplit

import voiceml

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .res_company import HOSTNAME

METHODS = [("POST", "POST"), ("GET", "GET")]
RECORDING_MODES = [
    ("do-not-record", "Off"),
    ("record-from-ringing", "From the First Ring"),
    ("record-from-answer", "From the Answer"),
    ("record-from-ringing-dual", "From the First Ring, Two Channels"),
    ("record-from-answer-dual", "From the Answer, Two Channels"),
]
# which lists a domain accepts. A mapping has the SID of the list it maps:
# {field: ((the SDK's resource, the member of its pages), ...), the argument)}
# Calls are admitted by two sets of mappings, which both providers keep apart:
# the domain's own and its Auth/Calls ones. Odoo shows their union, makes new
# ones in the first and takes a list away from both.
MAPPINGS = {
    "call_credential_list_ids": (
        (
            (
                lambda sdk, sid: sdk.sip.domains.credential_list_mappings(sid),
                "credential_list_mappings",
            ),
            (
                lambda sdk, sid: sdk.sip.domains.auth.calls.credential_list_mappings(
                    sid
                ),
                "contents",
            ),
        ),
        "credential_list_sid",
    ),
    "call_ip_list_ids": (
        (
            (
                lambda sdk, sid: sdk.sip.domains.ip_access_control_list_mappings(sid),
                "ip_access_control_list_mappings",
            ),
            (
                lambda sdk, sid: (
                    sdk.sip.domains.auth.calls.ip_access_control_list_mappings(sid)
                ),
                "contents",
            ),
        ),
        "ip_access_control_list_sid",
    ),
    "register_credential_list_ids": (
        (
            (
                lambda sdk, sid: (
                    sdk.sip.domains.auth.registrations.credential_list_mappings(sid)
                ),
                "contents",
            ),
        ),
        "credential_list_sid",
    ),
}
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
    _voiceml_extras = ("recording_mode", "recording_trim", *MAPPINGS)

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
    call_credential_list_ids = fields.Many2many(
        "voiceml.sip.credential.list",
        "voiceml_sip_domain_call_credential_list_rel",
        "domain_id",
        "credential_list_id",
        "Credential Lists for Calls",
        check_company=True,
        help="A call into the domain, and a call one of its devices places, is let "
        "in with a credential of these lists.",
    )
    call_ip_list_ids = fields.Many2many(
        "voiceml.sip.ip.list",
        "voiceml_sip_domain_call_ip_list_rel",
        "domain_id",
        "ip_list_id",
        "IP Access Lists for Calls",
        check_company=True,
        help="A call from an address of these lists is let in without a password.",
    )
    register_credential_list_ids = fields.Many2many(
        "voiceml.sip.credential.list",
        "voiceml_sip_domain_register_credential_list_rel",
        "domain_id",
        "credential_list_id",
        "Credential Lists for Registration",
        check_company=True,
        help="Devices sign in to the domain with a credential of these lists, and "
        "then calls can ring them.",
    )
    registration_state = fields.Selection(
        [
            ("no_list", "No list to register with"),
            ("off", "Registration is off"),
            ("no_calls", "Devices cannot call"),
        ],
        compute="_compute_registration_state",
        help="What keeps the domain's devices from registering or calling.",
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
    # the SID is what is synced: a trunk and a domain may point at each other,
    # and one of them has to be loaded first
    byoc_trunk_sid = fields.Char("BYOC Trunk SID")
    byoc_trunk_id = fields.Many2one(
        "voiceml.byoc.trunk",
        "BYOC Trunk",
        compute="_compute_byoc_trunk_id",
        inverse="_inverse_byoc_trunk_id",
        check_company=True,
        help="Calls into the domain are taken as calls of this trunk.",
    )
    source_mapping_ids = fields.One2many(
        "voiceml.sip.source.mapping", "domain_id", "Addresses Sent Here"
    )
    has_device_settings = fields.Boolean(compute="_compute_has_device_settings")

    @api.depends("company_id")
    def _compute_has_device_settings(self):
        for domain in self:
            domain.has_device_settings = domain._voiceml_profile()["sip_devices"]

    @api.depends("byoc_trunk_sid", "company_id")
    def _compute_byoc_trunk_id(self):
        for domain in self:
            domain.byoc_trunk_id = bool(domain.byoc_trunk_sid) and self.env[
                "voiceml.byoc.trunk"
            ].search(
                [
                    ("sid", "=", domain.byoc_trunk_sid),
                    ("company_id", "=", domain.company_id.id),
                ],
                limit=1,
            )

    def _inverse_byoc_trunk_id(self):
        for domain in self:
            domain.byoc_trunk_sid = domain.byoc_trunk_id.sid

    @api.depends(
        "sip_registration", "register_credential_list_ids", "call_credential_list_ids"
    )
    def _compute_registration_state(self):
        for domain in self:
            lists = domain.register_credential_list_ids
            state = False
            if domain.sip_registration and not lists:
                state = "no_list"
            elif lists and not domain.sip_registration:
                state = "off"
            elif lists - domain.call_credential_list_ids:
                state = "no_calls"
            domain.registration_state = state

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.sip.domains

    def action_push(self):
        """Route this domain's calls and status callbacks to this Odoo."""
        self.ensure_one()
        self.check_access("write")
        company = self.company_id
        voice_url = company._voiceml_signed_url("/voiceml/webhook/sip")
        status_url = company._voiceml_signed_url("/voiceml/webhook/call-status")
        if not (voice_url and status_url):
            raise UserError(
                self.env._("Odoo's base URL must use https for the voice provider.")
            )
        domain = self.with_context(voiceml_sync=True)
        domain.write(
            {
                "voice_url": voice_url,
                "voice_method": "POST",
                "status_callback_url": status_url,
                "status_callback_method": "POST",
            }
        )

        def job(sdk):
            domain._voiceml_update_remote(
                sdk,
                [
                    "voice_url",
                    "voice_method",
                    "status_callback_url",
                    "status_callback_method",
                ],
            )
            yield

        self._voiceml_push([(company, job)])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": self.env._("This domain now routes calls to Odoo."),
                "type": "info",
            },
        }

    @api.model
    def _voiceml_values(self, item, links):
        values = super()._voiceml_values(item, links)
        if not self._voiceml_profile()["sip_devices"]:
            values = {
                name: value
                for name, value in values.items()
                if not name.startswith("transfer_")
            }
        return values

    def _voiceml_params(self, names, creating=False):
        if not self._voiceml_profile()["sip_devices"]:
            names = [name for name in names if not name.startswith("transfer_")]
        return super()._voiceml_params(names, creating)

    def _voiceml_read_extras(self, sdk, sid, links):
        values = super()._voiceml_read_extras(sdk, sid, links)
        for name, (sources, _argument) in MAPPINGS.items():
            found = {}
            for resource, items in sources:
                for mapping in self._voiceml_pages(resource(sdk, sid), items):
                    if mapping.sid in links[name]:
                        found.setdefault(mapping.sid, links[name][mapping.sid])
            values[name] = list(found.values())
        if self._voiceml_profile()["sip_devices"]:
            recording = sdk.sip.domains.recording(sid).fetch()
            for name, value, fallback in (
                ("recording_mode", recording.mode, "do-not-record"),
                ("recording_trim", recording.trim, "do-not-trim"),
            ):
                values[name] = self._voiceml_choice(name, value) or fallback
        return values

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
        for name, (sources, argument) in MAPPINGS.items():
            if name not in old:
                continue
            resources = [resource(sdk, self.sid) for resource, _items in sources]
            # the new ones first: the domain is never left without any
            for item in self[name] - old[name]:
                resources[0].create(**{argument: item.sid})
                yield
            for item in old[name] - self[name]:
                # mapped in either set, or both: gone from each
                for mappings in resources:
                    with suppress(voiceml.NotFoundError, voiceml.GoneError):
                        mappings.delete(item.sid)
                yield

    @api.constrains("domain_name", *URLS)
    def _check_domain(self):
        if self._voiceml_silent():
            return  # what the provider has is shown as it is
        for domain in self:
            if not HOSTNAME.fullmatch(domain.domain_name):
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
