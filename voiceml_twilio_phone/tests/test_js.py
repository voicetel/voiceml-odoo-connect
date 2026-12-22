import re
from pathlib import Path

from odoo.tests import HttpCase, tagged
from odoo.tools.misc import file_path

from odoo.addons.voiceml_connector.tests.test_js import hoot_id


@tagged("post_install", "-at_install")
class TestTwilioWebphone(HttpCase):
    def test_loader_version_matches_bundled_sdk(self):
        version = (
            Path(file_path("voiceml_twilio_phone/static/lib/twilio-voice/VERSION"))
            .read_text()
            .strip()
        )
        loader = Path(
            file_path("voiceml_twilio_phone/static/src/sdk.esm.js")
        ).read_text()
        found = re.search(r'export const SDK_VERSION = "([^"]+)"', loader)
        self.assertEqual(found and found[1], version)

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
