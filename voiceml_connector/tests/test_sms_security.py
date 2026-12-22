import base64
from unittest.mock import patch

import httpx

from odoo.exceptions import AccessError, UserError
from odoo.service.model import call_kw
from odoo.tests import Command, new_test_user, tagged

from odoo.addons.sms.tools.sms_api import SmsApi

from .common import ACCOUNT_SID, API_KEY, PROVIDER, VoiceMLCase, json_response, sid

CUSTOMER_NUMBER = "+15005559150"
AUTH_B_SID = "AC" + "c" * 32
AUTH_B_KEY = "company-b-key"


def basic_auth(account_sid, key):
    return "Basic " + base64.b64encode(f"{account_sid}:{key}".encode()).decode()


AUTH_A = basic_auth(ACCOUNT_SID, API_KEY)
AUTH_B = basic_auth(AUTH_B_SID, AUTH_B_KEY)


def message_response(form, number=1, account_sid=ACCOUNT_SID):
    media = form.get_list("MediaUrl") if hasattr(form, "get_list") else []
    return json_response(
        {
            "sid": sid("SM", 90000 + number),
            "account_sid": account_sid,
            "api_version": "2010-04-01",
            "to": form["To"],
            "from": form["From"],
            "body": form.get("Body") or "",
            "status": "queued",
            "num_segments": "1",
            "num_media": str(len(media)),
            "direction": "outbound-api",
            "date_created": "Fri, 11 Dec 2026 11:00:00 +0000",
            "date_updated": "Fri, 11 Dec 2026 11:00:00 +0000",
            "uri": (
                f"/2010-04-01/Accounts/{account_sid}/"
                f"Messages/{sid('SM', 90000 + number)}.json"
            ),
        },
        201,
    )


@tagged("post_install", "-at_install")
class TestSmsCompanyContextSecurity(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({"voiceml_sms": False})
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.line_a = Number.create(
            {
                "phone": "+15005559001",
                "sid": sid("PN", 9001),
                "company_id": cls.company.id,
            }
        )
        cls.line_a2 = Number.create(
            {
                "phone": "+15005559002",
                "sid": sid("PN", 9002),
                "company_id": cls.company.id,
            }
        )
        (cls.line_a | cls.line_a2).write(
            {
                "voiceml_sms_capable": True,
                "voiceml_mms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
        cls.company_b = cls.env["res.company"].create(
            {
                "name": "Security Company B",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": AUTH_B_SID,
                "voiceml_api_key": AUTH_B_KEY,
                "voiceml_sms": True,
            }
        )
        cls.line_b = Number.create(
            {
                "phone": "+15005559003",
                "sid": sid("PN", 9003),
                "company_id": cls.company_b.id,
            }
        )
        cls.line_b.write(
            {
                "voiceml_sms_capable": True,
                "voiceml_mms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
        cls.company.write({"voiceml_sms": True, "voiceml_sms_number_id": cls.line_a.id})
        cls.company_b.voiceml_sms_number_id = cls.line_b
        cls.partner_a = cls.env["res.partner"].create(
            {
                "name": "Security Customer A",
                "phone": "+15005559101",
                "company_id": cls.company.id,
            }
        )
        cls.user_a = new_test_user(
            cls.env,
            "vml_sec_user_a",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
            company_id=cls.company.id,
            company_ids=[Command.set([cls.company.id])],
        )

    def setUp(self):
        super().setUp()
        self.company.voiceml_sms = True

    def capture_voiceml(self):
        items = []

        def handler(request):
            query = httpx.QueryParams(request.content.decode())
            items.append({"auth": request.headers.get("Authorization"), "query": query})
            return message_response(
                query,
                len(items),
                account_sid=self.company_b.voiceml_account_sid,
            )

        return items, handler

    def test_forged_company_context_numbers_mode_sms_disabled(self):
        self.company.voiceml_sms = False
        forged_context = {
            "allowed_company_ids": [self.company.id],
            "voiceml_company_id": self.company_b.id,
            "default_voiceml_number_id": self.line_b.id,
            "voiceml_defer_mms": True,
        }
        Composer = (
            self.env["sms.composer"]
            .with_user(self.user_a)
            .with_context(**forged_context)
        )
        composer = Composer.create(
            {
                "composition_mode": "numbers",
                "numbers": CUSTOMER_NUMBER,
                "body": "forged-numbers-disabled",
            }
        )
        items, handler = self.capture_voiceml()
        with (
            self.mock_api(handler),
            patch.object(SmsApi, "_send_sms_batch", autospec=True) as iap,
        ):
            iap.side_effect = lambda api, messages, **kw: [
                {"uuid": number["uuid"], "state": "success"}
                for message in messages
                for number in message["numbers"]
            ]
            call_kw(
                composer,
                "action_send_sms",
                [composer.ids],
                {"context": forged_context},
            )
        rows = (
            self.env["sms.sms"]
            .sudo()
            .search([("body", "=", "forged-numbers-disabled")])
        )
        self.assertTrue(rows)
        self.assertTrue(all(row.voiceml_company_id == self.company for row in rows))
        self.assertFalse(items, "VoiceML API is not used when A has VoiceML SMS off")
        self.assertTrue(iap.called, "text goes through the non-VoiceML API")

    def test_forged_company_context_comment_mode_via_rpc_action(self):
        shared_partner = self.env["res.partner"].create(
            {
                "name": "Shared Customer",
                "phone": "+15005559102",
                "company_id": False,
            }
        )
        composer = (
            self.env["sms.composer"]
            .with_user(self.user_a)
            .with_context(
                active_model="res.partner",
                active_id=shared_partner.id,
                allowed_company_ids=[self.company.id],
            )
            .create({"body": "Forged comment via RPC"})
        )
        self.assertFalse(composer.voiceml_number_id)
        items, handler = self.capture_voiceml()
        with self.mock_api(handler):
            call_kw(
                composer,
                "action_send_sms",
                [composer.ids],
                {
                    "context": {
                        "voiceml_company_id": self.company_b.id,
                        "default_voiceml_number_id": self.line_b.id,
                    }
                },
            )
        self.assertEqual(len(items), 1, "one message sent")
        item = items[0]
        self.assertEqual(item["auth"], AUTH_A)
        self.assertEqual(item["query"]["From"], self.line_a.phone)
        self.assertNotEqual(item["query"]["From"], self.line_b.phone)
        rows = (
            self.env["sms.sms"].sudo().search([("body", "=", "Forged comment via RPC")])
        )
        self.assertTrue(rows)
        self.assertTrue(all(row.voiceml_company_id == self.company for row in rows))

    def test_forged_company_context_mass_now_uses_record_company(self):
        Composer = (
            self.env["sms.composer"]
            .with_user(self.user_a)
            .with_context(
                active_model="res.partner",
                active_ids=[self.partner_a.id],
                allowed_company_ids=[self.company.id],
                voiceml_company_id=self.company_b.id,
            )
        )
        composer = Composer.create(
            {
                "composition_mode": "mass",
                "res_model": "res.partner",
                "res_ids": str([self.partner_a.id]),
                "mass_keep_log": False,
                "mass_force_send": True,
                "body": "Forged mass body",
            }
        )
        items, handler = self.capture_voiceml()
        with self.mock_api(handler):
            call_kw(
                composer,
                "action_send_sms_mass_now",
                [composer.ids],
                {"context": {"voiceml_company_id": self.company_b.id}},
            )
        self.assertTrue(items)
        for item in items:
            self.assertEqual(item["auth"], AUTH_A)
            self.assertEqual(item["query"]["From"], self.line_a.phone)
        rows = self.env["sms.sms"].sudo().search([("body", "=", "Forged mass body")])
        self.assertTrue(rows)
        self.assertTrue(all(row.voiceml_company_id == self.company for row in rows))

    def test_forged_allowed_company_ids_rejected_before_sudo(self):
        composer = (
            self.env["sms.composer"]
            .with_user(self.user_a)
            .with_context(active_model="res.partner", active_id=self.partner_a.id)
            .create({"body": "Forged allowed companies"})
        )
        items, handler = self.capture_voiceml()
        with self.mock_api(handler):
            with self.assertRaises(AccessError), self.cr.savepoint():
                call_kw(
                    composer,
                    "action_send_sms",
                    [composer.ids],
                    {
                        "context": {
                            "allowed_company_ids": [self.company_b.id],
                            "voiceml_company_id": self.company_b.id,
                        }
                    },
                )
        self.assertFalse(items)
        self.assertFalse(
            self.env["sms.sms"]
            .sudo()
            .search([("body", "=", "Forged allowed companies")])
        )

    def test_direct_create_and_message_post_reject_foreign_company(self):
        with self.assertRaisesRegex(UserError, "Unknown company"), self.cr.savepoint():
            self.env["sms.sms"].with_user(self.user_a).with_context(
                voiceml_company_id=self.company_b.id
            ).sudo().create({"body": "direct-sudo-forged", "number": CUSTOMER_NUMBER})
        with self.assertRaisesRegex(UserError, "Unknown company"), self.cr.savepoint():
            self.env["sms.sms"].with_user(self.user_a).with_context(
                voiceml_company_id=str(self.company.id)
            ).sudo().create({"body": "bad-type-company", "number": CUSTOMER_NUMBER})
        shared = self.env["res.partner"].create(
            {
                "name": "Post Target",
                "phone": "+15005559103",
                "company_id": False,
            }
        )
        with self.assertRaisesRegex(UserError, "Unknown company"), self.cr.savepoint():
            shared.with_user(self.user_a).with_context(
                allowed_company_ids=[self.company.id],
                voiceml_company_id=self.company_b.id,
            ).message_post(
                body="post-context-forged",
                message_type="sms",
                partner_ids=[],
                sms_numbers=[CUSTOMER_NUMBER],
            )
        with self.assertRaisesRegex(UserError, "Unknown company"), self.cr.savepoint():
            shared.with_user(self.user_a).with_context(
                allowed_company_ids=[self.company.id]
            ).message_post(
                body="post-record-company-forged",
                message_type="sms",
                record_company_id=self.company_b.id,
                partner_ids=[],
                sms_numbers=[CUSTOMER_NUMBER],
            )
        for body in (
            "direct-sudo-forged",
            "bad-type-company",
            "post-context-forged",
            "post-record-company-forged",
        ):
            self.assertFalse(
                self.env["sms.sms"].sudo().search_count([("body", "=", body)]),
                f"{body} must not persist any sms.sms row",
            )

    def test_legitimate_company_a_and_multi_company_sends_work(self):
        composer = (
            self.env["sms.composer"]
            .with_user(self.user_a)
            .with_context(active_model="res.partner", active_id=self.partner_a.id)
            .create({"body": "Legitimate A text", "voiceml_number_id": self.line_a2.id})
        )
        items, handler = self.capture_voiceml()
        with self.mock_api(handler):
            composer.action_send_sms()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["auth"], AUTH_A)
        self.assertEqual(items[0]["query"]["From"], self.line_a2.phone)
        self.assertEqual(items[0]["query"]["To"], "+15005559101")
        row = (
            self.env["sms.sms"]
            .sudo()
            .search([("body", "=", "Legitimate A text")], limit=1)
        )
        self.assertEqual(row.voiceml_company_id, self.company)

        multi = new_test_user(
            self.env,
            "vml_sec_multi",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
            company_id=self.company.id,
            company_ids=[Command.set([self.company.id, self.company_b.id])],
        )
        far_partner = self.env["res.partner"].create(
            {
                "name": "Company B Customer",
                "phone": "+15005559104",
                "company_id": self.company_b.id,
            }
        )
        multi_composer = (
            self.env["sms.composer"]
            .with_user(multi)
            .with_context(
                active_model="res.partner",
                active_id=far_partner.id,
                allowed_company_ids=[self.company_b.id],
            )
            .create({"body": "Legitimate B text"})
        )
        items_b, handler_b = self.capture_voiceml()
        with self.mock_api(handler_b):
            multi_composer.action_send_sms()
        self.assertEqual(len(items_b), 1)
        self.assertEqual(items_b[0]["auth"], AUTH_B)
        self.assertEqual(items_b[0]["query"]["From"], self.line_b.phone)
        row_b = (
            self.env["sms.sms"]
            .sudo()
            .search([("body", "=", "Legitimate B text")], limit=1)
        )
        self.assertEqual(row_b.voiceml_company_id, self.company_b)
