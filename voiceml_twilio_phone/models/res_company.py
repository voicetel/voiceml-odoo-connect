from odoo import api, models


class ResCompany(models.Model):
    _inherit = "res.company"

    @api.model
    def _voiceml_phone_sdks(self):
        return super()._voiceml_phone_sdks() | {"twilio"}
