from datetime import timedelta, timezone
from email.utils import format_datetime
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.voiceml_connector.tests.common import VoiceMLCase, json_response, sid

CALLER = "+16313530000"
LINE = "+18029886911"
AGENT_PHONE = "+12165285911"


@tagged("post_install", "-at_install")
class TestVoiceMLCrm(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            "vml_crm_sales",
            groups="sales_team.group_sale_salesman,voiceml_connector.group_voiceml_user",
            voiceml_phone=AGENT_PHONE,
        )
        cls.other_company = cls.env["res.company"].create({"name": "Other Company"})
        cls.lead = cls.env["crm.lead"].create(
            {
                "name": "Test opportunity",
                "type": "opportunity",
                "company_id": cls.company.id,
                "phone": CALLER,
                "user_id": cls.user.id,
            }
        )
        cls.env["voiceml.number"].create({"phone": LINE, "sid": sid("PN", 1)})
        cls.env["voiceml.caller.id"].create(
            {"phone": LINE, "kind": "did", "state": "validated", "is_default": True}
        )
        cls.Call = cls.env["voiceml.call"]

    def _call(self, n, **values):
        return self.Call.create(
            {
                "sid": sid("CA", n),
                "direction": "inbound",
                "from_number": CALLER,
                "to_number": LINE,
                "company_id": self.company.id,
                "user_id": self.user.id,
                **values,
            }
        )

    def _finish(self, call):
        env = self.company._voiceml_technical_env("user_voiceml_webhook")
        call.with_env(env)._voiceml_status(
            {"CallStatus": "completed", "CallDuration": "42"}
        )

    def test_unique_match_chatter_and_call_history(self):
        self.lead.copy({"company_id": self.other_company.id, "user_id": False})
        call = self._call(1)
        self._finish(call)
        self._finish(call)
        self.assertEqual(call.action_open_record()["res_id"], self.lead.id)
        self.assertEqual(call.record_model_id.model, "crm.lead")
        self.assertEqual(
            len(
                self.lead.message_ids.filtered(lambda msg: "completed, 42" in msg.body)
            ),
            1,
        )
        self._call(
            2,
            user_id=False,
            record_model_id=call.record_model_id.id,
            record_res_id=self.lead.id,
        )
        lead = self.lead.with_user(self.user)
        self.assertEqual(
            lead.voiceml_call_count, 1, "Other agents' calls stay private."
        )
        self.assertEqual(
            self.Call.with_user(self.user)
            .search(lead.action_voiceml_calls()["domain"])
            .ids,
            call.ids,
        )

    def test_ambiguous_and_explicit_targets(self):
        self.lead.copy()
        call = self._call(1)
        self._finish(call)
        self.assertFalse(call.record_model_id)

        partner = self.env["res.partner"].create({"name": "Explicit target"})
        explicit = self._call(
            2,
            record_model_id=self.env["ir.model"]._get_id("res.partner"),
            record_res_id=partner.id,
        )
        self._finish(explicit)
        self.assertEqual(explicit.record_model_id.model, "res.partner")
        self.assertEqual(explicit.record_res_id, partner.id)

    def test_won_and_companyless_leads_are_not_matched(self):
        """Only an open lead of the call's own company is matched by number."""
        won = self.env["crm.stage"].search([("is_won", "=", True)], limit=1)
        self.assertTrue(won)
        self.lead.stage_id = won
        first = self._call(1)
        self._finish(first)
        self.assertFalse(first.record_model_id, "a won opportunity is closed")
        self.lead.copy({"company_id": False})
        second = self._call(2)
        self._finish(second)
        self.assertFalse(
            second.record_model_id, "a lead of no company is nobody's to match"
        )

    def test_create_lead_on_a_call_linked_elsewhere(self):
        partner = self.env["res.partner"].create({"name": "Explicit target"})
        call = self._call(
            1,
            record_model_id=self.env["ir.model"]._get_id("res.partner"),
            record_res_id=partner.id,
        )
        leads = self.env["crm.lead"].search_count([])
        with self.assertRaisesRegex(UserError, "already linked to a record"):
            call.with_user(self.user).action_voiceml_create_lead()
        self.assertEqual(self.env["crm.lead"].search_count([]), leads)
        self.assertEqual(call.record_res_id, partner.id)

    def test_crm_callback_links_exact_lead(self):
        duplicate = self.lead.copy()
        with self.mock_api(
            lambda request: json_response({"sid": sid("CA", 1), "status": "queued"})
        ):
            self.lead.with_user(self.user).action_voiceml_callback()
        call = self.Call.search([("sid", "=", sid("CA", 1))])
        self.assertEqual(call.to_number, CALLER)
        self.assertEqual(call.record_res_id, self.lead.id)
        self._finish(call)
        self.assertEqual(call.record_res_id, self.lead.id)
        self.assertNotEqual(call.record_res_id, duplicate.id)

        self.user.sudo().company_ids |= self.other_company
        foreign = self.lead.copy(
            {"company_id": self.other_company.id, "user_id": self.user.id}
        )
        allowed = [self.company.id, self.other_company.id]
        with self.assertRaisesRegex(UserError, "lead's company"):
            foreign.with_user(self.user).with_context(
                allowed_company_ids=allowed
            ).action_voiceml_callback()

    def test_create_lead_reuses_link_and_respects_call_access(self):
        call = self._call(1, from_number=AGENT_PHONE)
        self._finish(call)
        owned = call.with_user(self.user)
        action = owned.action_voiceml_create_lead()
        self.assertEqual(action["res_model"], "crm.lead")
        self.assertEqual(owned.action_voiceml_create_lead()["res_id"], action["res_id"])
        lead = self.env["crm.lead"].browse(action["res_id"])
        self.assertEqual(lead.company_id, self.company)
        self.assertEqual(lead.phone, AGENT_PHONE)

        another = self._call(2, user_id=False)
        with self.assertRaises(AccessError):
            another.with_user(self.user).action_voiceml_create_lead()

    def test_browser_calls_wait_for_provider_and_keep_exact_lead(self):
        self.company.voiceml_provider = "voiceml"
        domain = self.env["voiceml.sip.domain"].create(
            {"sid": sid("SD", 1), "domain_name": "sip.example.com"}
        )
        credentials = self.env["voiceml.sip.credential.list"].create(
            {"sid": sid("CL", 1), "friendly_name": "+18029886911"}
        )
        self.env["voiceml.sip.credential"].create(
            {
                "sid": sid("CR", 1),
                "domain_id": domain.id,
                "credential_list_id": credentials.id,
                "username": "101",
                "password": "password",
                "user_id": self.user.id,
            }
        )
        self.lead.copy()
        calls = self.Call.with_user(self.user)
        for _attempt in range(2):
            self.assertTrue(
                calls.action_track_browser_call("sip-id", CALLER, self.lead.id)
            )
        queue = self.env["voiceml.browser.call"]
        self.assertEqual(queue.search_count([]), 1)
        item = queue.search([])
        search = [("sid", "=", item.sid)]
        with self.mock_api(lambda request: json_response({"code": 20404}, 404)):
            queue._cron_reconcile()
        self.assertFalse(calls.search(search))
        self.assertTrue(item.exists())
        item.next_check = item.create_date
        created = item.create_date.replace(tzinfo=timezone.utc)
        self.assertFalse(
            item._matches_origin(
                SimpleNamespace(
                    from_="+18029886911",
                    date_created=format_datetime(created - timedelta(minutes=3)),
                )
            )
        )
        remote = {
            "sid": item.sid,
            "account_sid": self.company.voiceml_account_sid,
            "direction": "outbound-dial",
            "from": "+18029886911",
            "date_created": format_datetime(created),
            "to": CALLER,
            "status": "completed",
            "duration": "42",
        }
        with self.mock_api(lambda request: json_response(remote)):
            queue._cron_reconcile()
            queue._cron_reconcile()
        self.assertFalse(item.exists())
        call = calls.search(search)
        self.assertEqual(call.record_res_id, self.lead.id)
        self.assertEqual((call.status, call.duration), ("completed", 42))

    def test_recorded_call_analysis_retries_summary_and_respects_call_access(self):
        self.company.write(
            {
                "voiceml_llm_url": "https://models.example.com/v1",
                "voiceml_llm_model": "chat-test",
                "voiceml_speech_model": "speech-test",
            }
        )
        call = self._call(1)
        self._finish(call)
        recording = self.env["ir.attachment"].create(
            {
                "name": "recording.wav",
                "raw": b"audio",
                "res_model": "voiceml.call",
                "res_id": call.id,
                "mimetype": "audio/wav",
            }
        )
        call.recording_id = recording
        requests = []

        def handler(request):
            requests.append(request.url.path)
            if request.url.path.endswith("/audio/transcriptions"):
                return json_response({"text": "Please call me tomorrow."})
            if requests.count("/v1/chat/completions") == 1:
                return json_response({"error": "try later"}, 503)
            return json_response(
                {"choices": [{"message": {"content": "Follow up tomorrow."}}]}
            )

        real_client = httpx.Client
        with patch(
            "odoo.addons.voiceml_connector.models.voiceml_recording_analysis.httpx.Client",
            side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(handler), **kwargs
            ),
        ):
            self.Call._cron_analyze_recordings()
            self.assertFalse(requests)
            self.company.voiceml_analyze_calls = True
            with self.assertLogs(
                "odoo.addons.voiceml_connector.models.voiceml_recording_analysis",
                "WARNING",
            ):
                self.Call._cron_analyze_recordings()
            self.assertEqual(call.transcript, "Please call me tomorrow.")
            self.assertFalse(call.summary)
            self.assertEqual(call.analysis_attempts, 1)
            call.analysis_retry_at = fields.Datetime.now()
            self.Call._cron_analyze_recordings()
            self.Call._cron_analyze_recordings()
        self.assertEqual(
            requests,
            [
                "/v1/audio/transcriptions",
                "/v1/chat/completions",
                "/v1/chat/completions",
            ],
        )
        self.assertEqual(call.analysis_state, "completed")
        self.assertEqual(call.summary, "Follow up tomorrow.")
        self.assertEqual(
            self.lead.with_user(self.user).voiceml_latest_recorded_summary, call.summary
        )
        self._call(
            2,
            status="completed",
            date_end=call.date_end,
            user_id=False,
            record_model_id=call.record_model_id.id,
            record_res_id=self.lead.id,
            analysis_state="completed",
            summary="Private call.",
        )
        self.lead.invalidate_recordset(["voiceml_latest_recorded_summary"])
        self.assertEqual(
            self.lead.with_user(self.user).voiceml_latest_recorded_summary, call.summary
        )

    def test_completed_provider_recording_transcript_is_reused(self):
        call = self._call(1, recording_sid=sid("RE", 1))

        def handler(request):
            self.assertTrue(
                request.url.path.endswith(
                    f"/Recordings/{call.recording_sid}/Transcriptions.json"
                )
            )
            return json_response(
                {
                    "transcriptions": [
                        {
                            "recording_sid": call.recording_sid,
                            "status": "completed",
                            "transcription_text": " Existing transcript. ",
                        }
                    ]
                }
            )

        with self.mock_api(handler):
            self.assertEqual(
                call._provider_recording_transcript(), "Existing transcript."
            )
