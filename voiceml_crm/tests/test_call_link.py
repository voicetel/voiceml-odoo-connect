from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.voiceml_connector.tests.common import (
    VoiceMLCase,
    json_response,
    sid,
)

CUSTOMER = "+16313530099"
CUSTOMER_FORMATTED = "+1 631-353-0099"
LINE = "+18029886911"
CALLER_ID = "+15005550007"
AGENT_PHONE = "+15005550200"


@tagged("post_install", "-at_install")
class TestVoiceMLCallLink(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            "vml_call_link_sales",
            groups="sales_team.group_sale_salesman,voiceml_connector.group_voiceml_user",
            voiceml_phone=AGENT_PHONE,
        )
        cls.Call = cls.env["voiceml.call"]
        cls.Lead = cls.env["crm.lead"]
        cls.lead_model_id = cls.env["ir.model"]._get_id("crm.lead")
        cls.env["voiceml.number"].create({"phone": LINE, "sid": sid("PN", 9101)})
        cls.env["voiceml.caller.id"].create(
            {
                "phone": CALLER_ID,
                "kind": "did",
                "state": "validated",
                "is_default": True,
            }
        )

    def _lead(self, name, phone=CUSTOMER, **values):
        return self.Lead.create(
            {
                "name": name,
                "type": "lead",
                "company_id": self.company.id,
                "phone": phone,
                "user_id": self.user.id,
                **values,
            }
        )

    def _call(self, n, **values):
        return self.Call.create(
            {
                "sid": sid("CA", 90000 + n),
                "direction": "inbound",
                "from_number": CUSTOMER,
                "to_number": LINE,
                "company_id": self.company.id,
                **values,
            }
        )

    def _finish(self, call, status="completed", duration="42"):
        env = self.company._voiceml_technical_env("user_voiceml_webhook")
        call.with_env(env)._voiceml_status(
            {"CallStatus": status, "CallDuration": duration}
        )

    def _click(self, n, number, lead_id=False):
        with self.mock_api(
            lambda request: json_response(
                {"sid": sid("CA", 90000 + n), "status": "queued"}
            )
        ):
            self.Call.with_user(self.user).action_click_to_call(number, lead_id)
        return self.Call.search([("sid", "=", sid("CA", 90000 + n))])

    def test_fallback_click_to_call_links_exact_lead_among_duplicates(self):
        first = self._lead("First duplicate")
        second = self._lead("Second duplicate")
        self.assertEqual(first.phone_sanitized, CUSTOMER)
        self.assertEqual(second.phone_sanitized, CUSTOMER)

        # What the phone-field button sends when the browser phone declines it.
        call = self._click(1, CUSTOMER_FORMATTED, second.id)
        self.assertEqual(call.to_number, CUSTOMER)
        self.assertEqual(call.record_model_id.id, self.lead_model_id)
        self.assertEqual(call.record_res_id, second.id)

        self._finish(call)
        self.assertEqual(call.record_res_id, second.id)
        self.assertFalse(
            first.message_ids.filtered(lambda msg: "completed, 42" in msg.body)
        )
        self.assertTrue(
            second.message_ids.filtered(lambda msg: "completed, 42" in msg.body)
        )

    def test_fallback_without_lead_id_leaves_duplicates_unlinked(self):
        first = self._lead("First duplicate")
        second = self._lead("Second duplicate")

        call = self._click(2, CUSTOMER, False)
        self.assertFalse(call.record_model_id)
        self.assertFalse(call.record_res_id)

        self._finish(call)
        self.assertFalse(call.record_model_id)
        self.assertFalse(call.record_res_id)
        self.assertFalse(
            first.message_ids.filtered(lambda msg: "completed, 42" in msg.body)
        )
        self.assertFalse(
            second.message_ids.filtered(lambda msg: "completed, 42" in msg.body)
        )

    def test_concurrent_terminal_callback_rechecks_status_after_lock(self):
        lead = self._lead("Race lead")
        partner = self.env["res.partner"].create(
            {"name": "Race partner", "phone": CUSTOMER}
        )
        call = self._call(
            10,
            status="ringing",
            user_id=self.user.id,
            partner_id=partner.id,
        )
        self.assertEqual(call.status, "ringing")

        real_execute = type(self.env.cr).execute
        locked = []

        def fake_execute(cursor, query, params=None, **kwargs):
            sql = query if isinstance(query, str) else ""
            if not locked and "FOR UPDATE" in sql and "voiceml_call" in sql:
                locked.append(True)
                # A competing callback committed its terminal status before
                # our lock; the database row moved on but our cache did not.
                real_execute(
                    cursor,
                    "UPDATE voiceml_call SET status = %s, duration = %s WHERE id = %s",
                    ("completed", 17, call.id),
                )
                self.assertEqual(call.status, "ringing")
            return real_execute(cursor, query, params, **kwargs)

        with patch.object(
            type(self.env.cr),
            "execute",
            autospec=True,
            side_effect=fake_execute,
        ):
            self._finish(call, status="completed", duration="99")

        self.assertTrue(locked, "status update never locked the call row")
        call.invalidate_recordset()
        self.assertEqual(call.status, "completed")
        self.assertEqual(call.duration, 17, "losing callback overwrote duration")
        self.assertFalse(call.date_end, "losing callback wrote date_end")
        self.assertFalse(
            lead.message_ids.filtered(lambda m: "call completed," in (m.body or ""))
        )
        self.assertFalse(
            partner.message_ids.filtered(lambda m: "call completed," in (m.body or ""))
        )

    def test_terminal_summary_not_duplicated_on_repeat_or_other_terminal(self):
        lead = self._lead("Repeat lead")
        partner = self.env["res.partner"].create(
            {"name": "Repeat partner", "phone": CUSTOMER}
        )
        call = self._call(
            11,
            status="in-progress",
            user_id=self.user.id,
            partner_id=partner.id,
        )
        self._finish(call, status="completed", duration="42")
        self._finish(call, status="completed", duration="77")
        self._finish(call, status="busy", duration="0")
        call.invalidate_recordset()
        self.assertEqual((call.status, call.duration), ("completed", 42))
        self.assertEqual(
            len(
                lead.message_ids.filtered(lambda m: "call completed," in (m.body or ""))
            ),
            1,
        )
        self.assertEqual(
            len(
                partner.message_ids.filtered(
                    lambda m: "call completed," in (m.body or "")
                )
            ),
            1,
        )

    def _sales_user(self, login, company):
        return new_test_user(
            self.env,
            login,
            groups="sales_team.group_sale_salesman,voiceml_connector.group_voiceml_user",
            company_id=company.id,
            company_ids=[(6, 0, [company.id])],
            voiceml_phone=AGENT_PHONE,
        )

    def test_summary_note_not_posted_where_lead_audience_cannot_read_call(self):
        other_sales = self._sales_user("vml_other_lead_sales", self.company)
        other_company = self.env["res.company"].create({"name": "Other Co 156"})
        company_b_reader = self._sales_user("vml_co_b_reader", other_company)
        # Give a company B reader access to the shared company-less lead.
        shared_companyless = self.Lead.create(
            {
                "name": "Companyless shared lead",
                "type": "lead",
                "company_id": False,
                "user_id": False,
                "phone": "+16313530701",
            }
        )
        other_assigned = self._lead(
            "Assigned to other sales", phone="+16313530702", user_id=other_sales.id
        )
        unassigned = self._lead(
            "Unassigned shared lead", phone="+16313530703", user_id=False
        )

        # Each reader can read the lead but cannot read a call owned by self.user.
        lead_reader_checks = [
            (
                other_assigned,
                other_sales,
                self.company.id,
            ),
            (
                unassigned,
                other_sales,
                self.company.id,
            ),
            (
                shared_companyless,
                company_b_reader,
                other_company.id,
            ),
        ]
        for idx, (lead, reader, reader_company_id) in enumerate(lead_reader_checks):
            call = self._call(
                20 + idx,
                from_number=lead.phone_sanitized,
                user_id=self.user.id,
                status="in-progress",
                record_model_id=self.lead_model_id,
                record_res_id=lead.id,
            )
            call_for_reader = call.with_user(reader).with_context(
                allowed_company_ids=[reader_company_id]
            )
            lead_for_reader = lead.with_user(reader).with_context(
                allowed_company_ids=[reader_company_id]
            )
            self.assertTrue(lead_for_reader.has_access("read"))
            self.assertFalse(call_for_reader.has_access("read"))
            notes_before = len(lead.message_ids)

            self._finish(call)

            self.assertEqual(call.record_res_id, lead.id, "link itself is kept")
            self.assertEqual(len(lead.message_ids), notes_before, lead.name)
            for msg in lead.message_ids:
                self.assertNotIn("completed", (msg.body or "").lower())
                self.assertNotIn(self.user.name, msg.body or "")

        # The automatic number-matching branch must also respect this rule.
        auto_call = self._call(
            29,
            from_number=other_assigned.phone_sanitized,
            user_id=self.user.id,
        )
        notes_before = len(other_assigned.message_ids)
        self._finish(auto_call)
        self.assertEqual(auto_call.record_res_id, other_assigned.id)
        self.assertEqual(len(other_assigned.message_ids), notes_before)

    def test_summary_note_posted_to_lead_assigned_to_call_participant(self):
        member = self._sales_user("vml_handoff_member", self.company)
        lead = self._lead("Member lead", phone="+16313530710", user_id=member.id)
        call = self._call(
            30,
            from_number="+16313530710",
            user_id=self.user.id,
            handoff_target_id=member.id,
            status="in-progress",
        )
        self.assertTrue(
            call.with_user(member)
            .with_context(allowed_company_ids=[self.company.id])
            .has_access("read"),
            "handoff target can read this call under record rules",
        )
        self._finish(call)
        self.assertEqual(call.record_res_id, lead.id)
        self.assertEqual(
            len(
                lead.message_ids.filtered(
                    lambda m: "call completed, 42" in (m.body or "")
                )
            ),
            1,
        )

    def test_deleted_lead_link_cleared_on_terminal_and_open_is_controlled(self):
        phone = "+16313530720"
        lead = self._lead("Doomed lead", phone=phone)
        other = self._lead("Same phone other lead", phone=phone)
        call = self._call(
            40,
            from_number=phone,
            user_id=self.user.id,
            status="in-progress",
            record_model_id=self.lead_model_id,
            record_res_id=lead.id,
        )
        lead.unlink()
        call.invalidate_recordset(["record_model_id", "record_res_id"])
        self.assertTrue(call.record_model_id)
        self.assertTrue(call.record_res_id)

        with self.assertRaisesRegex(UserError, "no longer exists") as cm:
            call.with_user(self.user).action_open_record()
        self.assertIs(type(cm.exception), UserError)

        # A later terminal webhook clears the dangling link and does not post
        # the summary to another lead that happens to share the number.
        self._finish(call)
        call.invalidate_recordset(["record_model_id", "record_res_id"])
        self.assertFalse(call.record_model_id)
        self.assertFalse(call.record_res_id)
        self.assertFalse(
            other.message_ids.filtered(lambda m: "completed" in (m.body or ""))
        )

        # With the link cleared, the lead button's action works again.
        action = call.with_user(self.user).action_voiceml_create_lead()
        new_lead = self.Lead.browse(action["res_id"])
        self.assertTrue(new_lead.exists())
        self.assertNotEqual(new_lead.id, lead.id)
        self.assertEqual(call.record_res_id, new_lead.id)

    def test_create_lead_replaces_dangling_link_without_waiting_for_webhook(self):
        phone = "+16313530721"
        lead = self._lead("Doomed lead 2", phone=phone)
        old_id = lead.id
        call = self._call(
            41,
            from_number=phone,
            user_id=self.user.id,
            status="in-progress",
            record_model_id=self.lead_model_id,
            record_res_id=old_id,
        )
        lead.unlink()

        action = call.with_user(self.user).action_voiceml_create_lead()
        self.assertEqual(action["res_model"], "crm.lead")
        self.assertNotEqual(action["res_id"], old_id)
        self.assertTrue(self.Lead.browse(action["res_id"]).exists())
        self.assertEqual(call.record_res_id, action["res_id"])
        self.assertEqual(action["res_id"], call.action_open_record()["res_id"])

        # Non-lead dangling links also get a controlled UserError, not AccessError.
        partner = self.env["res.partner"].create({"name": "Doomed contact"})
        pcall = self._call(
            42,
            user_id=self.user.id,
            record_model_id=self.env["ir.model"]._get_id("res.partner"),
            record_res_id=partner.id,
        )
        partner.unlink()
        with self.assertRaisesRegex(UserError, "no longer exists") as cm:
            pcall.with_user(self.user).action_open_record()
        self.assertIs(type(cm.exception), UserError)
