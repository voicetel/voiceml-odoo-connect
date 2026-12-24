from xml.etree import ElementTree as ET

import httpx

from odoo.tests import new_test_user, tagged

from .common import VoiceMLHttpCase, json_response, sid

CALLER = "+18029886911"
LINE = "+15005550006"
OTHER = "+12165280911"
QU = sid("QU", 1)
SETTINGS = {
    "voiceml_phone_enabled": True,
    "voiceml_signing_key_sid": "SK" + "2" * 32,
    "voiceml_signing_key_secret": "test-signing-secret",
    "voiceml_phone_app_sid": "AP" + "3" * 32,
}


def form(request):
    return dict(httpx.QueryParams(request.content.decode())) if request.content else {}


def tags(response):
    return [verb.tag for verb in ET.fromstring(response.text)]


class QueueApi:
    """The provider endpoints a queued pickup and its Dial action call."""

    def __init__(self):
        self.remote = None
        self.requests = []

    def handler(self, request):
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/Queues.json"):
            if request.method == "GET":
                return json_response(
                    {
                        "queues": [self.remote] if self.remote else [],
                        "next_page_uri": None,
                    }
                )
            body = form(request)
            self.remote = {
                "sid": QU,
                "friendly_name": body["FriendlyName"],
                "current_size": 0,
                "max_size": int(body.get("MaxSize", 1000)),
                "average_wait_time": 0,
            }
            return json_response(self.remote)
        if path.endswith(f"/Queues/{QU}.json"):
            if request.method == "POST":
                body = form(request)
                if "MaxSize" in body:
                    self.remote["max_size"] = int(body["MaxSize"])
            return json_response(self.remote)
        if "/Members/" in path and request.method == "POST":
            call_sid = path.rsplit("/", 1)[-1].removesuffix(".json")
            return json_response(
                {"call_sid": call_sid, "queue_sid": QU, "wait_time": 0, "position": 1}
            )
        if "/Calls/" in path:
            call_sid = path.rsplit("/", 1)[-1].removesuffix(".json")
            detail = {"sid": call_sid, "status": "in-progress"}
            if request.method == "POST":
                body = form(request)
                if "Status" in body:
                    detail["status"] = body["Status"]
            return json_response(detail)
        return json_response({"message": "not found", "code": 20404}, 404)


@tagged("post_install", "-at_install")
class TestQueueCallerHangup(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(SETTINGS)
        cls.user = new_test_user(
            cls.env,
            "vml_queue_abandon_agent",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone=OTHER,
        )
        cls.fallback = new_test_user(
            cls.env,
            "vml_queue_abandon_fallback",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        cls.user.voiceml_ring_browser = True
        caller_id = cls.env["voiceml.caller.id"].create(
            {"phone": CALLER, "kind": "external"}
        )
        caller_id.write({"state": "validated", "is_default": True})
        cls.Queue = cls.env["voiceml.queue"].sudo()
        cls.Entry = cls.env["voiceml.queue.call"].sudo()
        cls.Call = cls.env["voiceml.call"]

    def test_caller_hangup_while_agent_rings_abandons_without_fallback(self):
        queue = self.Queue.create(
            {
                "name": "Support abandon",
                "company_id": self.company.id,
                "agent_ids": [(6, 0, self.user.ids)],
                "fallback_user_id": self.fallback.id,
                "wait_timeout": 60,
            }
        )
        number = (
            self.env["voiceml.number"]
            .with_context(voiceml_sync=True)
            .create({"phone": LINE, "sid": sid("PN", 375), "queue_id": queue.id})
        )
        api = QueueApi()
        call_sid = sid("CA", 375)
        with self.mock_api(api.handler):
            response = self.post(
                "/voiceml/webhook/number",
                {"CallSid": call_sid, "From": CALLER, "To": number.phone},
            )
        self.assertEqual(response.status_code, 200)
        entry = self.Entry.search([("call_sid", "=", call_sid)])
        self.assertEqual(entry.state, "waiting")

        with self.mock_api(api.handler):
            self.Call.with_user(self.user).action_browser_queue_pick_up(entry.id)
            self.Call.with_user(self.user).action_browser_queue_dequeue(entry.id)
        self.assertEqual(entry.state, "ringing")
        self.assertFalse(entry.call_id.user_id)

        with self.mock_api(api.handler):
            left = self.post(
                f"/voiceml/webhook/queue/agent-left/{entry.id}",
                {
                    "CallSid": call_sid,
                    "DialBridged": "false",
                    "DialCallStatus": "no-answer",
                    "CallStatus": "completed",
                },
            )
        self.assertEqual(left.status_code, 200)
        self.assertEqual(tags(left), [])
        entry.invalidate_recordset()
        self.assertEqual(entry.state, "abandoned")
        self.assertEqual(entry.end_reason, "hangup")
        self.assertFalse(entry.call_id.user_id)
        self.assertFalse(entry.fallback_document)
