import httpx

from odoo.tests import tagged

from .common import (
    ACCOUNT_SID,
    VoiceMLHttpCase,
    json_response,
    sid,
)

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
            "body": form.get("Body") or "",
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
class TestSmsStatus(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.send_number = 0
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.line = Number.create({"phone": LINE, "sid": sid("PN", 1)})
        cls.line.write(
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

    def send(self):
        sent = []

        def handler(request):
            sent.append(dict(httpx.QueryParams(request.content.decode())))
            type(self).send_number += 1
            return message_response(sent[-1], type(self).send_number)

        with self.mock_api(handler):
            self.partner._message_sms("Hello", partner_ids=self.partner.ids)
        uuid = sent[-1]["StatusCallback"].rsplit("/", 1)[1]
        notification = self.env["mail.notification"].search(
            [
                ("notification_type", "=", "sms"),
                ("res_partner_id", "=", self.partner.id),
            ],
            order="id desc",
            limit=1,
        )
        tracker = self.env["sms.tracker"].search([("sms_uuid", "=", uuid)])
        return f"/voiceml/webhook/sms-status/{uuid}", notification, tracker

    def test_status_rejects_sid_trailing_newline(self):
        path, notification, tracker = self.send()
        message_sid, tracker.voiceml_sid = tracker.voiceml_sid, False
        receipt = {"MessageSid": message_sid + "\n", "MessageStatus": "delivered"}
        self.post(path, receipt)
        self.assertFalse(tracker.voiceml_sid, "not stored as the message's SID")
        self.assertNotEqual(tracker.voiceml_status, "delivered")
        self.post(path, {**receipt, "MessageSid": message_sid})
        self.assertEqual(
            (tracker.voiceml_sid, tracker.voiceml_status), (message_sid, "delivered")
        )

    def test_status_state_machine_is_monotonic(self):
        # Cancellation overrides every nonterminal state, not delivered.
        for initial in ("ready", "process", "pending"):
            path, notification, tracker = self.send()
            notification.notification_status = initial
            self.post(
                path,
                {
                    "MessageSid": tracker.voiceml_sid,
                    "MessageStatus": "canceled",
                },
            )
            self.assertEqual(notification.notification_status, "canceled")
            self.assertEqual(tracker.voiceml_status, "canceled")
            for status in ("queued", "sending", "sent", "failed", "undelivered"):
                self.post(
                    path,
                    {"MessageSid": tracker.voiceml_sid, "MessageStatus": status},
                )
            notification.invalidate_recordset()
            self.assertEqual(notification.notification_status, "canceled")

        path, notification, tracker = self.send()
        self.post(
            path, {"MessageSid": tracker.voiceml_sid, "MessageStatus": "delivered"}
        )
        self.assertEqual(notification.notification_status, "sent")
        self.assertFalse(notification.failure_type)
        for status in ("canceled", "queued", "sending", "sent", "failed"):
            self.post(
                path,
                {"MessageSid": tracker.voiceml_sid, "MessageStatus": status},
            )
        notification.invalidate_recordset()
        self.assertEqual(notification.notification_status, "sent")
        self.assertFalse(notification.failure_type)

        path, notification, tracker = self.send()
        self.post(
            path,
            {
                "MessageSid": tracker.voiceml_sid,
                "MessageStatus": "undelivered",
                "ErrorCode": "30003",
                "ErrorMessage": "no route",
            },
        )
        self.assertEqual(notification.notification_status, "bounce")
        self.assertEqual(notification.failure_type, "sms_invalid_destination")
        self.assertEqual(notification.failure_reason, "no route")
        for status in ("queued", "sending", "sent", "canceled"):
            self.post(
                path,
                {"MessageSid": tracker.voiceml_sid, "MessageStatus": status},
            )
        notification.invalidate_recordset()
        self.assertEqual(notification.notification_status, "bounce")
        self.assertEqual(notification.failure_type, "sms_invalid_destination")
        self.assertEqual(notification.failure_reason, "no route")

        path, notification, tracker = self.send()
        self.post(
            path,
            {
                "MessageSid": tracker.voiceml_sid,
                "MessageStatus": "failed",
                "ErrorCode": "39999",
                "ErrorMessage": "boom",
            },
        )
        self.assertEqual(notification.notification_status, "exception")
        self.assertEqual(notification.failure_type, "unknown")
        self.assertEqual(notification.failure_reason, "boom")
        for status in ("queued", "sending", "sent", "undelivered"):
            self.post(
                path,
                {"MessageSid": tracker.voiceml_sid, "MessageStatus": status},
            )
        notification.invalidate_recordset()
        self.assertEqual(notification.notification_status, "exception")
        self.assertEqual(notification.failure_type, "unknown")
        self.assertEqual(notification.failure_reason, "boom")

    def test_reconcile_ready_process_and_pending_receipts(self):
        trackers = self.env["sms.tracker"]
        notifications = self.env["mail.notification"]
        by_sid = {}
        for status, reply in (
            ("ready", "sending"),
            ("process", "sent"),
            ("pending", "delivered"),
        ):
            _path, notification, tracker = self.send()
            notification.notification_status = status
            notifications |= notification
            trackers |= tracker
            by_sid[tracker.voiceml_sid] = reply
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE sms_tracker SET write_date = NOW() - INTERVAL '10 minutes'"
            " WHERE id IN %s",
            [tuple(trackers.ids)],
        )

        def handler(request):
            message_sid = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
            return json_response(
                {
                    "sid": message_sid,
                    "account_sid": ACCOUNT_SID,
                    "api_version": "2010-04-01",
                    "to": CUSTOMER,
                    "from": LINE,
                    "body": "Hello",
                    "num_segments": "1",
                    "num_media": "0",
                    "direction": "outbound-api",
                    "date_created": "Fri, 11 Dec 2026 11:00:00 +0000",
                    "date_updated": "Fri, 11 Dec 2026 11:00:00 +0000",
                    "uri": f"/Messages/{message_sid}.json",
                    "status": by_sid[message_sid],
                }
            )

        with self.mock_api(handler) as requests:
            self.assertEqual(self.env["sms.tracker"]._voiceml_reconcile_receipts(), 3)
        self.assertEqual(len(requests), 3)
        self.assertEqual(
            sorted(notifications.mapped("notification_status")),
            ["pending", "process", "sent"],
        )
        self.assertEqual(
            sorted(trackers.mapped("voiceml_status")),
            ["delivered", "sending", "sent"],
        )
        delivered = trackers.filtered(lambda t: t.voiceml_status == "delivered")
        self.assertEqual(delivered.mail_notification_id.notification_status, "sent")
        self.assertTrue(
            self.env["sms.sms"]
            .sudo()
            .search([("uuid", "=", delivered.sms_uuid)])
            .to_delete
        )
