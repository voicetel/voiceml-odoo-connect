"""Trunking: which domain takes the calls of an address, and the account's own
carriers (bring your own carrier)."""

import ipaddress
import re

import voiceml

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .voiceml_sip import METHODS, is_web_url

SIP_URI = re.compile(r"sips?:[^\s@<>]+(@[^\s@<>]+)?", re.IGNORECASE)


class VoiceMLSipIpRecord(models.Model):
    _name = "voiceml.sip.ip.record"
    _description = "VoiceML SIP IP Record"
    _inherit = ["voiceml.sync.mixin"]
    _order = "ip_address, id"
    _rec_name = "ip_address"

    _voiceml_voice = True
    _voiceml_prefix = "IL"
    _voiceml_items = "ip_records"
    _voiceml_map = {
        "ip_address": "ip_address",
        "cidr_prefix_length": "cidr_prefix_length",
        "friendly_name": "friendly_name",
    }
    _voiceml_fixed = ("ip_address", "cidr_prefix_length")
    _voiceml_children = ("mapping_ids",)

    ip_address = fields.Char("IP Address", required=True)
    cidr_prefix_length = fields.Integer("Prefix Length", default=32, required=True)
    friendly_name = fields.Char("Description")
    mapping_ids = fields.One2many(
        "voiceml.sip.source.mapping", "ip_record_id", "Sent to Domain"
    )

    @api.constrains("ip_address", "cidr_prefix_length")
    def _check_address(self):
        if self._voiceml_silent():
            return
        for item in self:
            try:
                bits = ipaddress.ip_address(item.ip_address).max_prefixlen
            except ValueError as exc:
                raise ValidationError(
                    self.env._("%s is not an IP address.", item.ip_address)
                ) from exc
            # 0 would let every address in
            if not 1 <= item.cidr_prefix_length <= bits:
                raise ValidationError(
                    self.env._(
                        "The prefix length of %(address)s is 1 to %(bits)s.",
                        address=item.ip_address,
                        bits=bits,
                    )
                )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.voice_v1.ip_records

    def _voiceml_create_remote(self, sdk):
        try:
            return super()._voiceml_create_remote(sdk)
        except voiceml.PermissionDeniedError as exc:
            raise UserError(
                self.env._(
                    "The provider has not assigned %s to this account. Ask it to, "
                    "then load the SIP configuration.",
                    self.ip_address,
                )
            ) from exc


class VoiceMLSipSourceMapping(models.Model):
    _name = "voiceml.sip.source.mapping"
    _description = "VoiceML SIP Source IP Mapping"
    _inherit = ["voiceml.sync.mixin"]
    _order = "ip_record_id, id"
    _rec_name = "ip_record_id"

    _voiceml_voice = True
    _voiceml_prefix = "IB"
    _voiceml_items = "source_ip_mappings"
    _voiceml_map = {
        "ip_record_id": "ip_record_sid",
        "domain_id": "sip_domain_sid",
    }
    _voiceml_fixed = ("ip_record_id",)

    ip_record_id = fields.Many2one(
        "voiceml.sip.ip.record",
        "IP Record",
        required=True,
        ondelete="cascade",
        index=True,
    )
    domain_id = fields.Many2one(
        "voiceml.sip.domain",
        "SIP Domain",
        required=True,
        ondelete="cascade",
        index=True,
        check_company=True,
    )
    company_id = fields.Many2one(
        related="ip_record_id.company_id",
        store=True,
        index=True,
        required=False,
        default=None,
    )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.voice_v1.source_ip_mappings


class VoiceMLConnectionPolicy(models.Model):
    _name = "voiceml.connection.policy"
    _description = "VoiceML Connection Policy"
    _inherit = ["voiceml.sync.mixin"]
    _order = "friendly_name, id"
    _rec_name = "friendly_name"

    _voiceml_voice = True
    _voiceml_prefix = "NY"
    _voiceml_items = "connection_policies"
    _voiceml_map = {"friendly_name": "friendly_name"}
    _voiceml_children = ("target_ids",)

    friendly_name = fields.Char("Name")
    target_ids = fields.One2many(
        "voiceml.connection.policy.target", "policy_id", "Targets"
    )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.voice_v1.connection_policies


class VoiceMLConnectionPolicyTarget(models.Model):
    _name = "voiceml.connection.policy.target"
    _description = "VoiceML Connection Policy Target"
    _inherit = ["voiceml.sync.mixin"]
    _order = "priority, weight desc, id"
    _rec_name = "target"

    _voiceml_voice = True
    _voiceml_prefix = "NE"
    _voiceml_items = "targets"
    _voiceml_map = {
        "friendly_name": "friendly_name",
        "target": "target",
        "priority": "priority",
        "weight": "weight",
        "enabled": "enabled",
    }
    _voiceml_parent = "policy_id"

    policy_id = fields.Many2one(
        "voiceml.connection.policy", required=True, ondelete="cascade", index=True
    )
    friendly_name = fields.Char("Description")
    target = fields.Char("SIP Address", required=True)
    priority = fields.Integer(
        default=10, required=True, help="The lowest is tried first."
    )
    weight = fields.Integer(
        default=10,
        required=True,
        help="The share of calls among targets of one priority.",
    )
    enabled = fields.Boolean(default=True)
    company_id = fields.Many2one(
        related="policy_id.company_id",
        store=True,
        index=True,
        required=False,
        default=None,
    )

    @api.constrains("target", "priority", "weight")
    def _check_target(self):
        if self._voiceml_silent():
            return
        for item in self:
            if not SIP_URI.fullmatch(item.target):
                raise ValidationError(
                    self.env._(
                        "A target is a SIP address, such as sip:pbx.example.com."
                    )
                )
            if not (0 <= item.priority <= 65535 and 1 <= item.weight <= 65535):
                raise ValidationError(
                    self.env._("Priority is 0 to 65535, and weight 1 to 65535.")
                )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.voice_v1.connection_policies.targets(parent_sid)


class VoiceMLByocTrunk(models.Model):
    _name = "voiceml.byoc.trunk"
    _description = "VoiceML BYOC Trunk"
    _inherit = ["voiceml.sync.mixin"]
    _order = "friendly_name, id"
    _rec_name = "friendly_name"

    _voiceml_voice = True
    _voiceml_prefix = "BY"
    _voiceml_items = "byoc_trunks"
    _voiceml_map = {
        "friendly_name": "friendly_name",
        "voice_url": "voice_url",
        "voice_method": "voice_method",
        "voice_fallback_url": "voice_fallback_url",
        "voice_fallback_method": "voice_fallback_method",
        "status_callback_url": "status_callback_url",
        "status_callback_method": "status_callback_method",
        "cnam_lookup_enabled": "cnam_lookup_enabled",
        "policy_id": "connection_policy_sid",
        "from_domain_id": "from_domain_sid",
    }

    friendly_name = fields.Char("Name")
    voice_url = fields.Char(
        "Voice URL", help="Answers a call that arrives from the carrier with TwiML."
    )
    voice_method = fields.Selection(METHODS, default="POST")
    voice_fallback_url = fields.Char("Fallback URL")
    voice_fallback_method = fields.Selection(METHODS, "Fallback Method", default="POST")
    status_callback_url = fields.Char("Status URL")
    status_callback_method = fields.Selection(METHODS, "Status Method", default="POST")
    cnam_lookup_enabled = fields.Boolean(
        "Look Up Caller Names", help="The provider may charge for each call."
    )
    policy_id = fields.Many2one(
        "voiceml.connection.policy",
        "Connection Policy",
        check_company=True,
        ondelete="restrict",
        help="Where calls to the carrier are sent.",
    )
    from_domain_id = fields.Many2one(
        "voiceml.sip.domain",
        check_company=True,
        ondelete="restrict",
        help="The SIP domain that calls to the carrier come from.",
    )

    @api.constrains("voice_url", "voice_fallback_url", "status_callback_url")
    def _check_urls(self):
        if self._voiceml_silent():
            return
        for trunk in self:
            for name in ("voice_url", "voice_fallback_url", "status_callback_url"):
                if trunk[name] and not is_web_url(trunk[name]):
                    raise ValidationError(
                        self.env._("%s is not an http or https URL.", trunk[name])
                    )

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.voice_v1.byoc_trunks
