from datetime import datetime, timedelta
from unittest.mock import patch

import httpx
from freezegun import freeze_time

from odoo.tests import Form, tagged

from odoo.addons.sms.tools.sms_api import SmsApi

from .common import ACCOUNT_SID, PROVIDER, VoiceMLHttpCase, json_response, sid

CUSTOMER = "+15005550100"
LINE = "+15005550006"


def message_response(form, number=1):
    return json_response(
        {
            "sid": sid("SM", number),
            "account_sid": ACCOUNT_SID,
            "api_version": "2010-04-01",
            "to": form["To"],
            "from": form["From"],
            "body": form["Body"],
            "status": "queued",
            "num_segments": "1",
            "num_media": "0",
            "direction": "outbound-api",
            "date_created": "Fri, 11 Dec 2026 11:00:00 +0000",
            "date_updated": "Fri, 11 Dec 2026 11:00:00 +0000",
            "uri": (
                f"/2010-04-01/Accounts/{ACCOUNT_SID}/Messages/{sid('SM', number)}.json"
            ),
        },
        201,
    )


@tagged("post_install", "-at_install")
class TestSms(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.line = Number.create({"phone": LINE, "sid": sid("PN", 1)})
        cls.other_line = Number.create({"phone": "+15005550007", "sid": sid("PN", 2)})
        cls.company.write({"voiceml_sms": True, "voiceml_sms_number_id": cls.line.id})
        cls.partner = cls.env["res.partner"].create(
            {"name": "Customer", "phone": CUSTOMER}
        )

    def send(self, status=201, code=None, record=None):
        sent = []

        def handler(request):
            sent.append(dict(httpx.QueryParams(request.content.decode())))
            if code:
                return json_response({"code": code, "message": "nope"}, status)
            return message_response(sent[-1], len(sent))

        with self.mock_api(handler):
            (record or self.partner)._message_sms(
                "Hello <b>", partner_ids=self.partner.ids
            )
        return sent

    def notification(self):
        return self.env["mail.notification"].search(
            [
                ("notification_type", "=", "sms"),
                ("res_partner_id", "=", self.partner.id),
            ],
            order="id desc",
            limit=1,
        )

    def test_send(self):
        if "sms_provider" in self.company._fields:  # co-installed sms_twilio
            self.company.sms_provider = "twilio"
        (form,) = self.send()
        self.assertEqual(
            (form["To"], form["From"], form["Body"]), (CUSTOMER, LINE, "Hello <b>")
        )
        uuid = form["StatusCallback"].rsplit("/", 1)[1]
        self.assertEqual(
            form["StatusCallback"],
            f"https://odoo.example.com/voiceml/webhook/sms-status/{uuid}",
        )
        tracker = self.env["sms.tracker"].search([("sms_uuid", "=", uuid)])
        self.assertEqual(tracker.voiceml_sid, sid("SM", 1))
        self.assertEqual(self.notification().notification_status, "pending")

    def test_composer_sender(self):
        composer = (
            self.env["sms.composer"]
            .with_context(active_model="res.partner", active_id=self.partner.id)
            .create({"body": "Hi", "voiceml_number_id": self.other_line.id})
        )
        sent = []
        with self.mock_api(
            lambda r: sent.append(dict(httpx.QueryParams(r.content.decode())))
            or message_response(sent[-1])
        ):
            composer.action_send_sms()
        self.assertEqual(sent[0]["From"], "+15005550007")

    def test_composer_sender_choices(self):
        Number = self.env["voiceml.number"].with_context(voiceml_sync=True)
        far = self.env["res.company"].create({"name": "Far"})
        foreign = Number.create(
            {"phone": "+15005550008", "sid": sid("PN", 3), "company_id": far.id}
        )
        self.other_line.ignored = True
        Composer = self.env["sms.composer"].with_context(
            active_model="res.partner", active_id=self.partner.id
        )
        domain = Composer.fields_get(["voiceml_number_id"])["voiceml_number_id"][
            "domain"
        ]
        self.assertEqual(Number.search(domain), self.line)
        self.assertTrue(Form(Composer).voiceml_sms)
        self.company.voiceml_sms = False
        self.assertFalse(Form(Composer).voiceml_sms, "hidden without VoiceML SMS")
        self.company.voiceml_sms = True
        # a sender that cannot be used is refused, never replaced by the default
        for sender in (self.other_line, foreign):
            composer = Composer.create({"body": "Hi", "voiceml_number_id": sender.id})
            with self.mock_api(lambda r: json_response({}, 500)) as requests:
                composer.action_send_sms()
            self.assertFalse(requests, "nothing is sent")
            notification = self.notification()
            self.assertEqual(notification.notification_status, "exception")
            self.assertIn("Send From", notification.failure_reason)

    def test_reconcile_receipts(self):
        (form,) = self.send()
        uuid = form["StatusCallback"].rsplit("/", 1)[1]
        tracker = self.env["sms.tracker"].search([("sms_uuid", "=", uuid)])
        Tracker = self.env["sms.tracker"]
        status = {"status": "sent"}

        def handler(request):
            self.assertEqual(request.method, "GET")
            self.assertTrue(request.url.path.endswith(f"/Messages/{sid('SM', 1)}.json"))
            return json_response(
                {
                    "sid": sid("SM", 1),
                    "account_sid": ACCOUNT_SID,
                    "api_version": "2010-04-01",
                    "to": CUSTOMER,
                    "from": LINE,
                    "body": "Hello <b>",
                    "num_segments": "1",
                    "num_media": "0",
                    "direction": "outbound-api",
                    "date_created": "Fri, 11 Dec 2026 11:00:00 +0000",
                    "date_updated": "Fri, 11 Dec 2026 11:00:00 +0000",
                    "uri": f"/Messages/{sid('SM', 1)}.json",
                    **status,
                }
            )

        now = datetime.now()
        with self.mock_api(handler) as requests:
            self.assertEqual(Tracker._voiceml_reconcile_receipts(), 0, "too recent")
            with freeze_time(now + timedelta(minutes=5)):
                self.assertEqual(Tracker._voiceml_reconcile_receipts(), 1)
            self.assertEqual(self.notification().notification_status, "pending")
            with freeze_time(now + timedelta(minutes=30)):
                self.assertEqual(
                    Tracker._voiceml_reconcile_receipts(), 0, "asked once an hour"
                )
            self.assertEqual(len(requests), 1)
            status.update(status="undelivered", error_code=30003)
            with freeze_time(now + timedelta(hours=2)):
                self.assertEqual(Tracker._voiceml_reconcile_receipts(), 1)
        notification = self.notification()
        self.assertEqual(
            (notification.notification_status, notification.failure_type),
            ("bounce", "sms_invalid_destination"),
        )
        with self.mock_api(handler) as requests, freeze_time(now + timedelta(hours=4)):
            self.assertEqual(Tracker._voiceml_reconcile_receipts(), 0, "settled")
        self.assertFalse(requests)
        self.assertTrue(tracker.voiceml_checked)

    def test_reconcile_delivered(self):
        (form,) = self.send()

        def handler(request):
            return json_response({"message": "gone", "code": 20404}, 404)

        later = datetime.now() + timedelta(minutes=5)
        with self.mock_api(handler), freeze_time(later):
            self.assertEqual(self.env["sms.tracker"]._voiceml_reconcile_receipts(), 1)
        self.assertEqual(
            self.notification().notification_status,
            "pending",
            "a message the provider cannot find stays as it is",
        )

    def test_send_errors(self):
        self.send(400, 21211)
        self.assertEqual(self.notification().failure_type, "sms_number_format")
        self.send(400, 21610)
        notification = self.notification()
        self.assertEqual(
            (notification.notification_status, notification.failure_type),
            ("exception", "unknown"),
        )
        self.company.voiceml_sms_number_id = False
        self.assertFalse(self.send(), "nothing is sent without a sender")
        self.assertIn("default VoiceML number", self.notification().failure_reason)

    def test_other_companies_use_super(self):
        self.company.voiceml_sms = False
        with patch.object(SmsApi, "_send_sms_batch", autospec=True) as iap:
            iap.side_effect = lambda api, messages, **kw: [
                {"uuid": n["uuid"], "state": "success"}
                for m in messages
                for n in m["numbers"]
            ]
            self.assertEqual(self.send(), [])
        self.assertTrue(iap.called)

    def test_status_requires_matching_company_and_sid(self):
        (form,) = self.send()
        uuid = form["StatusCallback"].rsplit("/", 1)[1]
        path = f"/voiceml/webhook/sms-status/{uuid}"
        far = self.env["res.company"].create(
            {
                "name": "Far",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": "AC" + "f" * 32,
                "voiceml_api_key": "far-key",
            }
        )
        params = {"MessageSid": sid("SM", 1), "MessageStatus": "delivered"}
        self.post(path, {**params, "MessageSid": sid("SM", 2)})
        self.post(
            path, {**params, "AccountSid": far.voiceml_account_sid}, key="far-key"
        )
        self.assertEqual(self.notification().notification_status, "pending")
        self.env["sms.sms"].sudo().search([("uuid", "=", uuid)]).unlink()
        self.post(path, params)
        self.assertEqual(self.notification().notification_status, "sent")

    def test_status_callbacks(self):
        (form,) = self.send()
        uuid = form["StatusCallback"].rsplit("/", 1)[1]
        path = f"/voiceml/webhook/sms-status/{uuid}"
        message_sid = sid("SM", 1)
        self.assertEqual(
            self.post(
                path, {"MessageSid": message_sid, "MessageStatus": "bogus"}
            ).status_code,
            204,
        )
        self.assertEqual(self.notification().notification_status, "pending")
        self.post(path, {"MessageSid": message_sid, "MessageStatus": "delivered"})
        self.assertEqual(self.notification().notification_status, "sent")
        (form,) = self.send()
        uuid = form["StatusCallback"].rsplit("/", 1)[1]
        self.post(
            f"/voiceml/webhook/sms-status/{uuid}",
            {
                "MessageSid": message_sid,
                "MessageStatus": "undelivered",
                "ErrorCode": "30003",
            },
        )
        notification = self.notification()
        self.assertEqual(
            (notification.notification_status, notification.failure_type),
            ("bounce", "sms_invalid_destination"),
        )
        self.assertEqual(
            self.post(
                "/voiceml/webhook/sms-status/nope",
                {"MessageSid": message_sid, "MessageStatus": "delivered"},
            ).status_code,
            204,
        )

    def inbound(self, n=1, sender=CUSTOMER, **params):
        response = self.post(
            "/voiceml/webhook/sms",
            {
                "MessageSid": sid("SM", n),
                "From": sender,
                "To": LINE,
                "Body": "Hi <script>",
                **params,
            },
        )
        self.assertEqual(response.status_code, 200)
        return response

    def test_inbound_on_partner(self):
        self.inbound()
        self.inbound()  # the provider retried: deduplicated
        messages = self.partner.message_ids.filtered(lambda m: m.message_type == "sms")
        self.assertEqual(len(messages), 1)
        self.assertIn("Hi &lt;script&gt;", messages.body)
        self.assertEqual(messages.author_id, self.partner)

    def test_inbound_creates_partner(self):
        self.inbound(
            sender="+15005550123",
            NumMedia="2",
            MediaUrl0="https://media.example.com/a.jpg",
            MediaUrl1="http://x/b",
        )
        partner = self.env["res.partner"].search([("phone", "=", "+15005550123")])
        body = partner.message_ids.filtered(lambda m: m.message_type == "sms").body
        self.assertIn('href="https://media.example.com/a.jpg"', body)
        self.assertNotIn("http://x/b", body)
        self.inbound(2, sender="not-a-number")
        self.inbound(3, MessageSid="XX1")
        # a superscript two is a digit to str.isdigit() but not to int()
        self.inbound(4, sender="+15005550124", NumMedia="\u00b2")
        self.inbound(
            5,
            sender="+15005550124",
            NumMedia="99",
            **{f"MediaUrl{i}": f"https://media.example.com/{i}.jpg" for i in range(12)},
        )
        partner = self.env["res.partner"].search([("phone", "=", "+15005550124")])
        bodies = partner.message_ids.filtered(lambda m: m.message_type == "sms")
        self.assertEqual(len(bodies), 2)
        body = "".join(bodies.mapped("body"))
        self.assertIn("https://media.example.com/9.jpg", body)
        self.assertNotIn("https://media.example.com/10.jpg", body, "ten at most")

    def test_inbound_threads_on_last_outbound(self):
        record = self.env["res.partner"].create({"name": "Deal"})
        self.send(record=record)
        self.inbound()
        inbound = record.message_ids.filtered(
            lambda m: m.message_type == "sms"
            and (m.message_id or "").startswith("<voiceml-")
        )
        self.assertEqual(inbound.mapped("author_id"), self.partner)
        record.unlink()
        self.inbound(2)
        self.assertTrue(
            self.partner.message_ids.filtered(lambda m: m.message_type == "sms")
        )

    def test_inbound_ignores_other_companies_outbound(self):
        far = self.env["res.company"].create({"name": "Far"})
        record = self.env["res.partner"].create(
            {"name": "Far deal", "company_id": far.id}
        )
        message = self.env["mail.message"].create(
            {
                "model": "res.partner",
                "res_id": record.id,
                "body": "Far outbound",
                "message_type": "sms",
                "record_company_id": far.id,
            }
        )
        self.env["mail.notification"].create(
            {
                "mail_message_id": message.id,
                "notification_type": "sms",
                "res_partner_id": self.partner.id,
                "sms_number": CUSTOMER,
            }
        )
        self.inbound(9)
        inbound = record.message_ids.filtered(
            lambda m: (m.message_id or "").startswith("<voiceml-")
        )
        self.assertFalse(inbound)
        self.assertTrue(
            self.partner.message_ids.filtered(
                lambda m: (m.message_id or "").startswith("<voiceml-")
            )
        )

    def test_inbound_message_configuration(self):
        self.line.write(
            {
                "target_model_id": self.env.ref("base.model_res_partner").id,
                "target_defaults": "{'comment': 'from sms'}",
            }
        )
        self.inbound(sender="+15005550124")
        created = self.env["res.partner"].search(
            [("name", "=", "SMS from +15005550124")]
        )
        message = self.env["mail.message"].search(
            [("message_id", "=", f"<voiceml-{sid('SM', 1)}@{self.company.id}>")]
        )
        self.assertEqual(message.model, "res.partner")
        self.assertEqual(message.res_id, created.id)
        self.assertIn("from sms", created.comment)
        self.assertTrue(created.message_ids.filtered(lambda m: m.message_type == "sms"))
        self.assertFalse(created.parent_id, "an unknown sender has no contact to link")
        self.inbound(2)  # a known sender: the new record is linked to the contact
        linked = self.env["res.partner"].search([("parent_id", "=", self.partner.id)])
        self.assertEqual(linked.name, f"SMS from {CUSTOMER}")
        self.assertTrue(self.env["mail.notification"]._fields["sms_number"].index)
