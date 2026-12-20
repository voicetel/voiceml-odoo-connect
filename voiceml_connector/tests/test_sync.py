from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common import FakeApi, VoiceMLCase, json_response, number_payload, sid


@tagged("post_install", "-at_install")
class TestSync(VoiceMLCase):
    def _sync(self, api):
        with self.mock_api(api) as requests:
            result = self.company.action_voiceml_sync()
        return result, requests

    def test_sync(self):
        app = self.env["voiceml.app"].create({"name": "Menu"})
        api = FakeApi(
            numbers=[
                number_payload(
                    1,
                    capabilities={"voice": True, "sms": True, "mms": False},
                ),
                number_payload(
                    2,
                    capabilities={"voice": True, "sms": True, "mms": True},
                ),
                number_payload(3),
                {"sid": "bad", "phone_number": "1"},
            ],
            caller_ids=[
                {"sid": sid("PN", 9), "phone_number": "+15005559999"},
                {"sid": "x", "phone_number": "bad"},
            ],
        )
        result, requests = self._sync(api)
        self.assertIn("3 numbers (3 new)", result["params"]["message"])
        numbers = self.env["voiceml.number"].search([])
        self.assertEqual(
            sorted(numbers.mapped("phone")),
            ["+15005550001", "+15005550002", "+15005550003"],
        )
        first = numbers.filtered(lambda number: number.sid == sid("PN", 1))
        second = numbers.filtered(lambda number: number.sid == sid("PN", 2))
        third = numbers.filtered(lambda number: number.sid == sid("PN", 3))
        self.assertTrue(first.voiceml_capabilities_synced)
        self.assertTrue(first.voiceml_sms_capable)
        self.assertFalse(first.voiceml_mms_capable)
        self.assertTrue(second.voiceml_mms_capable)
        self.assertFalse(third.voiceml_capabilities_synced)
        self.assertTrue(app.sid)
        caller_ids = self.env["voiceml.caller.id"].search([])
        self.assertEqual(len(caller_ids), 4)
        self.assertEqual(set(caller_ids.mapped("state")), {"validated"})
        self.assertEqual(
            caller_ids.filtered(lambda c: c.phone == "+15005559999").kind, "external"
        )
        self.assertFalse(api.updates, "sync never pushes number configuration back")
        self.assertEqual(
            {r.method for r in requests if "IncomingPhoneNumbers" in r.url.path},
            {"GET"},
        )

        # idempotent: a second run changes nothing
        write_dates = numbers.mapped("write_date") + caller_ids.mapped("write_date")
        result, _requests = self._sync(api)
        self.assertIn("(0 new)", result["params"]["message"])
        self.assertEqual(
            numbers.mapped("write_date") + caller_ids.mapped("write_date"), write_dates
        )

        # gone numbers are removed with a notice; ignored ones stay untouched
        ignored = numbers.filtered(lambda n: n.phone == "+15005550002")
        ignored.with_context(voiceml_sync=True).ignored = True
        api.numbers = [number_payload(1, "+15005550099")]
        result, _requests = self._sync(api)
        self.assertIn("+15005550003", result["params"]["message"])
        self.assertTrue(result["params"]["sticky"])
        self.assertTrue(ignored.exists())
        self.assertEqual(
            self.env["voiceml.number"].search([("sid", "=", sid("PN", 1))]).phone,
            "+15005550099",
        )
        self.assertFalse(
            self.env["voiceml.caller.id"].search([("phone", "=", "+15005550003")])
        )

    def test_balance(self):
        def handler(request):
            return json_response({"balance": "12.34", "currency": "USD"})

        with self.mock_api(handler):
            result = self.company.action_voiceml_balance()
        self.assertEqual(self.company.voiceml_balance, "12.34 USD")
        self.assertIn("12.34 USD", result["params"]["message"])
        settings = self.env["res.config.settings"].create({})
        with self.mock_api(handler):
            self.assertIn(
                "12.34", settings.action_voiceml_balance()["params"]["message"]
            )
        with self.mock_api(FakeApi()):
            self.assertIn(
                "0 numbers", settings.action_voiceml_sync()["params"]["message"]
            )

    def test_admin_only(self):
        user = new_test_user(
            self.env,
            "vml_u",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        for action in ("action_voiceml_sync", "action_voiceml_balance"):
            with self.assertRaises(AccessError):
                getattr(self.company.with_user(user), action)()
