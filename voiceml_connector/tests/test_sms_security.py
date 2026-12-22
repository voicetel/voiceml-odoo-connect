import base64
from datetime import timedelta
from unittest.mock import patch

import httpx
from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError
from odoo.service.model import call_kw
from odoo.tests import Command, new_test_user, tagged

from odoo.addons.sms.tools.sms_api import SmsApi

from ..models.res_company import MMS_MEDIA_TTL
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


@tagged("post_install", "-at_install")
class TestSmsMediaContextSecurity(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.line_a = Number.create(
            {
                "phone": "+15005559201",
                "sid": sid("PN", 9101),
                "company_id": cls.company.id,
            }
        )
        cls.line_a.write(
            {
                "voiceml_sms_capable": True,
                "voiceml_mms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
        cls.company.write({"voiceml_sms": True, "voiceml_sms_number_id": cls.line_a.id})
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "MMS Security Customer",
                "phone": "+15005559250",
                "company_id": cls.company.id,
            }
        )
        cls.user = new_test_user(
            cls.env,
            "vml_media_sec_user",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
            company_id=cls.company.id,
            company_ids=[Command.set([cls.company.id])],
        )
        cls.private_call = cls.env["voiceml.call"].create(
            {
                "sid": sid("CA", 9101),
                "company_id": cls.company.id,
                "direction": "inbound",
                "user_id": cls.env.user.id,
            }
        )
        cls.secret_on_call = cls._make_file(
            "secret-call.jpg",
            b"SECRET-CALL-BYTES",
            "image/jpeg",
            res_model="voiceml.call",
            res_id=cls.private_call.id,
            company_id=cls.company.id,
        )
        cls.orphan_secret = cls._make_file(
            "orphan.jpg",
            b"SECRET-ORPHAN-BYTES",
            "image/jpeg",
            company_id=cls.company.id,
        )

    @classmethod
    def _make_file(cls, name, content, mimetype, **extra):
        vals = {"name": name, "mimetype": mimetype, "type": "binary"}
        vals.update(extra)
        if "datas" in cls.env["ir.attachment"]._fields:
            vals["datas"] = base64.b64encode(content)
        else:
            vals["raw"] = content
        return cls.env["ir.attachment"].create(vals)

    def att_bytes(self, attachment):
        raw = attachment.raw
        return raw if isinstance(raw, bytes) else (raw.content if raw else b"")

    def capture_media_posts(self):
        items = []

        def handler(request):
            query = httpx.QueryParams(request.content.decode())
            items.append(query)
            return message_response(query, len(items))

        return items, handler

    def spy_snapshots(self):
        Attachment = type(self.env["ir.attachment"])
        orig_create = Attachment.create
        calls = []

        def spy_create(model_self, vals_list):
            items = vals_list if isinstance(vals_list, list) else [vals_list]
            for vals in items:
                if isinstance(vals, dict) and vals.get("res_model") == "sms.sms":
                    calls.append(vals)
            return orig_create(model_self, vals_list)

        return calls, patch.object(Attachment, "create", spy_create)

    def assert_unreadable_preconditions(self):
        Attachment = self.env["ir.attachment"]
        for secret in (self.secret_on_call, self.orphan_secret):
            self.assertFalse(
                Attachment.with_user(self.user).browse(secret.id).has_access("read"),
                f"{secret.name} must not be readable by the test user",
            )

    def test_unreadable_composer_field_rejected(self):
        self.assert_unreadable_preconditions()
        snapshot_calls, spy = self.spy_snapshots()
        items, handler = self.capture_media_posts()
        Composer = (
            self.env["sms.composer"]
            .with_user(self.user)
            .with_context(active_model="res.partner", active_id=self.partner.id)
        )
        with self.mock_api(handler), spy:
            with self.assertRaises(AccessError), self.cr.savepoint():
                Composer.create(
                    {
                        "body": "Unreadable field",
                        "voiceml_attachment_ids": [
                            Command.set([self.secret_on_call.id])
                        ],
                    }
                )
        self.assertFalse(items)
        self.assertEqual(snapshot_calls, [])
        self.assertFalse(
            self.env["sms.sms"].sudo().search_count([("body", "=", "Unreadable field")])
        )

    def test_composer_forged_media_context_stripped(self):
        self.assert_unreadable_preconditions()
        composer = (
            self.env["sms.composer"]
            .with_user(self.user)
            .with_context(active_model="res.partner", active_id=self.partner.id)
            .create({"body": "Composer plain body"})
        )
        self.assertFalse(composer.voiceml_attachment_ids)
        snapshot_calls, spy = self.spy_snapshots()
        items, handler = self.capture_media_posts()
        with self.mock_api(handler), spy:
            call_kw(
                composer,
                "action_send_sms",
                [composer.ids],
                {
                    "context": {
                        "voiceml_attachment_ids": [self.secret_on_call.id],
                        "voiceml_defer_mms": True,
                        "voiceml_company_id": self.company.id,
                    }
                },
            )
        self.assertEqual(len(items), 1, "plain text is sent synchronously")
        self.assertFalse(items[0].get_list("MediaUrl"))
        self.assertEqual(items[0]["To"], "+15005559250")
        self.assertEqual(snapshot_calls, [])
        row = (
            self.env["sms.sms"]
            .sudo()
            .search([("body", "=", "Composer plain body")], limit=1)
        )
        self.assertTrue(row)
        self.assertFalse(row.voiceml_attachment_ids)

    def test_direct_sudo_create_and_message_post_reject_forged_media(self):
        self.assert_unreadable_preconditions()
        snapshot_calls, spy = self.spy_snapshots()
        items, handler = self.capture_media_posts()
        for secret in (self.secret_on_call, self.orphan_secret):
            with self.mock_api(handler), spy:
                with (
                    self.assertRaisesRegex(UserError, "may not attach"),
                    self.cr.savepoint(),
                ):
                    self.env["sms.sms"].with_user(self.user).with_context(
                        voiceml_attachment_ids=[secret.id],
                        voiceml_defer_mms=True,
                    ).sudo().create(
                        {
                            "body": f"direct-forged-{secret.id}",
                            "number": CUSTOMER_NUMBER,
                        }
                    )
            self.assertFalse(
                self.env["sms.sms"]
                .sudo()
                .search_count([("body", "=", f"direct-forged-{secret.id}")])
            )
        # Bypassing both composer and panel via public message_post still fails.
        with self.mock_api(handler), spy:
            with (
                self.assertRaisesRegex(UserError, "may not attach"),
                self.cr.savepoint(),
            ):
                self.partner.with_user(self.user).with_context(
                    voiceml_attachment_ids=[self.secret_on_call.id],
                    voiceml_defer_mms=True,
                ).message_post(
                    body="message-post-forged-media",
                    message_type="sms",
                    partner_ids=[],
                    sms_numbers=[CUSTOMER_NUMBER],
                )
        # Invalid shape of forged ids context is refused as well.
        with self.assertRaisesRegex(UserError, "may not attach"), self.cr.savepoint():
            self.env["sms.sms"].with_user(self.user).with_context(
                voiceml_attachment_ids=str(self.orphan_secret.id)
            ).sudo().create({"body": "bad-ids-type", "number": CUSTOMER_NUMBER})
        self.assertFalse(items)
        self.assertEqual(snapshot_calls, [])
        self.assertFalse(
            self.env["sms.sms"]
            .sudo()
            .search_count([("body", "=", "message-post-forged-media")])
        )

    def test_panel_forged_media_and_defer_context_ignored_or_rejected(self):
        self.assert_unreadable_preconditions()
        snapshot_calls, spy = self.spy_snapshots()
        items, handler = self.capture_media_posts()
        Users = self.env["res.users"].with_user(self.user)
        with self.mock_api(handler), spy:
            Users.with_context(
                voiceml_attachment_ids=[self.secret_on_call.id],
                voiceml_defer_mms=True,
            ).voiceml_phone_text(CUSTOMER_NUMBER, "Panel plain text")
        # Plain text went out at once with no media and no snapshot copies.
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0].get_list("MediaUrl"))
        self.assertEqual(items[0]["Body"], "Panel plain text")
        self.assertEqual(snapshot_calls, [])

        # Existing attachment id supplied as panel upload argument is checked.
        items.clear()
        with self.mock_api(handler), spy:
            with (
                self.assertRaisesRegex(UserError, "may not attach"),
                self.cr.savepoint(),
            ):
                Users.voiceml_phone_text(
                    CUSTOMER_NUMBER, "Try secret", [self.orphan_secret.id]
                )
        self.assertFalse(items)
        self.assertEqual(snapshot_calls, [])

    def test_defer_mms_does_not_defer_non_snapshot_media(self):
        attachment = self._make_file(
            "linked.jpg",
            b"linked-image",
            "image/jpeg",
            res_model="res.partner",
            res_id=self.partner.id,
            company_id=self.company.id,
        )
        row = (
            self.env["sms.sms"]
            .sudo()
            .create(
                {"body": "Defer check", "number": CUSTOMER_NUMBER, "state": "outgoing"}
            )
        )
        row.write(
            {
                "voiceml_number_id": self.line_a.id,
                "voiceml_company_id": self.company.id,
                "voiceml_attachment_ids": [Command.set([attachment.id])],
            }
        )
        items, handler = self.capture_media_posts()
        with self.mock_api(handler):
            row.with_context(voiceml_defer_mms=True).send()
        self.assertEqual(len(items), 1, "non-snapshot media is not deferred")

    def test_legitimate_mms_composer_and_panel_still_work(self):
        own = (
            self.env["ir.attachment"]
            .with_user(self.user)
            .create(self._own_file_vals("mine.jpg", b"user-image", "image/jpeg"))
        )
        self.assertTrue(
            self.env["ir.attachment"]
            .with_user(self.user)
            .browse(own.id)
            .has_access("read")
        )
        composer = (
            self.env["sms.composer"]
            .with_user(self.user)
            .with_context(active_model="res.partner", active_id=self.partner.id)
            .create(
                {
                    "body": "Legit MMS composer",
                    "voiceml_attachment_ids": [Command.set([own.id])],
                }
            )
        )
        items, handler = self.capture_media_posts()
        with self.mock_api(handler):
            composer.action_send_sms()
        self.assertFalse(items, "composer MMS waits for commit")
        sms = (
            self.env["sms.sms"]
            .sudo()
            .search([("body", "=", "Legit MMS composer")], limit=1)
        )
        self.assertTrue(sms)
        self.assertEqual(sms.state, "outgoing")
        self.assertEqual(sms.voiceml_company_id, self.company)
        self.assertEqual(len(sms.voiceml_attachment_ids), 1)
        self.assertEqual(self.att_bytes(sms.voiceml_attachment_ids), b"user-image")

        items, handler = self.capture_media_posts()
        with self.mock_api(handler):
            sms.send()
        self.assertEqual(len(items), 1)
        self.assertEqual(len(items[0].get_list("MediaUrl")), 1)
        self.assertEqual(items[0]["From"], self.line_a.phone)

        # Panel upload and panel existing-attachment send both queue valid MMS.
        data = base64.b64encode(b"panel-upload").decode()
        Users = self.env["res.users"].with_user(self.user)
        with self.mock_api(handler):
            Users.voiceml_phone_text(
                CUSTOMER_NUMBER,
                "",
                [{"name": "up.jpg", "mimetype": "image/jpeg", "data": data}],
            )
            Users.voiceml_phone_text(CUSTOMER_NUMBER, "", [own.id])
        queued = (
            self.env["sms.sms"]
            .sudo()
            .search(
                [("state", "=", "outgoing"), ("voiceml_attachment_ids", "!=", False)]
            )
        )
        self.assertGreaterEqual(len(queued), 2)
        raw_contents = [
            [self.att_bytes(att) for att in row.voiceml_attachment_ids]
            for row in queued
        ]
        self.assertIn([b"panel-upload"], raw_contents)

    def queued_snapshot(self):
        """The snapshot of a picture message the test user queued."""
        data = base64.b64encode(b"snapshot-bytes").decode()
        _items, handler = self.capture_media_posts()
        with self.mock_api(handler):
            self.env["res.users"].with_user(self.user).voiceml_phone_text(
                CUSTOMER_NUMBER,
                "",
                [{"name": "snap.jpg", "mimetype": "image/jpeg", "data": data}],
            )
        sms = (
            self.env["sms.sms"]
            .sudo()
            .search([("voiceml_attachment_ids", "!=", False)], order="id desc", limit=1)
        )
        snapshot = sms.voiceml_attachment_ids
        self.assertEqual(len(snapshot), 1)
        self.assertEqual(snapshot.create_uid, self.user, "sudo() keeps the sender")
        return sms, snapshot

    def assert_snapshot_refuses(self, snapshot):
        """The sender may neither change nor delete what the provider fetches."""
        self.assertFalse(snapshot.has_access("write"))
        self.assertFalse(snapshot.has_access("unlink"))
        changes = [
            {"raw": b"forged-bytes"},
            {"mimetype": "image/png"},
            {"name": "forged.png"},
            {"voiceml_sms_uuid": False},
            {"voiceml_detached_at": False},
        ]
        if "datas" in snapshot._fields:
            changes.append({"datas": base64.b64encode(b"forged-bytes")})
        for vals in changes:
            with self.assertRaises(AccessError), self.cr.savepoint():
                snapshot.write(vals)
        with self.assertRaises(AccessError), self.cr.savepoint():
            snapshot.unlink()
        self.env.invalidate_all()
        intact = snapshot.sudo()
        self.assertTrue(intact.exists())
        self.assertEqual(
            (self.att_bytes(intact), intact.mimetype, intact.name),
            (b"snapshot-bytes", "image/jpeg", "snap.jpg"),
        )

    def test_sender_cannot_alter_or_delete_snapshot(self):
        sms, snapshot = self.queued_snapshot()
        mine = snapshot.with_user(self.user)
        self.assert_snapshot_refuses(mine)
        # once the message is deleted its media is still fetched for an hour
        sms.unlink()
        self.env.invalidate_all()
        self.assertEqual((snapshot.res_model, snapshot.res_id), (False, 0))
        self.assert_snapshot_refuses(mine)
        self.assertTrue(mine.has_access("read"), "reading is as Odoo has it")
        self.assertEqual(self.att_bytes(mine), b"snapshot-bytes")

    def test_sender_cannot_mark_a_file_as_snapshot(self):
        Attachment = self.env["ir.attachment"].with_user(self.user)
        own = Attachment.create(
            self._own_file_vals("mine.jpg", b"user-image", "image/jpeg")
        )
        for vals in (
            {"voiceml_sms_uuid": "0" * 32},
            {"voiceml_detached_at": "2026-01-01 00:00:00"},
        ):
            with self.assertRaises(AccessError), self.cr.savepoint():
                own.write(vals)
            with self.assertRaises(AccessError), self.cr.savepoint():
                Attachment.create(
                    dict(self._own_file_vals("fake.jpg", b"fake", "image/jpeg"), **vals)
                )
            default = {f"default_{name}": value for name, value in vals.items()}
            with self.assertRaises(AccessError), self.cr.savepoint():
                Attachment.with_context(**default).create(
                    self._own_file_vals("fake.jpg", b"fake", "image/jpeg")
                )
        own.write({"name": "renamed.jpg"})
        own.unlink()

    def test_snapshot_detach_and_cleanup_still_work(self):
        sms, snapshot = self.queued_snapshot()
        admin = new_test_user(
            self.env,
            "vml_media_sec_admin",
            groups="base.group_user,base.group_system",
            company_id=self.company.id,
            company_ids=[Command.set([self.company.id])],
        )
        sms.with_user(admin).unlink()
        self.env.invalidate_all()
        self.assertTrue(snapshot.exists())
        self.assertEqual((snapshot.res_model, snapshot.res_id), (False, 0))
        detached = snapshot.voiceml_detached_at
        self.assertTrue(detached)
        # the scheduled action is not held back by the sender's missing rights
        cleanup = (
            self.env["ir.attachment"].with_user(self.user)._voiceml_cleanup_detached_mms
        )
        self.assertEqual(cleanup(), 0)
        with freeze_time(detached + timedelta(seconds=MMS_MEDIA_TTL + 1)):
            self.assertEqual(cleanup(), 1)
        self.assertFalse(snapshot.exists())

    def test_administrator_may_delete_a_snapshot(self):
        sms, snapshot = self.queued_snapshot()
        admin = new_test_user(
            self.env,
            "vml_media_sec_admin",
            groups="base.group_user,base.group_system",
            company_id=self.company.id,
            company_ids=[Command.set([self.company.id])],
        )
        sms.unlink()
        self.env.invalidate_all()
        snapshot.with_user(admin).unlink()
        self.assertFalse(snapshot.exists())

    @classmethod
    def _own_file_vals(cls, name, content, mimetype):
        vals = {
            "name": name,
            "mimetype": mimetype,
            "type": "binary",
            "res_model": "res.partner",
            "res_id": cls.partner.id,
            "company_id": cls.company.id,
        }
        if "datas" in cls.env["ir.attachment"]._fields:
            vals["datas"] = base64.b64encode(content)
        else:
            vals["raw"] = content
        return vals
