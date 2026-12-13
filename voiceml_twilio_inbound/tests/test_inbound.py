import base64
import json
from unittest.mock import patch
from xml.etree import ElementTree as ET

from odoo.tests import new_test_user, tagged

from odoo.addons.voiceml_connector.tests.common import BASE_URL, VoiceMLHttpCase, sid
from odoo.addons.voiceml_connector.tests.test_js import hoot_id

LINE = "+16313530000"
PHONE = "+18029886911"


@tagged("post_install", "-at_install")
class TestInbound(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(
            {
                "voiceml_provider": "twilio",
                "voiceml_twilio_phone_enabled": True,
                "voiceml_twilio_signing_sid": sid("SK", 1),
                "voiceml_twilio_signing_secret": "test-secret",
                "voiceml_twilio_phone_app_sid": sid("AP", 1),
            }
        )
        cls.agent = new_test_user(
            cls.env,
            "incoming_agent",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_ring_browser=True,
            voiceml_phone=PHONE,
            voiceml_screen=True,
        )
        cls.line = cls.env["voiceml.number"].create(
            {
                "phone": LINE,
                "sid": sid("PN", 65),
                "user_id": cls.agent.id,
                "record_calls": True,
            }
        )

    def inbound(self):
        result = self.post(
            "/voiceml/webhook/number",
            {
                "CallSid": sid("CA", 65),
                "From": "+12165285911",
                "To": LINE,
            },
        )
        self.assertEqual(result.status_code, 200)
        return ET.fromstring(result.content)

    def test_forward_and_screen(self):
        (dial,) = self.inbound()
        token = self.agent.with_user(self.agent).voiceml_twilio_registration()["token"]
        payload = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        self.assertEqual(dial.findtext("Client"), payload["grants"]["identity"])
        self.assertEqual(dial.findtext("Number"), PHONE)
        self.assertEqual(dial.get("record"), "record-from-answer")
        for leg in dial:
            self.assertEqual(
                leg.get("url"), f"{BASE_URL}/voiceml/webhook/screen/{self.agent.id}"
            )
        self.assertEqual(self.env["voiceml.call"].search_count([]), 1)

    def test_browser_only(self):
        self.agent.write({"voiceml_phone": False, "voiceml_screen": False})
        (dial,) = self.inbound()
        (client,) = dial
        self.assertEqual(client.tag, "Client")
        self.assertIsNone(client.get("url"))
        action = f"/voiceml/webhook/dial/{self.agent.id}"
        self.assertEqual(dial.get("action"), BASE_URL + action)
        missed = self.post(
            action, {"CallSid": sid("CA", 65), "DialCallStatus": "no-answer"}
        )
        self.assertIsNotNone(ET.fromstring(missed.content).find("Record"))
        with patch.object(type(self.line), "_voiceml_open", return_value=False):
            self.assertIsNone(self.inbound().find("Dial"))

    def test_phone_only(self):
        self.agent.voiceml_ring_browser = False
        self.assertEqual([leg.tag for leg in self.inbound()[0]], ["Number"])
        self.agent.voiceml_ring_browser = True
        self.company.voiceml_provider = "voiceml"
        self.assertEqual([leg.tag for leg in self.inbound()[0]], ["Number"])

    def test_opt_in_scoped_to_company_and_authorized_user(self):
        other = self.env["res.company"].create({"name": "Other company"})
        self.agent.company_ids += other
        self.assertFalse(self.agent.with_company(other).voiceml_ring_browser)
        self.agent.group_ids -= self.env.ref("voiceml_connector.group_voiceml_user")
        self.assertEqual([leg.tag for leg in self.inbound()[0]], ["Number"])

    def test_browser_controls(self):
        self.browser_js(
            "/web/tests?headless&loglevel=2&preset=desktop&timeout=15000"
            f"&id={hoot_id('@voiceml_twilio_inbound')}",
            "",
            "",
            login="admin",
            timeout=180,
            success_signal="[HOOT] Test suite succeeded",
            error_checker=lambda message: "[HOOT]" not in message,
        )
