from unittest.mock import patch

import httpx

from odoo import fields
from odoo.exceptions import AccessError, LockError, UserError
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

    def test_a_lead_made_for_a_webhook_is_the_numbers_user_or_nobodys(self):
        number = self.env["voiceml.number"].search([("phone", "=", LINE)])
        number.with_context(voiceml_sync=True).write(
            {
                "target_model_id": self.env["ir.model"]._get_id("crm.lead"),
                "call_record": True,
                "user_id": self.user.id,
            }
        )
        webhook = self.company._voiceml_technical_env("user_voiceml_webhook")
        partner = self.env["res.partner"]
        lead = number.with_env(webhook)._voiceml_make_record(
            self.company, partner, "Call from Caller Co"
        )
        self.assertEqual(lead.user_id, self.user)
        # without a routed user the lead is unassigned, never the technical user's
        number.with_context(voiceml_sync=True).user_id = False
        lead = number.with_env(webhook)._voiceml_make_record(
            self.company, partner, "Call from Caller Co"
        )
        self.assertFalse(lead.user_id)
        self.assertTrue(lead.with_user(self.user).has_access("read"))

    def test_merged_and_deleted_leads_keep_their_calls_reachable(self):
        lead_model = self.env["ir.model"]._get_id("crm.lead")
        other = self.env["crm.lead"].create(
            {
                "name": "Second opportunity",
                "type": "opportunity",
                "company_id": self.company.id,
                "user_id": self.user.id,
            }
        )
        first = self._call(61, record_model_id=lead_model, record_res_id=self.lead.id)
        second = self._call(62, record_model_id=lead_model, record_res_id=other.id)
        kept = (self.lead | other).merge_opportunity(auto_unlink=True)
        self.assertEqual(
            {first.record_res_id, second.record_res_id}, {kept.id}, "both follow"
        )
        self.assertEqual(kept.voiceml_call_count, 2)
        # a deleted lead leaves its calls free for a new lead
        gone = self.env["crm.lead"].create(
            {"name": "Gone", "type": "opportunity", "company_id": self.company.id}
        )
        third = self._call(63, record_model_id=lead_model, record_res_id=gone.id)
        gone.unlink()
        self.assertFalse(third.record_model_id)
        self.assertEqual(third.record_res_id, 0)

    def test_unique_match_chatter_and_call_history(self):
        self.lead.copy({"company_id": self.other_company.id, "user_id": False})
        call = self._call(1)
        self._finish(call)
        self._finish(call)
        self.assertEqual(call.action_open_record()["res_id"], self.lead.id)
        self.assertEqual(call.record_model_id.model, "crm.lead")
        notes = self.lead.message_ids.filtered(
            lambda msg: "A call was logged" in msg.body
        )
        self.assertEqual(len(notes), 1)
        self.assertNotIn("completed", notes.body)
        self.assertNotIn("42", notes.body)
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

    def test_create_lead_needs_an_external_number(self):
        leads = self.env["crm.lead"].search_count([])
        internal = self._call(201, direction="internal", from_number=False)
        inbound = self._call(202, from_number=False)
        outbound = self._call(203, direction="outbound", to_number=False)
        for call in (internal, inbound, outbound):
            with (
                self.subTest(call=call.sid),
                self.assertRaisesRegex(UserError, "external number"),
            ):
                call.action_voiceml_create_lead()
        self.assertEqual(self.env["crm.lead"].search_count([]), leads)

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

    def test_create_lead_while_the_call_is_locked(self):
        """A call another transaction holds is refused with a plain message."""
        call = self._call(1)
        leads = self.env["crm.lead"].search_count([])
        with (
            patch.object(
                self.registry["voiceml.call"],
                "lock_for_update",
                side_effect=LockError("Cannot grab a lock on records"),
            ),
            self.assertRaisesRegex(UserError, "being updated") as caught,
        ):
            call.with_user(self.user).action_voiceml_create_lead()
        # the web client shows a UserError as a message, a LockError as a crash
        self.assertIs(type(caught.exception), UserError)
        self.assertEqual(self.env["crm.lead"].search_count([]), leads)
        self.assertFalse(call.record_model_id)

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

    def test_the_panels_callback_keeps_the_lead(self):
        calls = self.Call.with_user(self.user)
        for n, lead_id, number in (
            (2, self.lead.id, CALLER),
            # a lead whose number was not dialed is not the call's record
            (3, self.lead.id, "+12165280911"),
            (4, False, CALLER),
        ):
            with self.mock_api(
                lambda request, n=n: json_response(
                    {"sid": sid("CA", n), "status": "queued"}
                )
            ):
                calls.action_click_to_call(number, lead_id)
            call = self.Call.search([("sid", "=", sid("CA", n))])
            self.assertEqual(
                call.record_res_id, self.lead.id if n == 2 else 0, (lead_id, number)
            )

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

    def test_browser_calls_keep_the_exact_lead(self):
        self.company.write(
            {
                "voiceml_phone_enabled": True,
                "voiceml_signing_key_sid": "SK" + "2" * 32,
                "voiceml_signing_key_secret": "test-signing-secret",
                "voiceml_phone_app_sid": "AP" + "3" * 32,
            }
        )
        self.lead.copy()  # another lead with the same number
        calls = self.Call.with_user(self.user)
        self.assertTrue(calls.action_browser_call(CALLER, self.lead.id))
        row = self.env["voiceml.phone.call"].sudo().search([])
        self.assertEqual(
            (row.record_model_id.model, row.record_res_id), ("crm.lead", self.lead.id)
        )
        call = row._log(self.env, sid("CA", 7), {"From": LINE, "To": CALLER})
        self.assertEqual(call.record_res_id, self.lead.id)
        # a lead the call was not placed to is not its record
        self.assertTrue(calls.action_browser_call(AGENT_PHONE, self.lead.id))
        self.assertFalse(
            self.env["voiceml.phone.call"].sudo().search([], limit=1).record_model_id
        )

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
