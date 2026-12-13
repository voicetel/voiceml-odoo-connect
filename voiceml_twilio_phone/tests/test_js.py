from odoo.tests import HttpCase, tagged

from odoo.addons.voiceml_connector.tests.test_js import hoot_id


@tagged("post_install", "-at_install")
class TestTwilioWebphone(HttpCase):
    def test_twilio_webphone(self):
        self.browser_js(
            "/web/tests?headless&loglevel=2&preset=desktop&timeout=15000"
            f"&id={hoot_id('@voiceml_twilio_phone')}",
            "",
            "",
            login="admin",
            timeout=600,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=lambda message: "[HOOT]" not in message,
        )
