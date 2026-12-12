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
