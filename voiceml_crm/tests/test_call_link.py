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

    def test_fallback_click_to_call_without_lead_id_leaves_ambiguous_leads_unlinked(self):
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
