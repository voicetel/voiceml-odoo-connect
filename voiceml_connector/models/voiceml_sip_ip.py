"""The addresses that may call into a SIP domain without a password."""

import ipaddress

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class VoiceMLSipIpList(models.Model):
    _name = "voiceml.sip.ip.list"
    _description = "VoiceML SIP IP Access List"
    _inherit = ["voiceml.sync.mixin"]
    _order = "friendly_name, id"
    _rec_name = "friendly_name"

    _voiceml_prefix = "AL"
    _voiceml_items = "ip_access_control_lists"
    _voiceml_map = {"friendly_name": "friendly_name"}
    _voiceml_children = ("address_ids",)

    friendly_name = fields.Char("Name", required=True)
    address_ids = fields.One2many("voiceml.sip.ip.address", "ip_list_id", "Addresses")

    @api.model
    def _voiceml_resource(self, sdk, parent_sid):
        return sdk.sip.ip_access_control_lists


class VoiceMLSipIpAddress(models.Model):
    _name = "voiceml.sip.ip.address"
    _description = "VoiceML SIP IP Address"
    _inherit = ["voiceml.sync.mixin"]
    _order = "ip_address, id"
    _rec_name = "ip_address"

    _voiceml_prefix = "IP"
    _voiceml_items = "ip_addresses"
    _voiceml_map = {
        "friendly_name": "friendly_name",
        "ip_address": "ip_address",
        "cidr_prefix_length": "cidr_prefix_length",
    }
    _voiceml_parent = "ip_list_id"

    friendly_name = fields.Char("Description", required=True)
    ip_address = fields.Char("IP Address", required=True)
    cidr_prefix_length = fields.Integer(
        "Prefix Length",
        default=32,
        required=True,
        help="How many leading bits have to match: 32 is this one address, 24 its "
        "whole /24 network.",
    )
    ip_list_id = fields.Many2one(
        "voiceml.sip.ip.list", required=True, ondelete="cascade", index=True
    )

    @api.model
    def _voiceml_unnamed(self, item, values, name):
        # an address made at the provider without a description: the address
        if name == "friendly_name" and values.get("ip_address"):
            return values["ip_address"]
        return super()._voiceml_unnamed(item, values, name)

    company_id = fields.Many2one(
        related="ip_list_id.company_id",
        store=True,
        index=True,
        required=False,
        default=None,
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
        return sdk.sip.ip_access_control_lists.ip_addresses(parent_sid)
