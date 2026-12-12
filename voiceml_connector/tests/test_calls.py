from xml.etree import ElementTree as ET

import httpx

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .common import VoiceMLCase, json_response, sid

DESTINATION = "+16313530000"
DESTINATION_FORMATTED = "+1 631-353-0000"


@tagged("post_install", "-at_install")
class TestCalls(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            "vml_caller",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
        )
        cls.env["voiceml.number"].create({"phone": "+15005550006", "sid": sid("PN", 1)})
        cls.caller_id = cls.env["voiceml.caller.id"].create(
            {"phone": "+15005550007", "kind": "did"}
        )
        cls.caller_id.write({"state": "validated", "is_default": True})
        cls.partner = cls.env["res.partner"].create(
            {"name": "Dest", "phone": DESTINATION}
        )
        cls.Call = cls.env["voiceml.call"]

    def _click(self, screen=True):
        self.user.voiceml_screen = screen
        created = []

        def handler(request):
            created.append(dict(httpx.QueryParams(request.content.decode())))
            return json_response({"sid": sid("CA", 9), "status": "queued"})

        with self.mock_api(handler):
            result = self.Call.with_user(self.user).action_click_to_call(
                DESTINATION_FORMATTED
            )
        return result, created[0]

    def test_click_to_call_screened(self):
        result, form = self._click()
        self.assertEqual((form["To"], form["From"]), ("+15005550200", "+15005550006"))
        self.assertEqual(
            form["StatusCallback"],
            "https://odoo.example.com/voiceml/webhook/call-status",
        )
        gather, _hangup = ET.fromstring(form["Twiml"])
        self.assertEqual(
            gather.get("action"),
            f"https://odoo.example.com/voiceml/webhook/screen/{self.user.id}",
        )
        call = self.Call.search([("sid", "=", sid("CA", 9))])
        self.assertEqual(
            (call.direction, call.to_number, call.from_number),
            ("outbound", DESTINATION, "+15005550007"),
        )
        self.assertEqual((call.partner_id, call.user_id), (self.partner, self.user))
        self.assertEqual(result["tag"], "display_notification")

    def test_click_to_call_direct(self):
        _result, form = self._click(screen=False)
        (dial,) = ET.fromstring(form["Twiml"])
        self.assertEqual(
            (dial.get("callerId"), dial[0].text), ("+15005550007", DESTINATION)
        )

    def test_click_to_call_refusals(self):
        for number in ("abc", "", False):
            with self.assertRaisesRegex(UserError, "valid phone"):
                self.Call.with_user(self.user).action_click_to_call(number)
        outsider = new_test_user(self.env, "vml_outsider", groups="base.group_user")
        outsider.sudo().voiceml_phone = "+15005550201"
        with self.assertRaises(AccessError):
            self.Call.with_user(outsider).action_click_to_call(DESTINATION)
        self.user.voiceml_phone = False
        with self.assertRaisesRegex(UserError, "your VoiceML phone"):
            self.Call.with_user(self.user).action_click_to_call(DESTINATION)

    def _call(self, n, **values):
        return self.Call.create(
            {
                "sid": sid("CA", n),
                "company_id": self.company.id,
                "direction": "inbound",
                **values,
            }
        )

    def test_fetch_audio(self):
        small, big, gone = (
            self._call(1, voicemail_sid=sid("RE", 1)),
            self._call(2, recording_sid=sid("RE", 2)),
            self._call(3, recording_sid=sid("RE", 3)),
        )

        def handler(request):
            if sid("RE", 3) in request.url.path:
                return json_response({"message": "gone"}, 410)
            content = b"x" * (10 if sid("RE", 1) in request.url.path else 100)
            return httpx.Response(
                200, content=content, headers={"content-type": "audio/wav"}
            )

        self.env["ir.config_parameter"].sudo().set_param(
            "voiceml_connector.max_recording_bytes", 50
        )
        with (
            self.mock_api(handler),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING"),
        ):
            self.Call._cron_fetch_audio()
        self.assertEqual(small.voicemail_id.raw, b"x" * 10)
        self.assertEqual(small.voicemail_id.res_id, small.id)
        self.assertTrue(big.audio_skipped and not big.recording_id)
        self.assertTrue(gone.audio_skipped)
        self.assertEqual(
            gone.action_listen()["url"], f"/voiceml/audio/{gone.id}/recording"
        )
        with self.mock_api(handler) as requests:
            self.Call._cron_fetch_audio()
        self.assertFalse(requests, "done and skipped calls are not fetched again")

    def test_fetch_audio_retries_and_survives(self):
        flaky = self._call(4, recording_sid=sid("RE", 4))

        def down(request):
            return json_response({"message": "try later"}, 503)

        for attempt in range(1, 6):
            with self.mock_api(down), self.assertLogs(level="WARNING"):
                self.Call._cron_fetch_audio()
            self.assertEqual(
                (flaky.audio_tries, flaky.audio_skipped), (attempt, attempt == 5)
            )
        # a company without credentials is logged and does not stop the run
        self._call(5, recording_sid=sid("RE", 5))
        self.company.voiceml_api_key = False
        with self.assertLogs("odoo.addons.voiceml_connector", "WARNING") as logs:
            self.Call._cron_fetch_audio()
            self.company.voiceml_fetch_prices = True
            self._call(6, status="completed", date_end=fields.Datetime.now())
            self.Call._cron_fetch_prices()
        self.assertEqual(len(logs.output), 2)

    def test_fetch_prices(self):
        now = fields.Datetime.now()
        priced, pending, old = (
            self._call(1, status="completed", date_end=now),
            self._call(2, status="completed", date_end=now),
            self._call(
                3, status="completed", date_end=fields.Datetime.subtract(now, days=8)
            ),
        )
        self._call(4, status="busy", date_end=now)
        prices = {
            sid("CA", 1): {
                "status": "completed",
                "price": "-0.0130",
                "price_unit": "USD",
            },
            sid("CA", 2): {"status": "completed", "price": None},
        }

        def handler(request):
            return json_response(
                prices[request.url.path.split("/")[-1].removesuffix(".json")]
            )

        with self.mock_api(handler) as requests:
            self.Call._cron_fetch_prices()
        self.assertEqual(len(requests), 0, "fetch-prices is off")
        self.company.voiceml_fetch_prices = True
        with self.mock_api(handler) as requests:
            self.Call._cron_fetch_prices()
        self.assertEqual(len(requests), 2)
        self.assertEqual(
            (priced.price, priced.price_unit, priced.price_done), (0.013, "USD", True)
        )
        self.assertFalse(pending.price_done or old.price_done)
        # a failing call is retried later and never stops the others
        failing, purged, fine = (
            self._call(5, status="completed", date_end=now),
            self._call(6, status="completed", date_end=now),
            self._call(7, status="completed", date_end=now),
        )
        prices[sid("CA", 7)] = prices[sid("CA", 1)]

        def flaky(request):
            if sid("CA", 5) in request.url.path:
                return json_response({"message": "busy"}, 503)
            if sid("CA", 6) in request.url.path:
                return json_response({"message": "no such call"}, 404)
            return handler(request)

        with self.mock_api(flaky):
            self.Call._cron_fetch_prices()
        self.assertEqual(
            (failing.price_done, purged.price_done, fine.price),
            (False, True, 0.013),
        )

    def test_visibility(self):
        other = new_test_user(
            self.env,
            "vml_peer",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        mine, theirs = (
            self._call(1, user_id=self.user.id),
            self._call(2, user_id=other.id),
        )
        self.assertEqual(self.Call.with_user(self.user).search([]), mine)
        handed = self._call(3, handoff_target_id=self.user.id)
        self.assertEqual(
            self.Call.with_user(self.user).search([]),
            mine | handed,
            "a call an agent transferred to the user is theirs to see",
        )
        theirs |= handed
        admin = new_test_user(
            self.env,
            "vml_boss",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        self.assertEqual(self.Call.with_user(admin).search([]), mine | theirs)

    def test_query_counts(self):
        """What each hot call-log operation costs in SQL, from a cold cache."""
        number = "+15005550100"
        fresh = sid("CA", 31)

        def logged():
            return self.Call._voiceml_log(
                self.company, fresh, "inbound", number, "+15005550006"
            )

        self.env.flush_all()
        self.env.invalidate_all()
        with self.assertQueryCount(4, admin=True):
            call = logged()
        self.env.invalidate_all()
        with self.assertQueryCount(1, admin=True):
            logged()  # a repeated SID is one lookup
        for status, count in (("in-progress", 2), ("ringing", 2), ("completed", 5)):
            self.env.invalidate_all()
            with self.assertQueryCount(count, admin=True):
                call._voiceml_status({"CallStatus": status, "CallDuration": "5"})
