import base64
import importlib.util
from datetime import datetime, timedelta
from unittest.mock import patch

import httpx
from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools.misc import file_path

from odoo.addons.sms.tools.sms_api import SmsApi

from .common import ACCOUNT_SID, API_KEY, PROVIDER, VoiceMLHttpCase, json_response, sid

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

    # the browser phone's conversations

    def texter(self, login="vml_texter"):
        return new_test_user(
            self.env,
            login,
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
        )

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
