from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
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
# What the lead's chatter says of a call, and what it must leave on the call.
NOTE = "A call was logged"
DETAILS = ("Inbound", "Outbound", "completed", "42")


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

    def _notes(self, lead):
        return lead.message_ids.filtered(lambda msg: NOTE in (msg.body or ""))

    def _bodies_read_by(self, reader, lead, company=None):
        """The lead's chatter as ``reader`` reads it, under their own rights."""
        messages = (
            self.env["mail.message"]
            .with_user(reader)
            .with_context(allowed_company_ids=(company or self.company).ids)
            .search([("model", "=", "crm.lead"), ("res_id", "=", lead.id)])
        )
        return [str(values["body"] or "") for values in messages.read(["body"])]

    def assertNoCallDetails(self, bodies, *names):
        for body in bodies:
            for detail in (*DETAILS, *names):
                self.assertNotIn(detail, body)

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
        self.assertFalse(self._notes(first))
        self.assertEqual(len(self._notes(second)), 1)

    def test_a_number_is_read_in_the_country_of_its_lead(self):
        self.company.country_id = self.env.ref("base.fr")
        # as an import or the website form leaves it: no onchange formatting
        lead = self._lead(
            "Belgian", phone="0470 12 34 56", country_id=self.env.ref("base.be").id
        )
        self.assertEqual(lead.phone_sanitized, "+32470123456")
        for n, origin in ((3, ["crm.lead", lead.id]), (4, lead.id)):
            call = self._click(n, "0470 12 34 56", origin)
            self.assertEqual(call.to_number, "+32470123456", origin)
            self.assertEqual(call.record_res_id, lead.id, origin)
        users = self.env["res.users"].with_user(self.user)
        self.assertEqual(
            users.voiceml_dial_number("0470 12 34 56", ["crm.lead", lead.id]),
            "+32470123456",
        )
        # with no record, the company's country, as before
        self.assertEqual(users.voiceml_dial_number("0470 12 34 56"), "+33470123456")

    def test_a_call_from_a_contact_is_that_contacts(self):
        Partner = self.env["res.partner"]
        switchboard = Partner.create({"name": "Acme", "phone": CUSTOMER})
        person = Partner.create({"name": "Ada", "phone": CUSTOMER})
        call = self._click(5, CUSTOMER, ["res.partner", person.id])
        self.assertEqual(call.partner_id, person)
        self.assertFalse(call.record_model_id, "a contact is the call's contact")
        # without a record, the oldest contact with the number, as before
        self.assertEqual(self._click(6, CUSTOMER).partner_id, switchboard)
        # a contact whose number it is not is not taken for it
        other = Partner.create({"name": "Bea", "phone": "+15005550111"})
        call = self._click(7, CUSTOMER, ["res.partner", other.id])
        self.assertEqual(call.partner_id, switchboard)

    def test_a_record_the_user_cannot_read_names_nothing(self):
        far = self.env["res.company"].create({"name": "Far"})
        lead = self.Lead.create(
            {
                "name": "Far lead",
                "type": "lead",
                "company_id": far.id,
                "phone": CUSTOMER,
            }
        )
        call = self._click(9, CUSTOMER, ["crm.lead", lead.id])
        self.assertFalse(call.record_model_id)
        # a lead of this company that record rules hide from the salesman
        other = new_test_user(
            self.env, "vml_call_link_other", groups="sales_team.group_sale_salesman"
        )
        hidden = self._lead(
            "Hidden",
            phone="0470 12 34 56",
            country_id=self.env.ref("base.be").id,
            user_id=other.id,
        )
        self.assertIsNone(
            self.Call._voiceml_origin_record(["crm.lead", hidden.id], self.user)
        )
        self.company.country_id = self.env.ref("base.fr")
        users = self.env["res.users"].with_user(self.user)
        self.assertEqual(
            users.voiceml_dial_number("0470 12 34 56", ["crm.lead", hidden.id]),
            "+33470123456",
            "a record the user cannot read says nothing, its country included",
        )
        for origin in (
            ["res.users", self.user.id],
            ["crm.lead", "1"],
            ["crm.lead", 1.0],
            ["crm.lead", 0],
            ["crm.lead", -1],
            ["crm.lead", True],
            ("crm.lead", lead.id, 1),
            [["crm.lead", lead.id]],
            [1, 2],
            True,
            1.5,
        ):
            self.assertIsNone(
                self.Call._voiceml_origin_record(origin, self.user), origin
            )

    def test_a_browser_call_from_a_contact_is_that_contacts(self):
        self.company.write(
            {
                "voiceml_phone_enabled": True,
                "voiceml_signing_key_sid": "SK" + "2" * 32,
                "voiceml_signing_key_secret": "test-signing-secret",
                "voiceml_phone_app_sid": "AP" + "3" * 32,
            }
        )
        Partner = self.env["res.partner"]
        Partner.create({"name": "Acme", "phone": CUSTOMER})
        person = Partner.create({"name": "Ada", "phone": CUSTOMER})
        ticket = self.Call.with_user(self.user).action_browser_call(
            CUSTOMER_FORMATTED, ["res.partner", person.id]
        )["ticket"]
        phone = self.env["voiceml.phone.call"].sudo().search([("ticket", "=", ticket)])
        self.assertEqual(phone.record_model_id.model, "res.partner")
        env = self.company._voiceml_technical_env("user_voiceml_webhook")
        call = phone.with_env(env)._log(
            env, sid("CA", 90020), {"From": CALLER_ID, "To": CUSTOMER}
        )
        self.assertEqual(call.partner_id, person)
        self.assertFalse(call.record_model_id)

    def test_a_merge_across_companies_leaves_the_other_companys_calls(self):
        far = self.env["res.company"].create({"name": "Far"})
        kept = self._lead("Kept")
        near = self._lead("Near")
        away = self.Lead.create(
            {
                "name": "Far lead",
                "type": "lead",
                "company_id": far.id,
                "phone": CUSTOMER,
            }
        )
        near_call = self._call(
            10, record_model_id=self.lead_model_id, record_res_id=near.id
        )
        far_call = self._call(
            11,
            company_id=far.id,
            record_model_id=self.lead_model_id,
            record_res_id=away.id,
        )
        kept._merge_dependences(near | away)
        self.assertEqual(near_call.record_res_id, kept.id)
        self.assertFalse(far_call.record_model_id)
        self.assertFalse(far_call.record_res_id)

    def test_fallback_without_lead_id_leaves_duplicates_unlinked(self):
        first = self._lead("First duplicate")
        second = self._lead("Second duplicate")

        call = self._click(2, CUSTOMER, False)
        self.assertFalse(call.record_model_id)
        self.assertFalse(call.record_res_id)

        self._finish(call)
        self.assertFalse(call.record_model_id)
        self.assertFalse(call.record_res_id)
        self.assertFalse(self._notes(first))
        self.assertFalse(self._notes(second))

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
        self.assertFalse(self._notes(lead))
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
        self.assertEqual(len(self._notes(lead)), 1)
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

    def test_lead_note_has_no_details_for_readers_who_cannot_read_the_call(self):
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
            (other_assigned, other_sales, self.company),
            (unassigned, other_sales, self.company),
            (shared_companyless, company_b_reader, other_company),
        ]
        for idx, (lead, reader, reader_company) in enumerate(lead_reader_checks):
            call = self._call(
                20 + idx,
                from_number=lead.phone_sanitized,
                user_id=self.user.id,
                status="in-progress",
                record_model_id=self.lead_model_id,
                record_res_id=lead.id,
            )
            call_for_reader = call.with_user(reader).with_context(
                allowed_company_ids=reader_company.ids
            )
            lead_for_reader = lead.with_user(reader).with_context(
                allowed_company_ids=reader_company.ids
            )
            self.assertTrue(lead_for_reader.has_access("read"))
            self.assertFalse(call_for_reader.has_access("read"))
            notes_before = len(lead.message_ids)

            self._finish(call)

            self.assertEqual(call.record_res_id, lead.id, "link itself is kept")
            self.assertEqual(len(lead.message_ids), notes_before + 1, lead.name)
            bodies = self._bodies_read_by(reader, lead, reader_company)
            self.assertEqual(len([body for body in bodies if NOTE in body]), 1)
            self.assertNoCallDetails(bodies, self.user.name)

        # The automatic number-matching branch says no more.
        auto_call = self._call(
            29,
            from_number=other_assigned.phone_sanitized,
            user_id=self.user.id,
        )
        self._finish(auto_call)
        self.assertEqual(auto_call.record_res_id, other_assigned.id)
        bodies = self._bodies_read_by(other_sales, other_assigned)
        self.assertEqual(len([body for body in bodies if NOTE in body]), 2)
        self.assertNoCallDetails(bodies, self.user.name)

    def test_all_leads_reader_without_voiceml_access_sees_no_call_details(self):
        """The assignee may read the call; another reader of the lead may not."""
        manager = new_test_user(
            self.env,
            "vml_all_leads_manager",
            groups="sales_team.group_sale_salesman_all_leads",
        )
        self.assertFalse(manager.has_group("voiceml_connector.group_voiceml_user"))
        phone = "+16313530730"
        lead = self._lead("Managed lead", phone=phone)
        call = self._call(
            50, from_number=phone, user_id=self.user.id, status="in-progress"
        )
        self._finish(call)
        self.assertEqual(call.record_res_id, lead.id)
        self.assertTrue(call.with_user(self.user).has_access("read"))
        self.assertTrue(lead.with_user(manager).has_access("read"))
        self.assertFalse(call.with_user(manager).has_access("read"))

        bodies = self._bodies_read_by(manager, lead)
        self.assertNoCallDetails(bodies, self.user.name)
        self.assertEqual(
            len([body for body in bodies if NOTE in body]),
            1,
            "the reader sees that a call was logged",
        )
        with self.assertRaises(AccessError):
            lead.with_user(manager).action_voiceml_calls()

        # The details stay one click away for those who may read the call.
        seller = lead.with_user(self.user)
        self.assertEqual(seller.voiceml_call_count, 1)
        found = self.Call.with_user(self.user).search(
            seller.action_voiceml_calls()["domain"]
        )
        self.assertEqual(found, call)
        self.assertEqual((found.status, found.duration), ("completed", 42))

    def test_call_participant_reaches_the_call_from_the_lead(self):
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
        bodies = self._bodies_read_by(member, lead)
        self.assertEqual(len([body for body in bodies if NOTE in body]), 1)
        self.assertNoCallDetails(bodies, self.user.name)
        for_member = lead.with_user(member)
        self.assertEqual(for_member.voiceml_call_count, 1)
        self.assertEqual(
            self.Call.with_user(member).search(
                for_member.action_voiceml_calls()["domain"]
            ),
            call,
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
        # removed outside the ORM, so the lead's own clean-up did not run
        self.env.cr.execute("DELETE FROM crm_lead WHERE id = %s", [lead.id])
        self.env.invalidate_all()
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
        self.assertFalse(self._notes(other))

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
        # removed outside the ORM, so the lead's own clean-up did not run
        self.env.cr.execute("DELETE FROM crm_lead WHERE id = %s", [old_id])
        self.env.invalidate_all()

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
