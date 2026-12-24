from unittest.mock import patch
from xml.etree import ElementTree as ET

import httpx

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from ..models.voiceml_call import MAX_PRICE_TRIES, STALE_RECHECK
from ..models.voiceml_recording_analysis import MAX_AGE_DAYS, MAX_ATTEMPTS
from .common import VoiceMLCase, VoiceMLHttpCase, json_response, sid

ANALYSIS = "odoo.addons.voiceml_connector.models.voiceml_recording_analysis"
CALL = "odoo.addons.voiceml_connector.models.voiceml_call"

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

    def test_click_to_call_caller_id(self):
        """The user's own caller ID counts only when validated and of the company."""
        own = self.env["voiceml.caller.id"].create({"phone": "+15005550200"})
        # the user's choice is checked when saved; old data may still hold these
        self.env.cr.execute(
            "UPDATE res_users SET voiceml_caller_id_id = %s WHERE id = %s",
            (own.id, self.user.id),
        )
        self.env.invalidate_all()
        self.assertEqual(self._click()[0]["tag"], "display_notification")
        call = self.Call.search([("sid", "=", sid("CA", 9))])
        self.assertEqual(call.from_number, "+15005550007", "the validated default")
        call.unlink()
        own.state = "validated"
        self._click()
        call = self.Call.search([("sid", "=", sid("CA", 9))])
        self.assertEqual(call.from_number, "+15005550200")
        call.unlink()
        far = self.env["res.company"].create({"name": "Far"})
        self.env.cr.execute(  # the constraint would refuse this; old data may have it
            "UPDATE voiceml_caller_id SET company_id = %s WHERE id = %s",
            (far.id, own.id),
        )
        self.env.invalidate_all()
        self._click()
        call = self.Call.search([("sid", "=", sid("CA", 9))])
        self.assertEqual(call.from_number, "+15005550007", "not another company's")
        # a default that is no longer validated is not used either
        self.env.cr.execute(
            "UPDATE voiceml_caller_id SET state = 'failed' WHERE id = %s",
            (self.caller_id.id,),
        )
        self.env.invalidate_all()
        with (
            self.mock_api(lambda request: json_response({}, 500)) as requests,
            self.assertRaisesRegex(UserError, "choose a caller ID"),
        ):
            self.Call.with_user(self.user).action_click_to_call(DESTINATION)
        self.assertFalse(requests)

    def _target(self):
        number = self.env["voiceml.number"].search([("phone", "=", "+15005550006")])
        number.with_context(voiceml_sync=True).target_model_id = self.env[
            "ir.model"
        ]._get("res.partner")
        return number

    def test_create_record_outbound(self):
        """An outbound call's record is about the callee, not our caller ID."""
        self._target()
        call = self._call(
            1,
            direction="outbound",
            from_number="+15005550006",
            to_number="+15005550100",
            user_id=self.user.id,
        )
        admin = new_test_user(
            self.env,
            "vml_record_admin",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_admin",
        )
        action = call.with_user(admin).action_create_record()
        record = self.env["res.partner"].browse(action["res_id"])
        self.assertEqual(call.partner_id.phone, "+15005550100")
        self.assertEqual(
            (record.name, record.parent_id), ("Call to +15005550100", call.partner_id)
        )
        self.assertFalse(
            self.env["res.partner"].search([("phone", "=", "+15005550006")]),
            "the company's own line is nobody's contact",
        )
        # a linked call opens its record; it never makes a second or a blank one
        count = self.env["res.partner"].search_count([])
        again = call.with_user(admin).action_create_record()
        self.assertEqual(
            (again["res_model"], again["res_id"]), ("res.partner", record.id)
        )
        self.assertEqual(call._voiceml_link_record(self._target()), record)
        self.assertEqual(self.env["res.partner"].search_count([]), count)

    def test_create_record_needs_contact_rights(self):
        # a record the user may create, about a caller who is not a contact yet
        channel = self.env["ir.model"]._get("discuss.channel")
        self._target().with_context(voiceml_sync=True).target_model_id = channel
        call = self._call(1, from_number="+15005550100", to_number="+15005550006")
        reader = new_test_user(
            self.env,
            "vml_record_reader",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        self.assertFalse(self.env["res.partner"].with_user(reader).has_access("create"))
        self.assertTrue(
            self.env["discuss.channel"].with_user(reader).has_access("create")
        )
        with self.assertRaises(AccessError):
            call.with_user(reader).action_create_record()
        self.assertFalse(self.env["discuss.channel"].search([("name", "like", "Call")]))
        self.assertFalse(call.partner_id or call.record_res_id)
        self.assertFalse(
            self.env["res.partner"].search([("phone", "=", "+15005550100")])
        )

    def _call(self, n, **values):
        return self.Call.create(
            {
                "sid": sid("CA", n),
                "company_id": self.company.id,
                "direction": "inbound",
                **values,
            }
        )

    def test_audio_download_stops_at_limit_and_closes(self):
        from ..tools import audio as audio_tools
        from ..tools import client

        class Chunks(httpx.SyncByteStream):
            def __init__(self):
                self.read = []
                self.closed = False

            def __iter__(self):
                for chunk in (b"1234", b"5678", b"never"):
                    self.read.append(chunk)
                    yield chunk

            def close(self):
                self.closed = True

        chunks = Chunks()

        def handler(request):
            return httpx.Response(
                200, stream=chunks, headers={"Content-Type": "audio/wav"}
            )

        with self.mock_api(handler):
            with client.client(self.company) as sdk:
                content = audio_tools.fetch(sdk, sid("RE", 1), 5)
        self.assertIsNone(content)
        self.assertEqual(chunks.read, [b"1234", b"5678"])
        self.assertTrue(chunks.closed)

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

        self.env["ir.config_parameter"].sudo().set_str(
            "voiceml_connector.max_recording_bytes", 50
        )
        with (
            self.mock_api(handler),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING"),
        ):
            self.Call._cron_fetch_audio()
        self.assertEqual(small.voicemail_id.raw.content, b"x" * 10)
        self.assertEqual(small.voicemail_id.res_id, small.id)
        self.assertTrue(big.audio_skipped and not big.recording_id)
        self.assertTrue(gone.audio_skipped)
        self.assertEqual(
            gone.action_listen()["url"], f"/voiceml/audio/{gone.id}/recording"
        )
        with self.mock_api(handler) as requests:
            self.Call._cron_fetch_audio()
        self.assertFalse(requests, "done and skipped calls are not fetched again")

    def test_fetch_audio_per_kind(self):
        """A recording that is given up on does not take the voicemail with it."""
        both = self._call(1, recording_sid=sid("RE", 1), voicemail_sid=sid("RE", 2))

        def handler(request):
            if sid("RE", 1) in request.url.path:
                return json_response({"message": "gone"}, 410)
            return httpx.Response(200, content=b"voicemail")

        with self.mock_api(handler), self.assertLogs(level="WARNING"):
            self.Call._cron_fetch_audio()
        self.assertEqual(
            (both.audio_skipped, both.voicemail_skipped, both.voicemail_id.raw.content),
            (True, False, b"voicemail"),
        )
        self.assertEqual(
            both.action_listen()["url"], f"/voiceml/audio/{both.id}/recording"
        )
        # and the other way round: Listen offers the voicemail that is missing
        late = self._call(2, recording_sid=sid("RE", 3), voicemail_sid=sid("RE", 1))
        with self.mock_api(handler), self.assertLogs(level="WARNING"):
            self.Call._cron_fetch_audio()
        self.assertEqual(
            (late.audio_skipped, late.voicemail_skipped, late.recording_id.raw.content),
            (False, True, b"voicemail"),
        )
        self.assertEqual(
            late.action_listen()["url"], f"/voiceml/audio/{late.id}/voicemail"
        )
        with self.assertRaisesRegex(UserError, "no audio"):
            self._call(3).action_listen()

    def test_fetch_conference_recording(self):
        call = self._call(1, conference_recording_sid=sid("RE", 4))
        self.assertEqual(
            call.action_listen()["url"],
            f"/voiceml/audio/{call.id}/conference_recording",
        )
        with self.mock_api(lambda request: httpx.Response(200, content=b"conference")):
            self.Call._cron_fetch_audio()
        self.assertEqual(call.conference_recording_id.raw.content, b"conference")

    def test_fetch_audio_survives_a_bad_limit(self):
        call = self._call(1, recording_sid=sid("RE", 1))
        params = self.env["ir.config_parameter"].sudo()
        for bad in ("fifty", "-1", "0"):
            params.set_str("voiceml_connector.max_recording_bytes", bad)
            with self.assertLogs("odoo.addons.voiceml_connector", "WARNING") as logs:
                self.assertEqual(
                    self.Call._voiceml_max_recording_bytes(), 50 * 1024 * 1024
                )
            self.assertIn("max_recording_bytes", logs.output[0])
        with (
            self.mock_api(lambda request: httpx.Response(200, content=b"x" * 100)),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING"),
        ):
            self.Call._cron_fetch_audio()
        self.assertEqual(call.recording_id.raw.content, b"x" * 100)

    def test_fetch_audio_keeps_going(self):
        """A full batch asks for the next run; a broken call costs only itself."""
        first, second = (
            self._call(1, recording_sid=sid("RE", 1)),
            self._call(2, recording_sid=sid("RE", 2)),
        )
        cron = self.env.ref("voiceml_connector.cron_fetch_audio")
        triggers = self.env["ir.cron.trigger"]
        fetch = type(self.Call)._voiceml_fetch

        def broken(call, sdk, maximum):
            stored = fetch(call, sdk, maximum)
            if call == second:
                raise RuntimeError("disk full")
            return stored

        with (
            self.mock_api(lambda request: httpx.Response(200, content=b"x")),
            patch.object(type(self.Call), "_voiceml_fetch", broken),
            self.assertLogs("odoo.addons.voiceml_connector", "ERROR"),
        ):
            self.Call._cron_fetch_audio(limit=2)
        self.assertEqual(first.recording_id.raw.content, b"x")
        self.assertEqual(
            (second.recording_id, second.audio_tries),
            (self.env["ir.attachment"], 1),
            "rolled back alone, and counted",
        )
        self.assertEqual(triggers.search_count([("cron_id", "=", cron.id)]), 1)
        with self.mock_api(lambda request: httpx.Response(200, content=b"x")):
            self.Call._cron_fetch_audio(limit=2)
        self.assertEqual(
            triggers.search_count([("cron_id", "=", cron.id)]),
            1,
            "a batch that was not full ends the run",
        )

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

    def test_a_broken_recording_redirect_is_retried_not_skipped(self):
        call = self._call(7, recording_sid=sid("RE", 7))

        def nowhere(request):
            return httpx.Response(302)  # no Location

        with self.mock_api(nowhere), self.assertLogs(level="WARNING") as logs:
            self.Call._cron_fetch_audio()
        self.assertEqual((call.audio_tries, call.audio_skipped), (1, False))
        self.assertNotIn("exceeds", "\n".join(logs.output))

    def test_reconcile_unfinished_statuses(self):
        """A final status that never landed is read from the provider."""
        from datetime import datetime, timedelta

        missed = self._call(1, status="ringing")  # its "completed" was dropped
        talking = self._call(2, status="in-progress")
        gone = self._call(3, status="queued")
        done = self._call(4, status="completed")
        remote = {
            sid("CA", 1): (
                200,
                {
                    "status": "completed",
                    "duration": "42",
                    "end_time": "Thu, 24 Dec 2026 10:00:00 +0000",
                },
            ),
            sid("CA", 2): (200, {"status": "in-progress", "duration": None}),
            sid("CA", 3): (404, {"code": 20404, "message": "not found"}),
        }

        def handler(request):
            code, payload = remote[
                request.url.path.split("/")[-1].removesuffix(".json")
            ]
            return json_response(payload, code)

        with self.mock_api(handler) as requests:
            self.Call._cron_reconcile_status()
        self.assertFalse(requests, "a call logged a moment ago is not read yet")
        with patch(f"{CALL}.STALE_CALL", timedelta(minutes=-1)):
            with self.mock_api(handler) as requests:
                self.Call._cron_reconcile_status()
            self.assertEqual(len(requests), 3, "every unfinished call, once")
            self.assertEqual(
                (missed.status, missed.duration, missed.date_end),
                ("completed", 42, datetime(2026, 12, 24, 10, 0)),
                "the provider's end time, not the job's",
            )
            self.assertEqual((talking.status, gone.status), ("in-progress", "queued"))
            self.assertTrue(gone.status_checked_at)
            self.assertFalse(done.status_checked_at)
            # read again only after STALE_RECHECK
            with self.mock_api(handler) as requests:
                self.Call._cron_reconcile_status()
            self.assertFalse(requests)
            later = fields.Datetime.now() + STALE_RECHECK + timedelta(minutes=1)
            with patch(f"{CALL}.fields.Datetime.now", return_value=later):
                with self.mock_api(handler) as requests:
                    self.Call._cron_reconcile_status()
            self.assertEqual(len(requests), 2, "the two still unfinished")

    def test_reconcile_stops_at_an_unreachable_provider(self):
        """One call asked, not every one waiting out its timeout."""
        from datetime import timedelta

        self._call(11, status="ringing")
        self._call(12, status="ringing")
        asked = []

        def unreachable(request):
            asked.append(request.url.path.rsplit("/", 1)[-1])
            raise httpx.ConnectError("unreachable", request=request)

        with (
            patch(f"{CALL}.STALE_CALL", timedelta(minutes=-1)),
            self.mock_api(unreachable),
            self.assertLogs(CALL, "WARNING"),
        ):
            self.Call._cron_reconcile_status()
        self.assertEqual(set(asked), {f"{sid('CA', 11)}.json"})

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
        self.assertEqual(
            (pending.price_done, pending.price_tries, old.price_done),
            (False, 1, True),
            "an unpriced call is asked for again; a week-old one is given up on",
        )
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

    def test_fetch_prices_is_fair_and_bounded(self):
        """Hopeless calls neither starve the others nor are polled for a week."""
        now = fields.Datetime.now()
        self.company.voiceml_fetch_prices = True
        hopeless = self._call(1, status="completed", date_end=now) | self._call(
            2, status="completed", date_end=now
        )
        asked = []

        def handler(request):
            asked.append(request.url.path.split("/")[-1].removesuffix(".json"))
            return json_response({"status": "completed", "price": None})

        with self.mock_api(handler):
            self.Call._cron_fetch_prices(batch=2)
            waiting = self._call(3, status="completed", date_end=now)
            self.Call._cron_fetch_prices(batch=2)
            self.assertEqual(
                asked[2:], [sid("CA", 3), sid("CA", 1)], "fewest polls, then oldest"
            )
            (hopeless | waiting).price_tries = MAX_PRICE_TRIES - 1
            self.Call._cron_fetch_prices(batch=3)
            del asked[:]
            self.Call._cron_fetch_prices(batch=3)
        self.assertEqual((hopeless | waiting).mapped("price_done"), [True] * 3)
        self.assertFalse(asked, "given up on after a bounded number of polls")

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
        rung = self._call(8, ring_user_ids=[Command.set(self.user.ids)])
        theirs |= self._call(9, ring_user_ids=[Command.set(other.ids)])
        self.assertEqual(
            self.Call.with_user(self.user).search([]),
            mine | rung,
            "a ring group's call is every member's to see",
        )
        mine |= rung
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

    def _recorded(self, n, audio=b"audio", **values):
        call = self._call(n, status="completed", **values)
        call.recording_id = self.env["ir.attachment"].create(
            {
                "name": "recording.wav",
                "raw": audio,
                "res_model": "voiceml.call",
                "res_id": call.id,
                "mimetype": "audio/wav",
            }
        )
        return call

    def _analyze(self, handler, **kwargs):
        """Run the analysis job with the model API answered by ``handler``."""
        requests = []

        def record(request):
            requests.append(request)
            return handler(request)

        real = httpx.Client
        with patch(
            f"{ANALYSIS}.httpx.Client",
            side_effect=lambda **options: real(
                transport=httpx.MockTransport(record), **options
            ),
        ):
            self.Call._cron_analyze_recordings(**kwargs)
        return [request.url.path for request in requests]

    def _analysis_on(self):
        self.company.write(
            {
                "voiceml_analyze_calls": True,
                "voiceml_llm_url": "https://models.example.com/v1",
                "voiceml_llm_model": "chat-test",
                "voiceml_speech_model": "speech-test",
                "voiceml_llm_key": "llm-secret",
            }
        )

    def _model_api(self, request):
        self.assertEqual(request.url.scheme, "https")
        self.assertEqual(request.headers["authorization"], "Bearer llm-secret")
        if request.url.path.endswith("/audio/transcriptions"):
            return json_response({"text": "Please call me tomorrow."})
        return json_response(
            {"choices": [{"message": {"content": "Follow up tomorrow."}}]}
        )

    def test_analysis_completes_and_skips(self):
        self._analysis_on()
        good, empty, big, agent_call = (
            self._recorded(1),
            self._recorded(2, audio=b""),
            self._recorded(3, audio=b"too large"),
            self._recorded(
                4, agent_id=self.env["voiceml.agent"].create({"name": "Support"}).id
            ),
        )
        with patch(f"{ANALYSIS}.MAX_AUDIO_BYTES", 5):
            paths = self._analyze(self._model_api, limit=5)
        self.assertEqual(paths, ["/v1/audio/transcriptions", "/v1/chat/completions"])
        self.assertEqual(
            (good.analysis_state, good.transcript, good.summary),
            ("completed", "Please call me tomorrow.", "Follow up tomorrow."),
        )
        self.assertEqual(
            (empty.analysis_state, big.analysis_state, agent_call.analysis_state),
            ("skipped", "skipped", False),
        )
        self.assertFalse(self._analyze(self._model_api), "nothing is done twice")

    def test_analysis_fails_after_bounded_attempts(self):
        self._analysis_on()
        call = self._recorded(1)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            call.analysis_retry_at = False
            with self.assertLogs(ANALYSIS, "WARNING"):
                paths = self._analyze(
                    lambda request: json_response({"error": "try later"}, 503)
                )
            self.assertEqual(paths, ["/v1/audio/transcriptions"])
            self.assertEqual(
                (call.analysis_attempts, call.analysis_state),
                (attempt, "failed" if attempt == MAX_ATTEMPTS else "pending"),
            )
            self.assertTrue(call.analysis_retry_at, "the next try waits")
        call.analysis_retry_at = False
        self.assertFalse(self._analyze(self._model_api), "a failed call is left alone")

    def test_analysis_malformed_answers(self):
        self._analysis_on()
        call = self._recorded(1)
        answers = [
            {"text": "   "},
            {"words": []},
            ["text"],
        ]
        for attempt, answer in enumerate(answers, start=1):
            call.analysis_retry_at = False
            with self.assertLogs(ANALYSIS, "WARNING"):
                self._analyze(lambda request, answer=answer: json_response(answer))
            self.assertEqual(
                (call.analysis_attempts, call.analysis_state, call.transcript),
                (attempt, "pending", False),
            )
        # the transcript is kept when only the summary is unusable
        call.analysis_retry_at = False

        def no_summary(request):
            if request.url.path.endswith("/audio/transcriptions"):
                return json_response({"text": "Please call me tomorrow."})
            return json_response({"choices": []})

        with self.assertLogs(ANALYSIS, "WARNING"):
            self._analyze(no_summary)
        self.assertEqual(
            (call.analysis_state, call.transcript, call.summary),
            ("failed", "Please call me tomorrow.", False),
        )

    def test_analysis_only_recent_calls(self):
        """Switching analysis on never sends the call history to the model API."""
        self._analysis_on()
        old, recent = self._recorded(1), self._recorded(2)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE voiceml_call SET create_date = %s WHERE id = %s",
            (
                fields.Datetime.subtract(fields.Datetime.now(), days=MAX_AGE_DAYS + 1),
                old.id,
            ),
        )
        self.env.invalidate_all()
        self.assertEqual(len(self._analyze(self._model_api)), 2)
        self.assertEqual(
            (old.analysis_state, recent.analysis_state), (False, "completed")
        )

    def test_analysis_counts_the_attempt_before_paying(self):
        """A worker stopped half way does not have the same call again at once."""
        self._analysis_on()
        call = self._recorded(1)
        seen = []

        def handler(request):
            seen.append(
                (request.url.path, call.analysis_attempts, call.analysis_retry_at)
            )
            return self._model_api(request)

        self._analyze(handler)
        transcription = next(item for item in seen if "transcriptions" in item[0])
        self.assertEqual(transcription[1], 1)
        self.assertTrue(transcription[2], "and when it may come again")
        self.assertEqual(call.analysis_state, "completed")
        # run as the scheduled job, the attempt is committed first, then the call
        commits = []
        other = self._recorded(2)
        with patch.object(
            type(self.env["ir.cron"]),
            "_commit_progress",
            lambda cron, *args, **kwargs: commits.append(other.analysis_attempts),
        ):
            self.Call = self.Call.with_context(cron_id=1)
            self._analyze(self._model_api)
        self.assertEqual(commits, [1, 1])
        self.assertEqual(other.analysis_state, "completed")

    def test_analysis_batches_stand_alone(self):
        """A broken call costs only itself, and a full batch asks for the next."""
        self._analysis_on()
        broken, fine, later = (self._recorded(n) for n in (1, 2, 3))
        cron = self.env.ref("voiceml_connector.cron_analyze_recordings")
        triggers = self.env["ir.cron.trigger"].search_count
        analyze = type(self.Call)._analyze_recording

        def explode(call, http, now):
            analyze(call, http, now)
            if call == broken:
                raise RuntimeError("unexpected")

        with (
            patch.object(type(self.Call), "_analyze_recording", explode),
            self.assertLogs(ANALYSIS, "ERROR"),
        ):
            self._analyze(self._model_api)
        self.assertEqual(
            (broken.analysis_state, broken.analysis_attempts, broken.summary),
            ("pending", 1, False),
            "rolled back alone and counted as an attempt",
        )
        self.assertEqual(
            (fine.analysis_state, later.analysis_state), ("completed", False)
        )
        self.assertEqual(triggers([("cron_id", "=", cron.id)]), 1)
        self._analyze(self._model_api)
        self.assertEqual(later.analysis_state, "completed")
        self.assertEqual(
            triggers([("cron_id", "=", cron.id)]), 1, "one call left: no next run"
        )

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
        # the insert sits in a savepoint (two statements): a SID that a racing
        # request logged first is found again instead of failing the webhook
        with self.assertQueryCount(6, admin=True):
            call = logged()
        self.env.invalidate_all()
        with self.assertQueryCount(1, admin=True):
            logged()  # a repeated SID is one lookup
        for status, count in (("in-progress", 2), ("ringing", 2), ("completed", 5)):
            self.env.invalidate_all()
            with self.assertQueryCount(count, admin=True):
                call._voiceml_status({"CallStatus": status, "CallDuration": "5"})


ROUTE_CALLER = "+15005550100"
ROUTE_DIRECT = "+15005550101"
ROUTE_GROUP = "+15005550102"
ROUTE_ONLY = "+15005550103"
ROUTE_MENU = "+15005550104"
ROUTE_QUEUE = "+15005550105"
ROUTE_SETTINGS = {
    "voiceml_phone_enabled": True,
    "voiceml_signing_key_sid": "SK" + "2" * 32,
    "voiceml_signing_key_secret": "test-signing-secret",
    "voiceml_phone_app_sid": "AP" + "3" * 32,
}


@tagged("post_install", "-at_install")
class TestRoutingEligibility(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(ROUTE_SETTINGS)
        cls.route_call = 0
        cls.eligible = new_test_user(
            cls.env,
            "vml_route_ok",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
            voiceml_screen=False,
        )
        cls.archived = new_test_user(
            cls.env,
            "vml_route_archived",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550202",
            voiceml_screen=False,
        )
        cls.removed = new_test_user(
            cls.env,
            "vml_route_removed",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550203",
            voiceml_screen=False,
        )
        (cls.eligible | cls.archived | cls.removed).write(
            {"voiceml_ring_browser": True}
        )
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.numbers = {
            phone: Number.create({"phone": phone, "sid": sid("PN", index)})
            for index, phone in enumerate(
                (ROUTE_DIRECT, ROUTE_GROUP, ROUTE_ONLY, ROUTE_MENU, ROUTE_QUEUE),
                60,
            )
        }
        cls.menu = cls.env["voiceml.menu"].create(
            {
                "name": "Route menu",
                "company_id": cls.company.id,
                "welcome": "Choose.",
            }
        )
        cls.option = cls.env["voiceml.menu.option"].create(
            {
                "menu_id": cls.menu.id,
                "digit": "1",
                "label": "Team",
                "user_id": cls.archived.id,
            }
        )
        cls.queue = cls.env["voiceml.queue"].create(
            {
                "name": "Route queue",
                "company_id": cls.company.id,
                "agent_ids": [Command.set([cls.archived.id])],
                "fallback_user_id": cls.archived.id,
            }
        )

    def _configure_routes(self, user):
        Number = self.env["voiceml.number"].with_context(voiceml_sync=True)
        Number.browse(self.numbers[ROUTE_DIRECT].id).write(
            {
                "user_id": user.id,
                "ring_user_ids": [Command.clear()],
                "menu_id": False,
                "queue_id": False,
            }
        )
        Number.browse(self.numbers[ROUTE_GROUP].id).write(
            {
                "user_id": False,
                "ring_user_ids": [Command.set([user.id, self.eligible.id])],
                "ring_timeout": 20,
                "ring_greeting": "Group unavailable.",
            }
        )
        Number.browse(self.numbers[ROUTE_ONLY].id).write(
            {
                "ring_user_ids": [Command.set([user.id])],
                "ring_greeting": "Group unavailable.",
            }
        )
        Number.browse(self.numbers[ROUTE_MENU].id).write({"menu_id": self.menu.id})
        Number.browse(self.numbers[ROUTE_QUEUE].id).write({"queue_id": self.queue.id})
        self.option.write({"user_id": user.id})
        self.queue.write(
            {
                "agent_ids": [Command.set([user.id])],
                "fallback_user_id": user.id,
            }
        )

    def _post_number(self, phone, call_sid):
        response = self.post(
            "/voiceml/webhook/number",
            {
                "CallSid": call_sid,
                "From": ROUTE_CALLER,
                "To": phone,
                "Direction": "inbound",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        return ET.fromstring(response.content)

    def _next_call(self):
        type(self).route_call += 1
        return sid("CA", 800 + type(self).route_call)

    def _check_ineligible(self, user):
        self.assertFalse(user._voiceml_eligible(self.company))
        self.assertFalse(user._voiceml_reachable(self.company))
        self.assertFalse(user._voiceml_browser_client(self.company))
        identity = user._voiceml_phone_identity(self.company)

        # Direct number: generic unavailable, before attribution or voicemail.
        call_sid = self._next_call()
        root = self._post_number(ROUTE_DIRECT, call_sid)
        self.assertEqual([element.tag for element in root], ["Say", "Hangup"])
        self.assertFalse(self.env["voiceml.call"].search([("sid", "=", call_sid)]))
        missed = self._next_call()
        response = self.post(
            f"/voiceml/webhook/dial/{user.id}",
            {
                "CallSid": missed,
                "DialCallStatus": "no-answer",
                "DialBridged": "false",
            },
        )
        root = ET.fromstring(response.content)
        self.assertEqual([element.tag for element in root], ["Hangup"])

        # Ring group: only eligible members ring; otherwise the group voicemail.
        call_sid = self._next_call()
        root = self._post_number(ROUTE_GROUP, call_sid)
        dial = root.find("Dial")
        self.assertIsNotNone(dial)
        legs = [(leg.tag, leg.text) for leg in dial]
        self.assertIn(("Number", self.eligible.voiceml_phone), legs)
        self.assertIn(
            ("Client", self.eligible._voiceml_phone_identity(self.company)), legs
        )
        self.assertNotIn(("Number", user.voiceml_phone), legs)
        self.assertNotIn(("Client", identity), legs)
        call = self.env["voiceml.call"].search([("sid", "=", call_sid)])
        self.assertEqual(call.ring_user_ids, self.eligible)
        self.assertFalse(call.user_id)

        call_sid = self._next_call()
        root = self._post_number(ROUTE_ONLY, call_sid)
        self.assertEqual([element.tag for element in root], ["Say", "Record"])
        self.assertEqual(root[0].text, "Group unavailable.")
        call = self.env["voiceml.call"].search([("sid", "=", call_sid)])
        self.assertFalse(call.ring_user_ids)
        self.assertFalse(call.user_id)
        self.post(
            "/voiceml/webhook/voicemail",
            {
                "CallSid": call_sid,
                "RecordingSid": sid("RE", 700 + type(self).route_call),
                "RecordingStatus": "completed",
            },
        )

        # Menu user option: generic unavailable, no attribution to the user.
        call_sid = self._next_call()
        root = self._post_number(ROUTE_MENU, call_sid)
        self.assertIsNotNone(root.find("Gather"))
        response = self.post(
            f"/voiceml/webhook/menu/{self.menu.id}",
            {"CallSid": call_sid, "Digits": "1"},
        )
        root = ET.fromstring(response.content)
        self.assertEqual([element.tag for element in root], ["Say", "Hangup"])
        self.assertEqual(root[0].text, "Sorry, this option is not available.")
        call = self.env["voiceml.call"].search([("sid", "=", call_sid)])
        self.assertFalse(call.user_id)

        # Queue availability and fallback: the ineligible agent is not counted
        # and the ineligible fallback does not own or voicemail the call.
        self.assertFalse(
            self.queue.agent_ids.filtered(
                lambda member: member._voiceml_reachable(self.company)
            )
        )
        call_sid = self._next_call()
        root = self._post_number(ROUTE_QUEUE, call_sid)
        self.assertEqual([element.tag for element in root], ["Say", "Hangup"])
        self.assertIn("No agent is available", root[0].text)
        entry = self.env["voiceml.queue.call"].search([("call_sid", "=", call_sid)])
        self.assertTrue(entry)
        self.assertFalse(entry.call_id.user_id)

        notices = self.env["mail.message"].search(
            [
                ("partner_ids", "in", user.partner_id.ids),
                ("subject", "in", ["Missed call", "New voicemail"]),
            ]
        )
        self.assertFalse(notices)

    def test_archived_and_removed_users_are_not_routed(self):
        self._configure_routes(self.archived)
        self.archived.active = False
        self._check_ineligible(self.archived)

        self._configure_routes(self.removed)
        other_company = self.env["res.company"].create({"name": "Route other"})
        self.removed.write(
            {
                "company_id": other_company.id,
                "company_ids": [Command.set([other_company.id])],
            }
        )
        self.removed.invalidate_recordset()
        self._check_ineligible(self.removed)
