from odoo import http

from odoo.addons.voiceml_connector.controllers.main import webhook
from odoo.addons.voiceml_connector.controllers.phone import VoiceMLPhone


class VoiceMLTwilioPhone(http.Controller):
    @webhook("/voiceml/webhook/twilio/app")
    def app(self, env, company, params):
        """The TwiML App's address before 19.0.2.0.0, until it is routed again."""
        return VoiceMLPhone._app(self, env, company, params)
