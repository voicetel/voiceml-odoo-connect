import base64
import importlib.util
import re
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from freezegun import freeze_time
from packaging.version import Version

from odoo.exceptions import UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools.misc import file_path

from odoo.addons.sms.tools.sms_api import SmsApi

from ..models.res_company import MMS_MEDIA_TTL
from ..tools import media as media_tools
from .common import (
    ACCOUNT_SID,
    API_KEY,
    BASE_URL,
    PROVIDER,
    VoiceMLHttpCase,
    json_response,
    sid,
)

CUSTOMER = "+15005550100"
LINE = "+15005550006"


def message_response(form, number=1):
    media = form.get_list("MediaUrl") if hasattr(form, "get_list") else []
    return json_response(
        {
            "sid": sid("SM", number),
            "account_sid": ACCOUNT_SID,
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
        (cls.line | cls.other_line).write(
            {
                "voiceml_sms_capable": True,
                "voiceml_mms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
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

    def attachment(
        self, name="photo.jpg", content=b"image", mimetype="image/jpeg", **values
    ):
        data = {
            "name": name,
            "datas": base64.b64encode(content),
            "mimetype": mimetype,
            "res_model": "res.partner",
            "res_id": self.partner.id,
        }
        data.update(values)
        return self.env["ir.attachment"].create(data)

    def mms_composer(self, attachments, body="Look", sender=None):
        return (
            self.env["sms.composer"]
            .with_context(active_model="res.partner", active_id=self.partner.id)
            .create(
                {
                    "body": body,
                    "voiceml_number_id": (sender or self.other_line).id,
                    "voiceml_attachment_ids": [(6, 0, attachments.ids)],
                }
            )
        )

    def latest_sms(self):
        return (
            self.env["sms.sms"]
            .sudo()
            .search([("uuid", "!=", False)], order="id desc", limit=1)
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

    def test_removed_sender_never_uses_the_default_even_on_retry(self):
        queued = self.env["sms.sms"].create(
            [
                {
                    "number": CUSTOMER,
                    "body": "Selected",
                    "voiceml_number_id": self.other_line.id,
                },
                {"number": CUSTOMER, "body": "Default"},
            ]
        )
        self.other_line.unlink()
        queued.invalidate_recordset()
        self.assertFalse(queued[0].voiceml_number_id)
        api = self.company._get_sms_api_class()(self.env)
        batch = [
            {"content": row.body, "numbers": [{"uuid": row.uuid, "number": CUSTOMER}]}
            for row in queued
        ]
        with self.mock_api(
            lambda req: message_response(httpx.QueryParams(req.content.decode()))
        ) as requests:
            for _ in range(2):
                failed, _sent = api._send_sms_batch(batch)
                self.assertIn("Send From", failed["failure_reason"])
        self.assertEqual(len(requests), 2)
        for req in requests:
            form = httpx.QueryParams(req.content.decode())
            self.assertEqual((form["Body"], form["From"]), ("Default", LINE))

    def test_ignored_default_never_sends(self):
        self.line.ignored = True
        self.assertFalse(self.send())
        self.assertEqual(self.notification().notification_status, "exception")
        self.assertIn("Default SMS Number", self.notification().failure_reason)
        api = self.company._get_sms_api_class()(self.env)
        sms = self.env["sms.sms"].create(
            {
                "number": CUSTOMER,
                "body": "Selected",
                "voiceml_number_id": self.other_line.id,
            }
        )
        with self.mock_api(
            lambda req: message_response(httpx.QueryParams(req.content.decode()))
        ) as requests:
            api._send_sms_batch(
                [
                    {
                        "content": sms.body,
                        "numbers": [{"uuid": sms.uuid, "number": CUSTOMER}],
                    }
                ]
            )
        self.assertEqual(len(requests), 1)
        self.assertEqual(
            httpx.QueryParams(requests[0].content.decode())["From"],
            self.other_line.phone,
        )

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
        self.assertIn("Default SMS Number", self.notification().failure_reason)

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

    def media_url(self, message, media, account=ACCOUNT_SID):
        return (
            f"https://{self.company.voiceml_api_host}/2010-04-01/Accounts/{account}"
            f"/Messages/{sid('SM', message)}/Media/{sid('ME', media)}"
        )

    def media_params(self, items):
        params = {"NumMedia": str(len(items))}
        for index, (url, mimetype) in enumerate(items):
            params[f"MediaUrl{index}"] = url
            params[f"MediaContentType{index}"] = mimetype
        return params

    def inbound(self, n=1, sender=CUSTOMER, expected=200, **params):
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
        self.assertEqual(response.status_code, expected)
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

    def test_inbound_mms_attachments_and_retry(self):
        urls = [self.media_url(60, 1), self.media_url(60, 2)]
        contents = {
            urls[0]: (b"jpeg", "image/jpeg"),
            urls[1]: (b"pdf", "application/pdf"),
        }
        requests = []

        def handler(request):
            requests.append(request)
            expected = base64.b64encode(f"{ACCOUNT_SID}:{API_KEY}".encode()).decode()
            self.assertEqual(request.headers["Authorization"], f"Basic {expected}")
            content, mimetype = contents[str(request.url)]
            return httpx.Response(
                200, content=content, headers={"Content-Type": mimetype}
            )

        params = self.media_params(
            [(urls[0], "image/jpeg"), (urls[1], "application/pdf")]
        )
        with self.mock_api(handler):
            self.inbound(60, **params)
            self.inbound(60, **params)  # a retry does not download or post again
        self.assertEqual(len(requests), 2)
        message = self.env["mail.message"].search(
            [("message_id", "=", f"<voiceml-{sid('SM', 60)}@{self.company.id}>")]
        )
        self.assertEqual(len(message), 1)
        attachments = message.attachment_ids
        self.assertEqual(len(attachments), 2)
        self.assertEqual(
            set(attachments.mapped("mimetype")), {"image/jpeg", "application/pdf"}
        )
        self.assertEqual(set(attachments.mapped("raw")), {b"jpeg", b"pdf"})
        self.assertEqual(set(attachments.mapped("res_model")), {"res.partner"})
        self.assertEqual(set(attachments.mapped("res_id")), {self.partner.id})
        self.assertIn("Hi &lt;script&gt;", message.body)
        for url in urls:
            self.assertNotIn(url, message.body)

        opened = self.env["res.users"].voiceml_phone_thread(CUSTOMER)
        metadata = opened["messages"][0]["attachments"]
        self.assertEqual(len(metadata), 2)
        self.assertEqual({item["image"] for item in metadata}, {False, True})
        for item in metadata:
            if item["image"]:
                self.assertEqual(item["url"], f"/web/image/{item['id']}")
            else:
                self.assertEqual(
                    item["url"], f"/web/content/{item['id']}?download=true"
                )

        # A foreign target record does not become readable by linking its file
        # to this otherwise readable conversation.
        foreign_call = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 999),
                "company_id": self.company.id,
                "direction": "inbound",
                "user_id": self.env.user.id,
            }
        )
        foreign = (
            self.env["ir.attachment"]
            .sudo()
            .create(
                {
                    "name": "foreign.txt",
                    "datas": base64.b64encode(b"foreign"),
                    "mimetype": "text/plain",
                    "res_model": "voiceml.call",
                    "res_id": foreign_call.id,
                }
            )
        )
        message.sudo().write({"attachment_ids": [(4, foreign.id)]})
        message.invalidate_recordset()
        opened = (
            self.env["res.users"]
            .with_user(self.texter())
            .voiceml_phone_thread(CUSTOMER)
        )
        visible = [
            item["id"] for line in opened["messages"] for item in line["attachments"]
        ]
        self.assertNotIn(foreign.id, visible)
        self.assertTrue(set(attachments.ids).issubset(visible))

    def test_media_download_wraps_unsupported_sdk(self):
        url = self.media_url(1, 1)
        with (
            self.assertLogs(media_tools._logger, "ERROR"),
            self.assertRaisesRegex(media_tools.MediaRetry, "does not support"),
        ):
            media_tools._open(SimpleNamespace(), url)
        with (
            patch(
                "odoo.addons.voiceml_connector.tools.media._sdk_version",
                return_value=Version("0.9.8"),
            ),
            self.assertLogs(media_tools._logger, "ERROR"),
            self.assertRaisesRegex(media_tools.MediaRetry, "does not support"),
        ):
            media_tools._open(SimpleNamespace(), url)

    def test_inbound_mms_scope_limits_and_transient_retry(self):
        def message(number):
            return self.env["mail.message"].search(
                [
                    (
                        "message_id",
                        "=",
                        f"<voiceml-{sid('SM', number)}@{self.company.id}>",
                    )
                ]
            )

        sender = "+15005550199"
        url = self.media_url(61, 1)
        attempts = []

        def flaky(request):
            attempts.append(request)
            if len(attempts) == 1:
                return httpx.Response(409, content=b"retry")
            return httpx.Response(
                200, content=b"image", headers={"Content-Type": "image/jpeg"}
            )

        params = self.media_params([(url, "image/jpeg")])
        with self.mock_api(flaky):
            self.inbound(61, sender=sender, expected=503, **params)
            self.assertFalse(message(61))
            self.assertFalse(
                self.env["res.partner"].search([("phone", "=", sender)]),
                "a retry must not commit an unknown-sender contact",
            )
            self.inbound(61, sender=sender, **params)
            self.inbound(61, sender=sender, **params)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(len(message(61).attachment_ids), 1)

        wrong = self.media_url(62, 1, account=sid("AC", 999))
        with self.mock_api(lambda request: self.fail("out-of-scope media fetched")):
            self.inbound(62, **self.media_params([(wrong, "image/jpeg")]))
        self.assertFalse(message(62).attachment_ids)

        # refused (401/403) never succeeds on a retry: the text is kept without it
        def refusing(status, asked):
            def handler(request):
                asked.append(request)
                return httpx.Response(status, content=b"no")

            return handler

        for status, n in ((401, 91), (403, 92)):
            asked = []
            with self.subTest(status=status), self.mock_api(refusing(status, asked)):
                self.inbound(
                    n, **self.media_params([(self.media_url(n, 1), "image/jpeg")])
                )
            self.assertTrue(message(n))
            self.assertFalse(message(n).attachment_ids)
            self.assertEqual(len(asked), 1, "asked once, not retried")

        unsupported = self.media_url(63, 1)
        with self.mock_api(lambda request: self.fail("unsupported media fetched")):
            self.inbound(63, **self.media_params([(unsupported, "text/html")]))
        self.assertFalse(message(63).attachment_ids)

        redirected = self.media_url(65, 1)
        redirect_requests = []

        def redirect(request):
            redirect_requests.append(request)
            return httpx.Response(
                302, headers={"Location": "https://media.example.com/steal"}
            )

        with self.mock_api(redirect):
            self.inbound(65, **self.media_params([(redirected, "image/jpeg")]))
        self.assertEqual(len(redirect_requests), 1)
        self.assertFalse(message(65).attachment_ids)

        urls = [self.media_url(64, 1), self.media_url(64, 2)]

        def sized(request):
            content = b"1234" if request.url.path.endswith(sid("ME", 1)) else b"5678"
            return httpx.Response(
                200, content=content, headers={"Content-Type": "image/jpeg"}
            )

        with patch("odoo.addons.voiceml_connector.tools.media.MAX_MEDIA_BYTES", 5):
            with self.mock_api(sized):
                self.inbound(
                    64,
                    **self.media_params(
                        [(urls[0], "image/jpeg"), (urls[1], "image/jpeg")]
                    ),
                )
        self.assertEqual(len(message(64).attachment_ids), 1)
        self.assertIn(urls[1], message(64).body)

        class Chunks(httpx.SyncByteStream):
            def __init__(self):
                self.read = []

            def __iter__(self):
                for chunk in (b"1234", b"5678", b"not-read"):
                    self.read.append(chunk)
                    yield chunk

        chunks = Chunks()

        def chunked(request):
            return httpx.Response(
                200, stream=chunks, headers={"Content-Type": "image/jpeg"}
            )

        with patch("odoo.addons.voiceml_connector.tools.media.MAX_MEDIA_BYTES", 5):
            with self.mock_api(chunked):
                self.inbound(
                    66, **self.media_params([(self.media_url(66, 1), "image/jpeg")])
                )
        self.assertEqual(chunks.read, [b"1234", b"5678"])
        self.assertFalse(message(66).attachment_ids)

    def test_inbound_threads_on_last_outbound(self):
        for number, company in enumerate((self.company.id, False), 1):
            with self.subTest(company=company):
                record = self.env["res.partner"].create(
                    {"name": "Deal", "company_id": company}
                )
                self.send(record=record)
                self.assertEqual(
                    self.notification().mail_message_id.record_company_id,
                    self.company,
                )
                self.inbound(number)
                inbound = record.message_ids.filtered(
                    lambda m: m.message_type == "sms"
                    and (m.message_id or "").startswith("<voiceml-")
                )
                self.assertEqual(inbound.mapped("author_id"), self.partner)
                record.unlink()
        self.inbound(3)
        self.assertTrue(
            self.partner.message_ids.filtered(lambda m: m.message_type == "sms")
        )

    def test_inbound_does_not_follow_outbound_target_to_another_company(self):
        far = self.env["res.company"].create({"name": "Far"})
        self.partner.company_id = self.company
        self.send()
        outbound = self.notification().mail_message_id
        self.partner.company_id = far
        self.assertEqual(outbound.record_company_id, self.company)
        users = new_test_user(
            self.env,
            "far_texter",
            groups="base.group_user,base.group_partner_manager",
            company_id=far.id,
            company_ids=[(6, 0, far.ids)],
        )
        local = self.texter()
        Message = self.env["mail.message"]
        before = self.partner.message_ids
        for number, configured in enumerate((False, True), 1):
            with self.subTest(configured=configured):
                if configured:
                    self.line.target_model_id = self.env.ref("base.model_res_partner")
                params = self.media_params([(self.media_url(number, 1), "image/jpeg")])
                with self.mock_api(
                    lambda request: httpx.Response(
                        200, content=b"image", headers={"Content-Type": "image/jpeg"}
                    )
                ):
                    self.inbound(number, Body="Reply for this company", **params)
                domain = [
                    (
                        "message_id",
                        "=",
                        f"<voiceml-{sid('SM', number)}@{self.company.id}>",
                    )
                ]
                inbound = Message.with_user(local).search(domain)
                self.assertIn("Reply for this company", inbound.body)
                self.assertFalse(Message.with_user(users).search(domain))
                self.assertEqual(inbound.record_company_id, self.company)
                self.assertEqual(inbound.model, "res.partner")
                self.assertNotEqual(inbound.res_id, self.partner.id)
                target = self.env["res.partner"].browse(inbound.res_id)
                self.assertEqual(target.company_id, self.company)
                self.assertEqual(
                    target.name, f"SMS from {CUSTOMER}" if configured else CUSTOMER
                )
                self.assertEqual(inbound.attachment_ids.raw, b"image")
                self.assertEqual(inbound.attachment_ids.res_id, target.id)
        self.assertEqual(self.partner.message_ids, before)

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

    def test_unknown_sms_partners_are_company_private(self):
        local = self.texter("vml_sms_local")
        far = self.env["res.company"].create(
            {
                "name": "Far SMS",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": "AC" + "e" * 32,
                "voiceml_api_key": "far-sms-key",
            }
        )
        far_line = (
            self.env["voiceml.number"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "phone": "+15005550008",
                    "sid": sid("PN", 80),
                    "company_id": far.id,
                }
            )
        )
        far_line.write(
            {
                "voiceml_sms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
        far.write({"voiceml_sms": True, "voiceml_sms_number_id": far_line.id})
        far_user = new_test_user(
            self.env,
            "vml_sms_far",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
            company_id=far.id,
            company_ids=[(6, 0, far.ids)],
        )
        Users = self.env["res.users"].with_user(local)
        FarUsers = self.env["res.users"].with_user(far_user).with_company(far)

        # Inbound unknown sender: a company-A partner, private to company A.
        with patch.object(type(self.env["bus.bus"]), "_sendone"):
            self.inbound(42, sender="+15005550188", Body="Private inbound")
        inbound_partner = self.env["res.partner"].search(
            [("phone_sanitized", "=", "+15005550188")]
        )
        self.assertEqual(len(inbound_partner), 1)
        self.assertEqual(inbound_partner.company_id, self.company)
        inbound_message = self.env["mail.message"].search(
            [
                (
                    "message_id",
                    "=",
                    f"<voiceml-{sid('SM', 42)}@{self.company.id}>",
                )
            ]
        )
        self.assertTrue(inbound_message)
        self.assertFalse(
            self.env["mail.message"]
            .with_user(far_user)
            .search([("id", "=", inbound_message.id)])
        )

        # Panel text to an unknown number in each company: separate partners
        # and messages, neither company able to read the other's.
        number = "+15005550199"
        sent = []

        def handler(request):
            sent.append(dict(httpx.QueryParams(request.content.decode())))
            return message_response(sent[-1], len(sent))

        with self.mock_api(handler):
            Users.voiceml_phone_text(number, "From A")
            FarUsers.voiceml_phone_text(number, "From B")
        partners = (
            self.env["res.partner"].sudo().search([("phone_sanitized", "=", number)])
        )
        self.assertEqual(len(partners), 2)
        by_company = {partner.company_id: partner for partner in partners}
        self.assertEqual(set(by_company), {self.company, far})
        partner_a, partner_b = by_company[self.company], by_company[far]
        messages = {
            partner: self.env["mail.message"].search(
                [
                    ("model", "=", "res.partner"),
                    ("res_id", "=", partner.id),
                    ("message_type", "=", "sms"),
                ],
                order="id desc",
                limit=1,
            )
            for partner in (partner_a, partner_b)
        }
        self.assertTrue(all(messages.values()))
        self.assertIn("From A", messages[partner_a].body)
        self.assertIn("From B", messages[partner_b].body)
        self.assertFalse(
            self.env["res.partner"]
            .with_user(far_user)
            .search([("id", "=", partner_a.id)])
        )
        self.assertFalse(
            self.env["mail.message"]
            .with_user(far_user)
            .search([("id", "=", messages[partner_a].id)])
        )
        self.assertFalse(
            self.env["mail.message"]
            .with_user(local)
            .search([("id", "=", messages[partner_b].id)])
        )

    def test_upgrade_scopes_legacy_auto_created_sms_partners(self):
        far = self.env["res.company"].create({"name": "Far migration"})
        auto = self.env["res.partner"].create(
            {"name": "+15005550177", "phone": "+15005550177"}
        )
        shared = self.env["res.partner"].create(
            {"name": "Shared Reception", "phone": "+15005550178"}
        )
        mixed = self.env["res.partner"].create(
            {"name": "+15005550179", "phone": "+15005550179"}
        )
        for number, (partner, company) in enumerate(
            (
                (auto, self.company),
                (shared, self.company),
                (mixed, self.company),
                (mixed, far),
            ),
            1,
        ):
            self.env["mail.message"].create(
                {
                    "model": "res.partner",
                    "res_id": partner.id,
                    "body": "Legacy SMS",
                    "message_type": "sms",
                    "record_company_id": company.id,
                    "message_id": f"<voiceml-legacy-{number}@example.com>",
                }
            )
        path = file_path("voiceml_connector/migrations/19.0.2.35.0/pre-migrate.py")
        spec = importlib.util.spec_from_file_location("voiceml_pre_2_35", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.2.34.0")
        for partner in (auto, shared, mixed):
            partner.invalidate_recordset(["company_id"])
        self.assertEqual(auto.company_id, self.company)
        self.assertFalse(shared.company_id, "a named shared contact is untouched")
        self.assertFalse(mixed.company_id, "a multi-company number is not guessed")
        module.migrate(self.env.cr, "19.0.2.34.0")
        for partner in (auto, shared, mixed):
            partner.invalidate_recordset(["company_id"])
        self.assertEqual(
            (auto.company_id.id, shared.company_id.id, mixed.company_id.id),
            (self.company.id, False, False),
        )

    def test_composer_mms_queues_and_provider_fetches_signed_media(self):
        attachment = self.attachment()
        composer = self.mms_composer(attachment)
        with self.mock_api(lambda request: self.fail("MMS sent before commit")):
            composer.action_send_sms()
        sms = self.latest_sms()
        self.assertEqual(sms.state, "outgoing")
        snapshot = sms.voiceml_attachment_ids
        self.assertEqual(len(snapshot), 1)
        self.assertNotEqual(snapshot, attachment)
        self.assertEqual(snapshot.name, "photo.jpg")
        self.assertEqual(snapshot.raw, b"image")
        self.assertEqual(snapshot.res_model, "sms.sms")
        self.assertEqual(snapshot.res_id, sms.id)
        self.assertEqual(snapshot.voiceml_sms_uuid, sms.uuid)
        self.assertEqual(sms.voiceml_number_id, self.other_line)
        self.assertEqual(sms.voiceml_company_id, self.company)
        copy = sms.mail_message_id.attachment_ids
        self.assertEqual(len(copy), 1)
        self.assertEqual(copy.name, "photo.jpg")
        self.assertEqual(copy.raw, b"image")
        self.assertEqual(copy.mimetype, "image/jpeg")
        self.assertEqual(
            (copy.res_model, copy.res_id), ("res.partner", self.partner.id)
        )

        requests = []

        def handler(request):
            query = httpx.QueryParams(request.content.decode())
            requests.append(query)
            return message_response(query, 1)

        # The queued snapshot, not the sender's mutable upload, is delivered.
        attachment.write(
            {
                "datas": base64.b64encode(b"changed"),
                "mimetype": "text/plain",
            }
        )
        with self.mock_api(handler):
            sms.send()
        self.assertEqual(len(requests), 1)
        form = requests[0]
        self.assertEqual(form["To"], CUSTOMER)
        self.assertEqual(form["From"], "+15005550007")
        self.assertEqual(form["Body"], "Look")
        media = form.get_list("MediaUrl")
        self.assertEqual(len(media), 1)
        url = media[0]
        self.assertIn(
            f"/voiceml/media/{self.company.id}/{sms.uuid}/{snapshot.id}",
            url,
        )
        path = url.replace(BASE_URL, "")
        fetched = self.url_open(path)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.content, b"image")
        self.assertEqual(fetched.headers["Content-Type"], "image/jpeg")
        self.assertEqual(fetched.headers["X-Content-Type-Options"], "nosniff")
        with patch("odoo.addons.voiceml_connector.tools.media.MAX_MEDIA_BYTES", 3):
            self.assertEqual(self.url_open(path).status_code, 404)
        snapshot.write({"mimetype": "text/html"})
        self.assertEqual(self.url_open(path).status_code, 404)
        snapshot.write({"mimetype": "image/jpeg"})
        bad = url[:-1] + ("0" if not url.endswith("0") else "1")
        self.assertEqual(self.url_open(bad.replace(BASE_URL, "")).status_code, 404)
        expired = self.company._voiceml_mms_media_url(sms.uuid, snapshot.id, ttl=-1)
        self.assertEqual(self.url_open(expired.replace(BASE_URL, "")).status_code, 404)
        callback = form["StatusCallback"]
        self.assertTrue(callback.startswith(f"{BASE_URL}/voiceml/webhook/sms-status/"))
        uuid = callback.rsplit("/", 1)[1]
        self.post(
            f"/voiceml/webhook/sms-status/{uuid}",
            {"MessageSid": sid("SM", 1), "MessageStatus": "delivered"},
        )
        self.assertEqual(self.notification().notification_status, "sent")
        opened = self.env["res.users"].voiceml_phone_thread(CUSTOMER)
        self.assertTrue(opened["messages"][-1]["attachments"][0]["image"])
        # The immutable snapshot and its SMS UUID stay servable after cleanup.
        sms.unlink()
        fetched = self.url_open(path)
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.content, b"image")

    def test_composer_mms_validation_and_sender_capability(self):
        bad = self.attachment("page.html", b"<b>x</b>", "text/html")
        with self.assertRaisesRegex(UserError, "file type"):
            self.mms_composer(bad).action_send_sms()
        self.assertFalse(self.latest_sms())

        photo = self.attachment(content=b"1234")
        with patch("odoo.addons.voiceml_connector.tools.media.MAX_MEDIA_BYTES", 3):
            with self.assertRaisesRegex(UserError, "5 MB"):
                self.mms_composer(photo).action_send_sms()
        self.assertFalse(self.latest_sms())

        many = self.env["ir.attachment"]
        for index in range(11):
            many |= self.attachment(f"p{index}.png", b"x", "image/png")
        with self.assertRaisesRegex(UserError, "at most 10"):
            self.mms_composer(many).action_send_sms()

        user = new_test_user(
            self.env,
            "vml_mms_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        call = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 998),
                "company_id": self.company.id,
                "direction": "inbound",
                "user_id": self.env.user.id,
            }
        )
        foreign = self.attachment(res_model="voiceml.call", res_id=call.id)
        with self.assertRaisesRegex(UserError, "may not attach"):
            self.env["sms.sms"]._voiceml_checked_media(foreign, user, self.company)
        far = self.env["res.company"].create({"name": "MMS Far"})
        foreign_company = self.attachment(company_id=far.id)
        with self.assertRaisesRegex(UserError, "message's company"):
            self.env["sms.sms"]._voiceml_checked_media(
                foreign_company, self.env.user, self.company
            )

        good = self.attachment(content=b"image")
        self.other_line.voiceml_mms_capable = False
        self.mms_composer(good).action_send_sms()
        sms = self.latest_sms()
        with self.mock_api(
            lambda request: self.fail("incapable sender contacted")
        ) as requests:
            sms.send()
        self.assertFalse(requests)
        notification = self.notification()
        self.assertEqual(notification.notification_status, "exception")
        self.assertIn("cannot send picture messages", notification.failure_reason)

        self.other_line.write(
            {
                "voiceml_mms_capable": False,
                "voiceml_capabilities_synced": False,
            }
        )
        self.mms_composer(good).action_send_sms()
        sms = self.latest_sms()
        methods = []

        def handler(request):
            methods.append((request.method, request.url.path))
            if request.method == "GET" and "/IncomingPhoneNumbers/" in request.url.path:
                return json_response(
                    {
                        "sid": self.other_line.sid,
                        "account_sid": ACCOUNT_SID,
                        "phone_number": self.other_line.phone,
                        "capabilities": {
                            "voice": True,
                            "sms": True,
                            "mms": True,
                        },
                    }
                )
            return message_response(httpx.QueryParams(request.content.decode()), 2)

        with self.mock_api(handler):
            sms.send()
        self.assertIn("GET", [method for method, _path in methods])
        self.assertIn("POST", [method for method, _path in methods])
        self.assertTrue(self.other_line.voiceml_capabilities_synced)
        self.assertTrue(self.other_line.voiceml_mms_capable)

    def test_deferred_mms_retains_company_and_never_falls_back(self):
        attachment = self.attachment()
        composer = self.env["sms.composer"].create(
            {
                "composition_mode": "numbers",
                "numbers": CUSTOMER,
                "body": "Numbers",
                "voiceml_number_id": self.other_line.id,
                "voiceml_attachment_ids": [(6, 0, attachment.ids)],
            }
        )
        with self.mock_api(lambda request: self.fail("MMS sent before commit")):
            composer.action_send_sms()
        sms = self.latest_sms()
        self.assertEqual(sms.voiceml_company_id, self.company)
        self.assertFalse(sms.mail_message_id)
        far = self.env["res.company"].create(
            {
                "name": "Cron Other",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": "AC" + "e" * 32,
                "voiceml_api_key": "far-key",
            }
        )
        far_number = (
            self.env["voiceml.number"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "phone": "+15005550009",
                    "sid": sid("PN", 9),
                    "company_id": far.id,
                }
            )
        )
        far_number.write(
            {
                "voiceml_sms_capable": True,
                "voiceml_mms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
        far.write({"voiceml_sms": True, "voiceml_sms_number_id": far_number.id})
        sent = []

        def handler(request):
            sent.append(request)
            return message_response(httpx.QueryParams(request.content.decode()), 1)

        with self.mock_api(handler):
            sms.with_company(far).send()
        self.assertEqual(len(sent), 1)
        form = httpx.QueryParams(sent[0].content.decode())
        self.assertEqual(form["From"], self.other_line.phone)
        expected = base64.b64encode(f"{ACCOUNT_SID}:{API_KEY}".encode()).decode()
        self.assertEqual(sent[0].headers["Authorization"], f"Basic {expected}")

        far_partner = self.env["res.partner"].create(
            {
                "name": "Far Contact",
                "phone": "+15005550199",
                "company_id": far.id,
            }
        )
        far_attachment = (
            self.env["ir.attachment"]
            .sudo()
            .create(
                {
                    "name": "far.jpg",
                    "datas": base64.b64encode(b"far-image"),
                    "mimetype": "image/jpeg",
                    "res_model": "res.partner",
                    "res_id": far_partner.id,
                    "company_id": far.id,
                }
            )
        )
        far_composer = (
            self.env["sms.composer"]
            .with_context(
                active_model="res.partner",
                active_id=far_partner.id,
                allowed_company_ids=[self.company.id, far.id],
            )
            .create(
                {
                    "body": "From far",
                    "voiceml_attachment_ids": [(6, 0, far_attachment.ids)],
                }
            )
        )
        with self.mock_api(lambda request: self.fail("MMS sent before commit")):
            far_composer.action_send_sms()
        far_sms = self.latest_sms()
        self.assertEqual(far_sms.voiceml_company_id, far)
        self.assertEqual(far_sms.mail_message_id.record_company_id, far)
        self.assertEqual(far_sms.voiceml_attachment_ids.company_id, far)
        sent.clear()
        with self.mock_api(handler):
            far_sms.with_company(self.company).send()
        self.assertEqual(len(sent), 1)
        far_form = httpx.QueryParams(sent[0].content.decode())
        self.assertEqual(far_form["From"], far_number.phone)
        far_expected = base64.b64encode(f"AC{'e' * 32}:far-key".encode()).decode()
        self.assertEqual(sent[0].headers["Authorization"], f"Basic {far_expected}")

        mass_composer = (
            self.env["sms.composer"]
            .with_context(
                active_model="res.partner",
                active_ids=[far_partner.id],
                allowed_company_ids=[self.company.id, far.id],
            )
            .create(
                {
                    "composition_mode": "mass",
                    "res_model": "res.partner",
                    "res_ids": str([far_partner.id]),
                    "mass_keep_log": False,
                    "body": "Mass far",
                    "voiceml_attachment_ids": [(6, 0, far_attachment.ids)],
                }
            )
        )
        with self.mock_api(lambda request: self.fail("mass MMS sent immediately")):
            mass_composer.action_send_sms()
        mass_sms = self.latest_sms()
        self.assertEqual(mass_sms.voiceml_company_id, far)
        self.assertFalse(mass_sms.mail_message_id)
        self.assertEqual(mass_sms.voiceml_attachment_ids.company_id, far)
        sent.clear()
        with self.mock_api(handler):
            mass_sms.with_company(self.company).send()
        self.assertEqual(len(sent), 1)
        self.assertEqual(
            httpx.QueryParams(sent[0].content.decode())["From"], far_number.phone
        )

        self.company.voiceml_sms = False
        env = self.env(
            context={
                "allowed_company_ids": [self.company.id],
                "voiceml_company_id": self.company.id,
                "voiceml_attachment_ids": attachment.ids,
            }
        )
        blocked = (
            env["sms.sms"]
            .sudo()
            .create({"body": "Blocked", "number": CUSTOMER, "state": "outgoing"})
        )
        with self.mock_api(
            lambda request: self.fail("MMS fell back to another provider")
        ) as requests:
            blocked.send()
        self.assertFalse(requests)
        self.assertEqual(blocked.state, "error")

    def test_early_and_repeated_receipts_do_not_duplicate_mms(self):
        attachment = self.attachment()
        self.mms_composer(attachment).action_send_sms()
        sms = self.latest_sms()
        requests = []

        def handler(request):
            query = httpx.QueryParams(request.content.decode())
            requests.append(query)
            uuid = query["StatusCallback"].rsplit("/", 1)[1]
            response = self.post(
                f"/voiceml/webhook/sms-status/{uuid}",
                {"MessageSid": sid("SM", 1), "MessageStatus": "delivered"},
            )
            self.assertEqual(response.status_code, 204)
            return message_response(query, 1)

        with self.mock_api(handler):
            sms.send()
        self.assertEqual(len(requests), 1)
        notification = self.notification()
        self.assertEqual(notification.notification_status, "sent")
        callback = requests[0]["StatusCallback"].replace(BASE_URL, "")
        message_count = self.env["mail.message"].search_count(
            [("model", "=", "res.partner"), ("res_id", "=", self.partner.id)]
        )
        sms_count = self.env["sms.sms"].sudo().search_count([])
        for status, error in (
            ("delivered", None),
            ("delivered", None),
            ("sent", None),
            ("failed", ""),
            ("failed", "30003"),
            ("undelivered", ""),
            ("queued", None),
        ):
            params = {"MessageSid": sid("SM", 1), "MessageStatus": status}
            if error is not None:
                params["ErrorCode"] = error
            self.post(callback, params)
        notification.invalidate_recordset()
        self.assertEqual(notification.notification_status, "sent")
        self.assertEqual(
            self.env["mail.message"].search_count(
                [("model", "=", "res.partner"), ("res_id", "=", self.partner.id)]
            ),
            message_count,
        )
        self.assertEqual(self.env["sms.sms"].sudo().search_count([]), sms_count)

    def test_panel_mms_payload_queues_and_validates(self):
        user = self.texter()
        Users = self.env["res.users"].with_user(user)
        data = base64.b64encode(b"panel-image").decode()
        with self.mock_api(lambda request: self.fail("panel MMS sent before commit")):
            opened = Users.voiceml_phone_text(
                CUSTOMER,
                "",
                [{"name": "panel.jpg", "mimetype": "image/jpeg", "data": data}],
            )
        line = opened["messages"][-1]
        self.assertEqual(line["body"], "")
        self.assertEqual(len(line["attachments"]), 1)
        self.assertTrue(line["attachments"][0]["image"])
        self.assertTrue(line["attachments"][0]["url"].startswith("/web/image/"))
        self.assertFalse(
            self.env["ir.attachment"].search(
                [
                    ("name", "=", "panel.jpg"),
                    ("res_model", "=", False),
                    ("res_id", "=", 0),
                ]
            ),
            "the panel's temporary original is removed after copying",
        )
        sms = self.latest_sms()
        self.assertEqual(sms.state, "outgoing")
        self.assertEqual(sms.voiceml_attachment_ids.mapped("raw"), [b"panel-image"])

        forms = []

        def handler(request):
            query = httpx.QueryParams(request.content.decode())
            forms.append(query)
            return message_response(query, 1)

        with self.mock_api(handler):
            sms.send()
        self.assertEqual(len(forms[0].get_list("MediaUrl")), 1)

        sent = []
        with self.mock_api(
            lambda request: sent.append(
                dict(httpx.QueryParams(request.content.decode()))
            )
            or message_response(sent[-1], 2)
        ):
            Users.voiceml_phone_text(CUSTOMER, "Plain")
        self.assertEqual(len(sent), 1)
        self.assertNotIn("MediaUrl", sent[0])

        for payload, error in (
            (
                [{"name": "x.html", "mimetype": "text/html", "data": data}],
                "file type",
            ),
            (
                [{"name": "x.jpg", "mimetype": "image/jpeg", "data": "@@@"}],
                "invalid",
            ),
            (
                [{"name": "x.jpg", "mimetype": "image/jpeg", "data": ""}],
                "empty",
            ),
        ):
            with self.assertRaisesRegex(UserError, error):
                Users.voiceml_phone_text(CUSTOMER, "Hi", payload)
        with self.assertRaisesRegex(UserError, "Write the text"):
            Users.voiceml_phone_text(CUSTOMER, "  ")
        existing = self.attachment("keep.jpg", b"keep", "image/jpeg")
        with self.mock_api(lambda request: self.fail("panel MMS sent before commit")):
            Users.voiceml_phone_text(CUSTOMER, "", [existing.id])
        self.assertTrue(existing.exists(), "existing attachments are never removed")

    def test_panel_asks_for_the_same_media_limits(self):
        """The browser phone refuses what the server would, before the upload."""
        with open(
            file_path("voiceml_connector/static/src/webphone/attachments.esm.js"),
            encoding="utf-8",
        ) as source:
            limits = dict(
                re.findall(r"^export const (MAX_\w+) = (\d+);$", source.read(), re.M)
            )
        self.assertEqual(
            limits,
            {
                "MAX_MEDIA_BYTES": str(media_tools.MAX_MEDIA_BYTES),
                "MAX_MEDIA_COUNT": str(media_tools.MAX_MEDIA_COUNT),
            },
        )

    def test_detached_mms_snapshot_cleanup(self):
        user = self.texter("vml_mms_cleanup")
        Users = self.env["res.users"].with_user(user)
        data = base64.b64encode(b"cleanup-image").decode()
        with self.mock_api(lambda request: self.fail("panel MMS sent before commit")):
            Users.voiceml_phone_text(
                CUSTOMER,
                "",
                [{"name": "cleanup.jpg", "mimetype": "image/jpeg", "data": data}],
            )
        sms = self.latest_sms()
        snapshot = sms.voiceml_attachment_ids
        self.assertEqual(len(snapshot), 1)
        url = self.company._voiceml_mms_media_url(sms.uuid, snapshot.id, ttl=7200)
        path = url.replace(BASE_URL, "")
        sms.unlink()
        snapshot.invalidate_recordset()
        self.assertEqual((snapshot.res_model, snapshot.res_id), (False, 0))
        self.assertTrue(snapshot.voiceml_detached_at)
        cleanup = self.env["ir.attachment"]._voiceml_cleanup_detached_mms
        self.assertEqual(cleanup(), 0, "a fresh detached snapshot is kept")
        self.assertEqual(self.url_open(path).status_code, 200)
        later = snapshot.voiceml_detached_at + timedelta(seconds=MMS_MEDIA_TTL + 1)
        with freeze_time(later):
            self.assertEqual(cleanup(), 1)
            self.assertFalse(snapshot.exists())
            self.assertEqual(cleanup(), 0, "repeated cleanup is harmless")
            self.assertEqual(self.url_open(path).status_code, 404)

    def queued_mms(self, user, name):
        """A picture message queued from the panel: its SMS and its snapshot."""
        data = base64.b64encode(name.encode()).decode()
        with self.mock_api(lambda request: self.fail("panel MMS sent before commit")):
            self.env["res.users"].with_user(user).voiceml_phone_text(
                CUSTOMER, "", [{"name": name, "mimetype": "image/jpeg", "data": data}]
            )
        sms = self.latest_sms()
        snapshot = sms.voiceml_attachment_ids
        self.assertEqual(len(snapshot), 1)
        return sms, snapshot

    def test_sms_garbage_collection_detaches_mms_snapshot(self):
        """The sms module deletes sent rows in SQL, without unlink()."""
        sms, snapshot = self.queued_mms(self.texter("vml_mms_gc"), "gc.jpg")
        url = self.company._voiceml_mms_media_url(sms.uuid, snapshot.id, ttl=7200)
        path = url.replace(BASE_URL, "")
        sms.to_delete = True
        self.env.flush_all()
        self.assertTrue(
            getattr(type(sms)._gc_device, "_autovacuum", False),
            "the daily vacuum only runs methods that are marked for it",
        )
        self.env["sms.sms"]._gc_device()
        self.env.invalidate_all()
        self.assertFalse(sms.exists())
        self.assertTrue(snapshot.exists(), "the provider may still fetch it")
        self.assertEqual((snapshot.res_model, snapshot.res_id), (False, 0))
        self.assertTrue(snapshot.voiceml_detached_at)
        cleanup = self.env["ir.attachment"]._voiceml_cleanup_detached_mms
        self.assertEqual(cleanup(), 0, "a fresh detached snapshot is kept")
        self.assertEqual(self.url_open(path).status_code, 200)
        later = snapshot.voiceml_detached_at + timedelta(seconds=MMS_MEDIA_TTL + 1)
        with freeze_time(later):
            self.assertEqual(cleanup(), 1)
            self.assertFalse(snapshot.exists())
            self.assertEqual(self.url_open(path).status_code, 404)

    def test_cleanup_takes_snapshots_whose_sms_is_gone(self):
        """A row deleted in SQL by anything else leaves no snapshot for ever."""
        user = self.texter("vml_mms_orphan")
        sms, snapshot = self.queued_mms(user, "orphan.jpg")
        kept_sms, kept = self.queued_mms(user, "kept.jpg")
        self.env.flush_all()
        self.env.cr.execute("DELETE FROM sms_sms WHERE id = %s", [sms.id])
        self.env.invalidate_all()
        self.assertEqual(snapshot.res_model, "sms.sms")
        self.assertFalse(snapshot.voiceml_detached_at)
        cleanup = self.env["ir.attachment"]._voiceml_cleanup_detached_mms
        self.assertEqual(cleanup(), 0, "its signed URLs may not have expired yet")
        self.assertEqual((snapshot.res_model, snapshot.res_id), (False, 0))
        detached = snapshot.voiceml_detached_at
        self.assertTrue(detached)
        self.assertEqual(cleanup(), 0)
        self.assertEqual(snapshot.voiceml_detached_at, detached, "detached once")
        self.assertEqual((kept.res_model, kept.res_id), ("sms.sms", kept_sms.id))
        self.assertFalse(kept.voiceml_detached_at, "a queued message keeps its media")
        with freeze_time(detached + timedelta(seconds=MMS_MEDIA_TTL + 1)):
            self.assertEqual(cleanup(), 1)
            self.assertFalse(snapshot.exists())
            self.assertTrue(kept.exists())
            self.assertFalse(kept.voiceml_detached_at)

    # the browser phone's conversations

    def texter(self, login="vml_texter"):
        return new_test_user(
            self.env,
            login,
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
        )

    def test_a_text_is_told_to_who_has_access_by_implication(self):
        boss = new_test_user(self.env, "vml_sms_implied", groups="base.group_system")
        group = self.env.ref("voiceml_connector.group_voiceml_user")
        self.assertNotIn(group, boss.group_ids)
        outsider = new_test_user(self.env, "vml_sms_none", groups="base.group_user")
        with patch.object(type(self.env["bus.bus"]), "_sendone") as told:
            self.inbound()
        partners = [
            call.args[0]
            for call in told.call_args_list
            if call.args[1:] == ("voiceml_phone/sms", {})
        ]
        self.assertIn(boss.partner_id, partners)
        self.assertNotIn(outsider.partner_id, partners)

    def test_panel_conversations(self):
        user = self.texter()
        Users = self.env["res.users"].with_user(user)
        with patch.object(type(self.env["bus.bus"]), "_sendone") as told:
            self.inbound()
        self.assertIn(
            (user.partner_id, "voiceml_phone/sms", {}),
            [call.args for call in told.call_args_list],
            "every browser phone user of the company is told, not the number",
        )
        (thread,) = Users.voiceml_phone_threads()
        self.assertEqual(
            {
                k: thread[k]
                for k in ("number", "name", "partner_id", "inbound", "unread")
            },
            {
                "number": CUSTOMER,
                "name": "Customer",
                "partner_id": self.partner.id,
                "inbound": True,
                "unread": 1,
            },
        )
        self.assertEqual(thread["last"], "Hi <script>")
        self.assertEqual(Users.voiceml_phone_unread(), 1)
        # opening it reads it, for this user only
        opened = Users.voiceml_phone_thread("+1 500-555-0100")
        self.assertEqual(
            [(m["body"], m["inbound"], m["author"]) for m in opened["messages"]],
            [("Hi <script>", True, "Customer")],
        )
        self.assertEqual(Users.voiceml_phone_unread(), 0)
        other = self.texter("vml_texter_2")
        self.assertEqual(
            self.env["res.users"].with_user(other).voiceml_phone_unread(), 1
        )
        # a reply from the panel goes to the number, on the conversation's record
        sent = []

        def handler(request):
            sent.append(dict(httpx.QueryParams(request.content.decode())))
            return message_response(sent[-1], len(sent))

        with self.mock_api(handler):
            replied = Users.voiceml_phone_text(CUSTOMER, "  On my way  ")
            self.env["sms.sms"].sudo().search([("state", "=", "outgoing")]).send()
        self.assertEqual((sent[0]["To"], sent[0]["Body"]), (CUSTOMER, "On my way"))
        self.assertEqual(
            [(m["body"], m["inbound"]) for m in replied["messages"]],
            [("Hi <script>", True), ("On my way", False)],
        )
        posted = self.partner.message_ids.filtered(lambda m: m.message_type == "sms")
        self.assertEqual(len(posted), 2, "both on the contact")
        self.assertEqual(Users.voiceml_phone_threads()[0]["unread"], 0)
        # the next text is unread again
        self.inbound(2)
        self.assertEqual(Users.voiceml_phone_unread(), 1)

    def test_a_panel_reply_stays_with_the_panels_company(self):
        far = self.env["res.company"].create({"name": "Far"})
        user = self.texter()
        user.company_ids |= far
        self.partner.company_id = self.company
        self.inbound()  # the conversation's record is the contact, in this company
        self.partner.company_id = far  # and has moved since
        sent = []

        def handler(request):
            sent.append(dict(httpx.QueryParams(request.content.decode())))
            return message_response(sent[-1], len(sent))

        with self.mock_api(handler):
            self.env["res.users"].with_user(user).voiceml_phone_text(
                CUSTOMER, "Reply here"
            )
            self.env["sms.sms"].sudo().search([("state", "=", "outgoing")]).send()
        # it goes out from this company's number, not the moved contact's company
        self.assertEqual((sent[0]["To"], sent[0]["From"]), (CUSTOMER, LINE))
        moved = self.partner.message_ids.filtered(
            lambda message: "Reply here" in (message.body or "")
        )
        self.assertFalse(moved)

    def test_inbound_media_behind_the_providers_media_host(self):
        url = self.media_url(66, 1)
        seen = []

        def handler(request):
            seen.append(request)
            if request.url.host == "mms.twiliocdn.com":
                return httpx.Response(
                    200, content=b"image", headers={"Content-Type": "image/jpeg"}
                )
            return httpx.Response(
                307, headers={"Location": "https://mms.twiliocdn.com/v3/media/66"}
            )

        with self.mock_api(handler):
            self.inbound(66, **self.media_params([(url, "image/jpeg")]))
        stored = (
            self.env["mail.message"]
            .search(
                [("message_id", "=", f"<voiceml-{sid('SM', 66)}@{self.company.id}>")]
            )
            .attachment_ids
        )
        if PROVIDER == "twilio":
            # Twilio's media resource redirects to its CDN: fetched without
            # the account's credentials
            self.assertEqual(len(seen), 2)
            self.assertNotIn("authorization", seen[1].headers)
            self.assertEqual(stored.raw, b"image")
        else:
            self.assertEqual(len(seen), 1, "no media host for this provider")
            self.assertFalse(stored)

    def test_panel_texts_to_a_new_number_and_refusals(self):
        user = self.texter()
        Users = self.env["res.users"].with_user(user)
        stranger = "+15005550188"
        with self.mock_api(
            lambda request: message_response(
                {"To": stranger, "From": LINE, "Body": "x"}
            )
        ):
            Users.voiceml_phone_text(stranger, "Hello")
        partner = self.env["res.partner"].search([("phone", "=", stranger)])
        self.assertEqual(partner.name, stranger, "a contact named after the number")
        (thread,) = [
            t for t in Users.voiceml_phone_threads() if t["number"] == stranger
        ]
        self.assertFalse(thread["inbound"])
        for number, body, error in (
            (stranger, "   ", "Write the text"),
            (stranger, "x" * 1601, "at most"),
            ("abc", "Hello", "valid phone"),
        ):
            with self.assertRaisesRegex(UserError, error):
                Users.voiceml_phone_text(number, body)
        outsider = new_test_user(self.env, "vml_no_phone", groups="base.group_user")
        Outsider = self.env["res.users"].with_user(outsider)
        self.assertEqual(Outsider.voiceml_phone_threads(), [])
        self.assertFalse(Outsider.voiceml_phone_thread(stranger))
        with self.assertRaisesRegex(UserError, "Only VoiceML users"):
            Outsider.voiceml_phone_text(stranger, "Hello")

    def test_upgrade_puts_earlier_texts_in_conversations(self):
        self.inbound()
        with self.mock_api(
            lambda request: message_response(
                {"To": CUSTOMER, "From": LINE, "Body": "x"}
            )
        ):
            self.partner._message_sms("Earlier", partner_ids=self.partner.ids)
        self.env.flush_all()
        texts = self.partner.message_ids.filtered(lambda m: m.message_type == "sms")
        self.assertEqual(len(texts), 2)
        # as a database from before 19.0.2.8.0 has them
        self.env.cr.execute(
            "UPDATE mail_message SET voiceml_sms_number = NULL,"
            " voiceml_sms_inbound = FALSE WHERE id IN %s",
            [tuple(texts.ids)],
        )
        texts.invalidate_recordset()
        path = file_path("voiceml_connector/migrations/19.0.2.8.0/post-migrate.py")
        spec = importlib.util.spec_from_file_location("voiceml_post_2_8", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.2.7.0")
        texts.invalidate_recordset()
        self.assertEqual(
            sorted((m.voiceml_sms_number, m.voiceml_sms_inbound) for m in texts),
            [(CUSTOMER, False), (CUSTOMER, True)],
        )
