from datetime import timedelta
from unittest.mock import patch
from xml.etree import ElementTree as ET

import httpx
from psycopg2.errors import (
    DeadlockDetected,
    LockNotAvailable,
    SerializationFailure,
    UniqueViolation,
)

from odoo import fields
from odoo.exceptions import ConcurrencyError, LockError, UserError, ValidationError
from odoo.http import request as http_request
from odoo.tests import Form, new_test_user, tagged

from .common import (
    ACCOUNT_SID,
    BASE_URL,
    PROVIDER,
    VoiceMLHttpCase,
    json_response,
    sid,
)

CALLER = "+18029886911"
LINE = "+15005550006"
OTHER = "+12165280911"
SECOND_LINE = "+15005550007"
QU = sid("QU", 1)
SETTINGS = {
    "voiceml_phone_enabled": True,
    "voiceml_signing_key_sid": "SK" + "2" * 32,
    "voiceml_signing_key_secret": "test-signing-secret",
    "voiceml_phone_app_sid": "AP" + "3" * 32,
}


def tags(response):
    return [verb.tag for verb in ET.fromstring(response.text)]


def form(request):
    return dict(httpx.QueryParams(request.content.decode())) if request.content else {}


class QueueApi:
    """Provider queues, members and call status, all mutable for race tests."""

    def __init__(self):
        self.remote = None
        self.members = []
        self.requests = []
        self.call_details = {}
        self.missing = set()
        self.missing_members = set()
        self.on_member = []
        self.on_call_get = None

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
            for callback in self.on_member:
                return callback(request, call_sid)
            if call_sid in self.missing_members:
                return json_response({"message": "not found", "code": 20404}, 404)
            return json_response(
                {"call_sid": call_sid, "queue_sid": QU, "wait_time": 0, "position": 1}
            )
        if "/Members/" in path:
            return self.get_member(path)
        if "/Calls/" in path:
            call_sid = path.rsplit("/", 1)[-1].removesuffix(".json")
            if request.method == "GET" and self.on_call_get:
                self.on_call_get(call_sid)
            if call_sid in self.missing:
                return json_response({"message": "not found", "code": 20404}, 404)
            detail = self.call_details.setdefault(
                call_sid, {"sid": call_sid, "status": "in-progress"}
            )
            if request.method == "POST":
                body = form(request)
                if "Status" in body:
                    detail["status"] = body["Status"]
            return json_response(detail)
        return json_response({"message": "not found", "code": 20404}, 404)

    def get_member(self, path):
        for member in self.members:
            if path.endswith(f"/{member['call_sid']}.json"):
                return json_response(member)
        return json_response({"message": "not found", "code": 20404}, 404)


@tagged("post_install", "-at_install")
class TestQueues(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(SETTINGS)
        cls.user = new_test_user(
            cls.env,
            "vml_queue_agent",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone=OTHER,
        )
        cls.other_agent = new_test_user(
            cls.env,
            "vml_queue_agent_two",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        cls.user.voiceml_ring_browser = True
        cls.other_agent.voiceml_ring_browser = True
        cls.caller_id = cls.env["voiceml.caller.id"].create(
            {"phone": CALLER, "kind": "external"}
        )
        cls.caller_id.write({"state": "validated", "is_default": True})
        cls.Queue = cls.env["voiceml.queue"].sudo()
        cls.Entry = cls.env["voiceml.queue.call"].sudo()
        cls.Phone = cls.env["voiceml.phone.call"].sudo()
        cls.Call = cls.env["voiceml.call"]

    def identity(self, user=None):
        return (user or self.user)._voiceml_phone_identity(self.company)

    def _extension(self, username="106", user=None):
        domain = (
            self.env["voiceml.sip.domain"]
            .with_context(voiceml_sync=True)
            .create({"domain_name": "sip.example.com", "sip_registration": True})
        )
        credential_list = (
            self.env["voiceml.sip.credential.list"]
            .with_context(voiceml_sync=True)
            .create({"friendly_name": "Queue extensions"})
        )
        domain.with_context(voiceml_sync=True).write(
            {
                "register_credential_list_ids": [credential_list.id],
                "call_credential_list_ids": [credential_list.id],
            }
        )
        return (
            self.env["voiceml.sip.credential"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "credential_list_id": credential_list.id,
                    "username": username,
                    "user_id": user.id if user else False,
                }
            )
        )

    def queue(self, **values):
        values.setdefault("name", f"Support {self.Queue.search_count([]) + 1}")
        return self.Queue.create(
            {
                "company_id": self.company.id,
                "agent_ids": [(6, 0, (self.user | self.other_agent).ids)],
                **values,
            }
        )

    def number(self, queue, phone=LINE):
        number = self.env["voiceml.number"].search(
            [("phone", "=", phone), ("queue_id", "=", queue.id)], limit=1
        )
        if number:
            return number
        count = self.env["voiceml.number"].search_count([])
        return (
            self.env["voiceml.number"]
            .with_context(voiceml_sync=True)
            .create(
                {"phone": phone, "sid": sid("PN", 70 + count), "queue_id": queue.id}
            )
        )

    def inbound(self, api, call_sid, queue, caller=CALLER, to=LINE):
        number = self.number(queue, to)
        with self.mock_api(api.handler):
            response = self.post(
                "/voiceml/webhook/number",
                {"CallSid": call_sid, "From": caller, "To": number.phone},
            )
        self.assertEqual(response.status_code, 200)
        return response, self.Entry.search([("call_sid", "=", call_sid)])

    def pickup(self, api, entry, user=None):
        with self.mock_api(api.handler):
            agent = user or self.user
            self.Call.with_user(agent).action_browser_queue_pick_up(entry.id)
            return self.Call.with_user(agent).action_browser_queue_dequeue(entry.id)

    def answer_pickup(self, api, entry, browser_sid):
        """Simulate the provider's answered callback with recording off."""
        api.call_details[browser_sid] = {
            "sid": browser_sid,
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity(entry.agent_id)}",
            "status": "in-progress",
            "parent_call_sid": entry.call_sid,
        }
        with self.mock_api(api.handler):
            response = self.post(
                f"/voiceml/webhook/queue/answered/{entry.id}",
                {
                    "CallSid": browser_sid,
                    "ParentCallSid": entry.call_sid,
                },
            )
        self.assertEqual(response.status_code, 200)
        return entry.agent_call_id

    def test_cleanup_goes_company_by_company_in_batches(self):
        """One company's unreachable provider holds up nobody else."""
        queue = self.queue(max_size=5, wait_timeout=600)
        api = QueueApi()
        mine = [self.inbound(api, sid("CA", 801 + n), queue)[1] for n in range(3)]
        far_sid = "AC" + "f" * 32
        far = self.env["res.company"].create(
            {
                "name": "Far",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": far_sid,
                "voiceml_api_key": "far-key",
            }
        )
        far_queue = self.Queue.create({"name": "Far queue", "company_id": far.id})
        far_call = self.Call.sudo().create(
            {"sid": sid("CA", 890), "company_id": far.id, "direction": "inbound"}
        )
        theirs = self.Entry.create(
            {
                "queue_id": far_queue.id,
                "company_id": far.id,
                "call_id": far_call.id,
                "call_sid": far_call.sid,
                "state": "waiting",
            }
        )
        asked = []

        def handler(request):
            asked.append(request.url.path)
            if ACCOUNT_SID in request.url.path:
                raise httpx.ConnectError("unreachable", request=request)
            return json_response({"sid": far_call.sid, "status": "completed"})

        with self.mock_api(handler):
            self.Entry._cron_queue_cleanup()
        self.assertNotIn(theirs.state, ("waiting", "ringing", "active"))
        self.assertEqual([entry.state for entry in mine], ["waiting"] * 3)
        self.assertEqual(
            {path.rsplit("/", 1)[-1] for path in asked if ACCOUNT_SID in path},
            {f"{mine[0].call_sid}.json"},
            "asked about its first entry only, then left for the next run",
        )
        # a reachable provider, in batches: the oldest first
        for entry in mine:
            api.call_details[entry.call_sid] = {
                "sid": entry.call_sid,
                "status": "completed",
            }
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup(batch=2)
            self.assertEqual(
                [entry.state == "waiting" for entry in mine], [False, False, True]
            )
            self.Entry._cron_queue_cleanup(batch=2)
        self.assertFalse(any(entry.state == "waiting" for entry in mine))

    def test_an_entry_made_by_a_concurrent_request_runs_the_webhook_again(self):
        """The entry's SID is taken, by a row this transaction cannot see yet."""
        queue = self.queue(max_size=2, wait_timeout=60)
        api = QueueApi()
        number = self.number(queue)
        call = self.Call.sudo()._voiceml_log(
            self.company, sid("CA", 611), "inbound", CALLER, number.phone
        )

        def taken_elsewhere(self, vals_list):
            raise UniqueViolation()

        with (
            self.mock_api(api.handler),
            patch.object(type(self.Entry), "create", taken_elsewhere),
            self.assertRaises(ConcurrencyError),
        ):
            queue._enqueue(
                self.env,
                self.company,
                {"CallSid": call.sid, "From": CALLER},
                call,
                number=number,
            )

    def test_cleanup_reaches_a_waiting_caller_behind_long_calls(self):
        """Calls in progress cannot keep a timed-out caller from the fallback."""
        queue = self.queue(max_size=5, wait_timeout=60)
        api = QueueApi()
        active = [self.inbound(api, sid("CA", 841 + n), queue)[1] for n in range(3)]
        for entry in active:
            entry.write({"state": "active"})
        _, waiting = self.inbound(api, sid("CA", 845), queue)
        waiting.enqueued_at -= timedelta(minutes=30)
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup(batch=3)
        self.assertEqual(waiting.state, "timeout")
        self.assertTrue(
            any("/Members/" in r.url.path for r in api.requests), "sent to its fallback"
        )

    def test_enqueue_retry_wait_timeout_abandon_and_provider_results(self):
        queue = self.queue(max_size=2, wait_timeout=60)
        api = QueueApi()
        call_sid = sid("CA", 601)
        first, entry = self.inbound(api, call_sid, queue)
        retry, same = self.inbound(api, call_sid, queue)
        self.assertEqual(first.text, retry.text, "initial webhook replay is exact")
        self.assertEqual(entry, same)
        self.assertEqual(self.Entry.search_count([("call_sid", "=", call_sid)]), 1)
        enqueue = ET.fromstring(first.text).find("Enqueue")
        self.assertEqual(enqueue.text, queue._provider_name())
        self.assertEqual(
            enqueue.get("waitUrl"), f"{BASE_URL}/voiceml/webhook/queue/wait/{entry.id}"
        )
        self.assertEqual(
            enqueue.get("action"), f"{BASE_URL}/voiceml/webhook/queue/left/{entry.id}"
        )
        create = next(
            request
            for request in api.requests
            if request.method == "POST" and request.url.path.endswith("/Queues.json")
        )
        self.assertEqual(form(create)["MaxSize"], "2")
        api.members = [
            {"call_sid": call_sid, "queue_sid": QU, "wait_time": 4, "position": 1}
        ]
        with self.mock_api(api.handler):
            waiting = self.post(
                f"/voiceml/webhook/queue/wait/{entry.id}", {"CallSid": call_sid}
            )
        self.assertEqual(tags(waiting), ["Say", "Pause"])
        self.assertIn("number 1", ET.fromstring(waiting.text).find("Say").text)
        entry.enqueued_at = entry.enqueued_at - timedelta(seconds=61)
        with self.mock_api(api.handler):
            left = self.post(
                f"/voiceml/webhook/queue/left/{entry.id}",
                {"CallSid": call_sid, "QueueResult": "leave"},
            )
        self.assertEqual(tags(left), ["Say", "Hangup"])
        self.assertEqual(entry.state, "timeout")
        with self.mock_api(api.handler):
            retry = self.post(
                f"/voiceml/webhook/queue/left/{entry.id}",
                {"CallSid": call_sid, "QueueResult": "leave"},
            )
        self.assertEqual(retry.text, left.text, "fallback retry replays exact TwiML")
        other_sid = sid("CA", 602)
        _response, other = self.inbound(api, other_sid, queue)
        with self.mock_api(api.handler):
            abandoned = self.post(
                f"/voiceml/webhook/queue/left/{other.id}",
                {"CallSid": other_sid, "QueueResult": "hangup"},
            )
        self.assertEqual(tags(abandoned), ["Hangup"])
        self.assertEqual(other.state, "abandoned")
        api.remote["current_size"] = 2
        full_sid = sid("CA", 603)
        full_response, full = self.inbound(api, full_sid, queue)
        self.assertNotIn("Enqueue", tags(full_response))
        self.assertEqual(full.state, "full")
        full_retry, _again = self.inbound(api, full_sid, queue)
        self.assertEqual(full_retry.text, full_response.text)
        api.remote["current_size"] = 0
        provider_full_sid = sid("CA", 604)
        _response, provider_full = self.inbound(api, provider_full_sid, queue)
        with self.mock_api(api.handler):
            rejected = self.post(
                f"/voiceml/webhook/queue/left/{provider_full.id}",
                {"CallSid": provider_full_sid, "QueueResult": "queue-full"},
            )
        self.assertEqual(provider_full.state, "full")
        self.assertEqual(tags(rejected), ["Say", "Hangup"])
        error_sid = sid("CA", 605)
        _response, error = self.inbound(api, error_sid, queue)
        with self.mock_api(api.handler):
            failed = self.post(
                f"/voiceml/webhook/queue/left/{error.id}",
                {"CallSid": error_sid, "QueueResult": "system-error"},
            )
        self.assertEqual(error.state, "done")
        self.assertEqual(error.end_reason, "system-error")
        self.assertEqual(tags(failed), ["Say", "Hangup"])
        queue.agent_ids = [(5,)]
        nobody_sid = sid("CA", 606)
        _response, nobody = self.inbound(api, nobody_sid, queue)
        self.assertEqual(nobody.state, "done")
        self.assertEqual(nobody.end_reason, "no_agents")

    def test_single_company_form_and_independent_copy(self):
        manager = new_test_user(
            self.env,
            "vml_queue_manager",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        self.assertFalse(manager.has_group("base.group_multi_company"))
        with Form(self.Queue.with_user(manager)) as wizard:
            wizard.name = "New support"
        queue = wizard.record.sudo()
        self.assertEqual(queue.company_id, self.company)
        queue.agent_ids = [(6, 0, self.user.ids)]
        self.inbound(QueueApi(), sid("CA", 710), queue)
        duplicate = queue.copy({"name": "Second support"})
        self.assertFalse(duplicate.sid)
        self.assertNotEqual(duplicate._provider_name(), queue._provider_name())
        self.assertFalse(duplicate.entry_ids)
        self.assertEqual(queue.sid, QU)

    def test_queue_company_isolation_and_legacy_mismatch(self):
        queue = self.queue()
        _, entry = self.inbound(QueueApi(), sid("CA", 711), queue)
        other = self.env["res.company"].create({"name": "Other support"})
        agent = new_test_user(
            self.env,
            "vml_queue_b",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            company_ids=[(6, 0, other.ids)],
            company_id=other.id,
        )
        with self.assertRaises(ValidationError):
            queue.write({"company_id": other.id, "agent_ids": [(6, 0, agent.ids)]})
        self.assertEqual(queue.company_id, entry.number_id.company_id)
        # Simulate an existing database in which a queue had already moved.
        queue.flush_recordset(["company_id"])
        self.env.cr.execute(
            "UPDATE voiceml_queue SET company_id = %s WHERE id = %s",
            [other.id, queue.id],
        )
        queue.invalidate_recordset(["company_id"])
        queue.agent_ids = [(6, 0, agent.ids)]
        panel = (
            self.env["res.users"]
            .with_user(agent)
            .with_context(allowed_company_ids=other.ids)
            .voiceml_phone_queues()
        )
        self.assertEqual(panel[0]["waiting"], [])
        self.assertFalse(self.Entry._for_callback(self.company, entry.id))
        self.assertFalse(self.Entry._for_update(self.company, entry.id))
        with patch.object(type(self.env["bus.bus"]), "_sendone") as bus:
            entry._notify()
            bus.assert_not_called()
        result, leaked = self.inbound(QueueApi(), sid("CA", 712), queue)
        self.assertNotIn("Enqueue", tags(result))
        self.assertFalse(leaked)

    def test_first_arrival_notifies_agents_once_and_filters_unreachable(self):
        self.user.voiceml_ring_browser = False  # only a phone
        queue = self.queue(agent_ids=[(6, 0, self.user.ids)])
        api = QueueApi()
        _, declined = self.inbound(api, sid("CA", 713), queue)
        self.assertEqual(declined.end_reason, "no_agents")
        self.assertFalse(api.requests)
        queue.agent_ids = [(4, self.other_agent.id)]
        agent = self.env["res.users"].with_user(self.other_agent)
        self.assertFalse(agent.voiceml_phone_queues()[0]["waiting"])
        with patch.object(type(self.env["bus.bus"]), "_sendone") as bus:
            _, entry = self.inbound(api, sid("CA", 714), queue)
            self.inbound(api, entry.call_sid, queue)
        arrivals = [
            args for args, _ in bus.call_args_list if args[1] == "voiceml_phone/queue"
        ]
        self.assertEqual(len(arrivals), 2)
        self.assertEqual(
            {args[0] for args in arrivals}, set(queue.agent_ids.partner_id)
        )
        self.assertTrue(all(args[2]["state"] == "waiting" for args in arrivals))
        self.assertEqual(agent.voiceml_phone_queues()[0]["waiting"][0]["id"], entry.id)
        with self.assertRaisesRegex(UserError, "cannot take"):
            self.Call.with_user(self.user).action_browser_queue_pick_up(entry.id)
        self.other_agent.voiceml_dnd_until = fields.Datetime.now() + timedelta(hours=1)
        _, declined = self.inbound(api, sid("CA", 715), queue)
        self.assertEqual(declined.end_reason, "no_agents")

    def test_timeout_without_dequeue_or_leave_callback(self):
        queue = self.queue(wait_timeout=60)
        api = QueueApi()
        _, pending = self.inbound(api, sid("CA", 716), queue)
        _, waiting = self.inbound(api, sid("CA", 717), queue)
        calls = self.Call.with_user(self.user)
        calls.action_browser_queue_pick_up(pending.id)
        for entry in (pending, waiting):
            entry.enqueued_at -= timedelta(minutes=30)
            wait = self.post(
                f"/voiceml/webhook/queue/wait/{entry.id}", {"CallSid": entry.call_sid}
            )
            self.assertEqual(tags(wait), ["Leave"])
        self.assertFalse(queue._panel_data(self.user)["waiting"])
        self.assertEqual((pending.state, waiting.state), ("ringing", "waiting"))
        with self.assertRaisesRegex(UserError, "no longer waiting"):
            calls.action_browser_queue_dequeue(pending.id)
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
            self.Entry._cron_queue_cleanup()
        self.assertEqual((pending.state, waiting.state), ("timeout", "timeout"))
        self.assertCountEqual(
            [form(req)["Url"] for req in api.requests if "/Members/" in req.url.path],
            [
                f"{BASE_URL}/voiceml/webhook/queue/fallback/{entry.id}"
                for entry in (pending, waiting)
            ],
        )

    def test_missing_queue_recovers_once(self):
        api = QueueApi()
        queue = self.queue(sid=sid("QU", 899))
        result, entry = self.inbound(api, sid("CA", 718), queue)
        self.assertIn("Enqueue", tags(result))
        self.assertEqual(queue.sid, QU)
        self.assertEqual(entry.state, "waiting")
        self.assertEqual(
            len([r for r in api.requests if r.url.path.endswith("/Queues.json")]), 2
        )
        self.assertEqual(api.remote["friendly_name"], queue._provider_name())

    def test_queue_wait_uses_callback_and_short_deadline(self):
        queue = self.queue(wait_timeout=6)
        api = QueueApi()
        _, entry = self.inbound(api, sid("CA", 719), queue)
        url = f"/voiceml/webhook/queue/wait/{entry.id}"
        params = {
            "CallSid": entry.call_sid,
            "QueuePosition": "101",
            "QueueTime": "4",
            "AvgQueueTime": "12",
        }
        with self.mock_api(api.handler) as requests:
            wait = ET.fromstring(self.post(url, params).text)
        self.assertFalse(requests)
        self.assertIn("number 101", wait.find("Say").text)
        self.assertNotIn("estimated", wait.find("Say").text)
        self.assertEqual(wait.find("Pause").get("length"), "2")
        with self.mock_api(api.handler):
            wait = self.post(url, dict(params, QueuePosition="invalid", QueueTime="x"))
        self.assertEqual(tags(wait), ["Say", "Pause"])
        self.assertEqual(ET.fromstring(wait.text).find("Say").text, "Please hold.")
        self.assertEqual(tags(self.post(url, dict(params, QueueTime="6"))), ["Leave"])
        self.pickup(api, entry)
        entry.enqueued_at -= timedelta(seconds=2)
        dial = self.post(
            f"/voiceml/webhook/queue/agent/{entry.id}", {"CallSid": entry.call_sid}
        )
        self.assertNotIn("Dial", tags(dial))
        self.assertEqual(entry.state, "timeout")

    def test_wait_estimate_uses_recent_answers_not_abandonments(self):
        queue = self.queue()
        api = QueueApi()
        now = fields.Datetime.now()
        _, waiting = self.inbound(api, sid("CA", 720), queue)
        self.assertIsNone(queue._panel_data(self.user)["waiting"][0]["estimated_wait"])
        for i in range(4):
            _, entry = self.inbound(api, sid("CA", 721 + i), queue)
            entry.write(
                {
                    "answered_at": now - timedelta(seconds=30 * (i + 1)),
                    "enqueued_at": now - timedelta(seconds=180),
                    "state": "done",
                    "agent_id": self.user.id,
                }
            )
        _, abandoned = self.inbound(api, sid("CA", 725), queue)
        abandoned._finish("abandoned", "hangup")
        _, other = self.inbound(api, sid("CA", 726), queue)
        panel = queue._panel_data(self.user)["waiting"]
        self.assertEqual([item["estimated_wait"] for item in panel], [30, 60])
        self.assertEqual([item["position"] for item in panel], [1, 2])
        # A caller whose agent document was sent has left the provider queue:
        # no position, and the callers after them move up, as they hear it.
        waiting.write({"state": "ringing", "agent_document": "<Response/>"})
        panel = queue._panel_data(self.user)["waiting"]
        self.assertEqual(
            [(item["position"], item["estimated_wait"]) for item in panel],
            [(None, None), (1, 30)],
        )
        waiting.write({"state": "waiting", "agent_document": False})
        wait = self.post(
            f"/voiceml/webhook/queue/wait/{other.id}",
            {"CallSid": other.call_sid, "QueuePosition": "2", "AvgQueueTime": "5"},
        )
        self.assertIn("about 60 seconds", wait.text)
        queue.agent_ids = [(5,)]
        self.assertFalse(queue._pickup_interval())
        self.assertEqual(waiting.state, "waiting")

    def test_bridged_dial_without_answer_does_not_finalize_parent(self):
        queue = self.queue()
        api = QueueApi()
        for index, parent_first in enumerate((False, True)):
            _, entry = self.inbound(api, sid("CA", 727 + index), queue)
            self.pickup(api, entry)
            parent = {
                "CallSid": entry.call_sid,
                "CallStatus": "completed",
                "CallDuration": "123",
            }
            if parent_first:
                self.post("/voiceml/webhook/call-status", parent)
            for _ in range(2):
                self.post(
                    f"/voiceml/webhook/queue/agent-left/{entry.id}",
                    {
                        "CallSid": entry.call_sid,
                        "DialBridged": "true",
                        "DialCallStatus": "completed",
                        "DialCallDuration": "38",
                    },
                )
            self.assertEqual(entry.agent_duration, 38)
            self.assertEqual(entry.call_id.user_id, self.user)
            if not parent_first:
                self.assertNotEqual(entry.call_id.status, "completed")
                self.post("/voiceml/webhook/call-status", parent)
            self.assertEqual(entry.call_id.duration, 123)

    def test_extension_only_agent_can_pick_up_and_answer(self):
        agent = new_test_user(
            self.env,
            "vml_queue_extension",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_screen=False,
        )
        extension = self._extension("106", user=agent)
        agent.sudo().voiceml_extension_id = extension.id
        queue = self.queue(agent_ids=[(6, 0, agent.ids)])
        api = QueueApi()
        call_sid = sid("CA", 703)
        _response, entry = self.inbound(api, call_sid, queue)
        self.pickup(api, entry, agent)
        document = self.post(
            f"/voiceml/webhook/queue/agent/{entry.id}", {"CallSid": call_sid}
        )
        (dial,) = ET.fromstring(document.text)
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [("Sip", "sip:106@sip.example.com")],
        )
        browser_sid = sid("CA", 704)
        api.call_details[browser_sid] = {
            "sid": browser_sid,
            "account_sid": ACCOUNT_SID,
            "to": "sip:106@sip.example.com",
            "status": "in-progress",
            "parent_call_sid": call_sid,
        }
        with self.mock_api(api.handler):
            response = self.post(
                f"/voiceml/webhook/queue/answered/{entry.id}",
                {"CallSid": browser_sid, "ParentCallSid": call_sid},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(entry.agent_call_id.browser_sid, browser_sid)
        self.assertEqual(entry.state, "active")

    def test_queue_rings_browser_and_extension(self):
        agent = new_test_user(
            self.env,
            "vml_queue_browser_extension",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_screen=False,
        )
        agent.sudo().voiceml_ring_browser = True
        extension = self._extension("107", user=agent)
        agent.sudo().voiceml_extension_id = extension.id
        queue = self.queue(agent_ids=[(6, 0, agent.ids)])
        api = QueueApi()
        call_sid = sid("CA", 705)
        _response, entry = self.inbound(api, call_sid, queue)
        self.pickup(api, entry, agent)
        document = self.post(
            f"/voiceml/webhook/queue/agent/{entry.id}", {"CallSid": call_sid}
        )
        (dial,) = ET.fromstring(document.text)
        self.assertEqual([leg.tag for leg in dial], ["Client", "Sip"])
        self.assertEqual(dial[1].text, "sip:107@sip.example.com")

    def test_a_queue_call_answered_in_the_browser_is_recorded_when_always(self):
        queue = self.queue()
        api = QueueApi()
        for index, policy in enumerate(("always", "choice"), start=726):
            self.company.voiceml_browser_recording = policy
            _response, entry = self.inbound(api, sid("CA", index), queue)
            self.pickup(api, entry)
            with self.mock_api(api.handler):
                document = self.post(
                    f"/voiceml/webhook/queue/agent/{entry.id}",
                    {"CallSid": entry.call_sid},
                )
            (dial,) = ET.fromstring(document.text)
            if policy == "always":
                self.assertEqual(dial.get("record"), "record-from-answer")
                self.assertEqual(
                    dial.get("recordingStatusCallback").split("?")[0],
                    f"{BASE_URL}/voiceml/webhook/recording",
                )
            else:
                self.assertIsNone(dial.get("record"))
            entry._finish("done", "completed")

    def test_pickup_selects_the_exact_caller_and_assigns_the_log(self):
        queue = self.queue()
        api = QueueApi()
        first_sid = sid("CA", 611)
        second_sid = sid("CA", 612)
        _response, first = self.inbound(api, first_sid, queue)
        _response, second = self.inbound(api, second_sid, queue)
        calls = self.Call.with_user(self.user)
        picked = self.pickup(api, second)
        self.assertEqual(picked["state"], "ringing")
        self.assertEqual(second.state, "ringing")
        self.assertEqual(first.state, "waiting")
        dequeue = next(
            request
            for request in api.requests
            if request.method == "POST" and "/Members/" in request.url.path
        )
        self.assertTrue(dequeue.url.path.endswith(f"/{second_sid}.json"))
        self.assertFalse(dequeue.url.path.endswith(f"/{first_sid}.json"))
        with self.mock_api(api.handler):
            document = self.post(
                f"/voiceml/webhook/queue/agent/{second.id}", {"CallSid": second_sid}
            )
        count = len(api.requests)
        api.missing_members.add(second_sid)  # already dequeued: retry is a no-op
        self.assertEqual(self.pickup(api, second)["state"], "ringing")
        self.assertGreater(len(api.requests), count)
        api.missing_members.remove(second_sid)
        with self.assertRaisesRegex(UserError, "Another agent"):
            self.pickup(api, second, self.other_agent)
        dial = ET.fromstring(document.text).find("Dial")
        self.assertEqual(dial.findtext("Client/Identity"), self.identity())
        self.assertEqual(
            dial.find("Client/Parameter").attrib,
            {"name": "QueueEntry", "value": str(second.id)},
        )
        self.assertIsNone(dial.find("Queue"))
        self.assertEqual(dial.get("callerId"), CALLER)
        self.assertEqual(
            dial.get("action"),
            f"{BASE_URL}/voiceml/webhook/queue/agent-left/{second.id}",
        )
        self.assertGreater(int(dial.get("timeout")), 0)
        with self.mock_api(api.handler):
            waiting = self.post(
                f"/voiceml/webhook/queue/wait/{second.id}", {"CallSid": second_sid}
            )
        self.assertEqual(tags(waiting), ["Say", "Pause"], "late wait poll is harmless")
        browser_sid = sid("CA", 613)
        agent_call = self.answer_pickup(api, second, browser_sid)
        self.assertEqual(second.state, "active")
        self.assertEqual(agent_call.queue_entry_id, second)
        self.assertEqual(agent_call.other_sid, second_sid)
        self.assertEqual(second.call_id.user_id, self.user)
        recent = self.env["res.users"].with_user(self.user).voiceml_phone_recent()
        self.assertIn(second.call_id.id, [line["id"] for line in recent])
        self.assertEqual(first.state, "waiting", "the other waiter was not bridged")
        with self.mock_api(api.handler):
            calls.action_browser_hold(browser_sid)
        self.assertEqual(agent_call.state, "held")
        self.assertEqual(agent_call.other_sid, second_sid)

    def test_a_control_locks_the_entry_before_the_browser_row(self):
        """The order the queue's webhooks lock in: the other one deadlocks."""
        queue = self.queue()
        api = QueueApi()
        _response, entry = self.inbound(api, sid("CA", 625), queue)
        self.pickup(api, entry)
        agent_call = self.answer_pickup(api, entry, sid("CA", 626))
        self.assertEqual(agent_call.queue_entry_id, entry)
        order = []
        wait, lock = (
            type(self.Entry)._wait_for_lock,
            type(self.Phone).try_lock_for_update,
        )

        def entry_first(record):
            order.append(record._name)
            return wait(record)

        def row_then(record, **kwargs):
            order.append(record._name)
            return lock(record, **kwargs)

        with (
            patch.object(type(self.Entry), "_wait_for_lock", entry_first),
            patch.object(type(self.Phone), "try_lock_for_update", row_then),
        ):
            agent_call._lock_for_control()
        self.assertEqual(order, ["voiceml.queue.call", "voiceml.phone.call"])

    def test_control_redirects_preserve_hold_park_and_conference(self):
        queue = self.queue()
        api = QueueApi()
        call_sid = sid("CA", 621)
        _response, entry = self.inbound(api, call_sid, queue)
        self.pickup(api, entry)
        browser_sid = sid("CA", 622)
        agent_call = self.answer_pickup(api, entry, browser_sid)
        calls = self.Call.with_user(self.user)
        with self.mock_api(api.handler):
            calls.action_browser_hold(browser_sid)
        for state in ("held", "parked", "conference"):
            agent_call.state = state
            with self.mock_api(api.handler):
                response = self.post(
                    f"/voiceml/webhook/queue/agent-left/{entry.id}",
                    {
                        "CallSid": call_sid,
                        "DialBridged": "true",
                        "DialCallStatus": "completed",
                    },
                )
            self.assertEqual(tags(response), [])
            self.assertEqual(agent_call.state, state)
            self.assertEqual(entry.state, "active")

    def test_lock_contention_is_retryable_not_success(self):
        queue = self.queue()
        api = QueueApi()
        call_sid = sid("CA", 640)
        _response, entry = self.inbound(api, call_sid, queue)
        execute = type(self.env.cr).execute

        def held(cr, query, *args, **kwargs):
            # another transaction holds the entry past the wait
            if "FOR UPDATE" in str(query) and entry._table in str(query):
                raise LockNotAvailable()
            return execute(cr, query, *args, **kwargs)

        with patch.object(type(self.env.cr), "execute", held):
            with self.assertRaises(LockError):
                queue._fallback(self.env, self.company, entry)
            with self.assertRaises(LockError):
                queue._replay(self.env, entry)
            with self.assertRaises(LockError):
                queue._agent_document(self.env, self.company, entry)
            with self.assertRaises(LockError):
                self.Entry._for_update(self.company, entry.id)
        # free again: the entry is locked, waiting a little, and the work goes on
        self.assertEqual(self.Entry._for_update(self.company, entry.id), entry)

    def test_a_stale_pickup_claim_is_taken_over_and_released(self):
        queue = self.queue()
        api = QueueApi()
        _response, entry = self.inbound(api, sid("CA", 720), queue)
        first = self.Call.with_user(self.user)
        second = self.Call.with_user(self.other_agent)
        with self.mock_api(api.handler):
            # claimed, and the dequeue never comes (tab closed, network lost)
            first.action_browser_queue_pick_up(entry.id)
        self.assertEqual((entry.state, entry.agent_id), ("ringing", self.user))
        self.assertTrue(entry.claimed_at)
        with self.assertRaisesRegex(UserError, "Another agent"):
            second.action_browser_queue_pick_up(entry.id)
        entry.claimed_at = fields.Datetime.now() - timedelta(seconds=60)
        self.assertEqual(
            second.action_browser_queue_pick_up(entry.id)["state"], "ringing"
        )
        self.assertEqual(entry.agent_id, self.other_agent)
        # a claimant who can no longer take the call gives it up at once
        self.other_agent.voiceml_dnd_until = fields.Datetime.now() + timedelta(hours=1)
        self.assertTrue(entry._claim_stale())
        first.action_browser_queue_pick_up(entry.id)
        self.assertEqual(entry.agent_id, self.user)
        self.other_agent.voiceml_dnd_until = False
        # the clean-up gives an old claim back to the queue
        entry.claimed_at = fields.Datetime.now() - timedelta(seconds=60)
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(
            (entry.state, entry.agent_id), ("waiting", self.env["res.users"])
        )
        self.assertFalse(entry.claimed_at)
        # a claim whose dequeue reached the provider is never given up
        self.pickup(api, entry)
        with self.mock_api(api.handler):
            self.post(
                f"/voiceml/webhook/queue/agent/{entry.id}", {"CallSid": entry.call_sid}
            )
        entry.claimed_at = fields.Datetime.now() - timedelta(seconds=600)
        self.assertTrue(entry.agent_document)
        self.assertFalse(entry._claim_stale())
        with self.assertRaisesRegex(UserError, "Another agent"):
            second.action_browser_queue_pick_up(entry.id)

    def test_dequeue_rechecks_the_entry_under_its_lock(self):
        queue = self.queue()
        api = QueueApi()
        _response, entry = self.inbound(api, sid("CA", 721), queue)
        calls = self.Call.with_user(self.user)
        with self.mock_api(api.handler):
            calls.action_browser_queue_pick_up(entry.id)
            sent = len(api.requests)
            with (
                patch.object(
                    type(self.Entry), "_wait_for_lock", side_effect=LockError("busy")
                ),
                self.assertRaises(LockError),
            ):
                # the provider was asked first; the re-check then waits for the row
                calls.action_browser_queue_dequeue(entry.id)
        self.assertGreater(len(api.requests), sent)

    def test_a_dequeue_fetched_after_its_claim_was_released_requeues_the_caller(self):
        queue = self.queue()
        api = QueueApi()
        _response, entry = self.inbound(api, sid("CA", 724), queue)
        with self.mock_api(api.handler):
            self.Call.with_user(self.user).action_browser_queue_pick_up(entry.id)
        entry._release_claim()  # the clean-up gave up on the claim meanwhile
        with self.mock_api(api.handler):
            response = self.post(
                f"/voiceml/webhook/queue/agent/{entry.id}", {"CallSid": entry.call_sid}
            )
        self.assertEqual(tags(response), ["Enqueue"])
        self.assertEqual(entry.state, "waiting")
        self.assertFalse(entry.fallback_document)

    def test_cleanup_survives_an_entry_changed_meanwhile(self):
        queue = self.queue(wait_timeout=60)
        api = QueueApi()
        _response, first = self.inbound(api, sid("CA", 722), queue)
        _response, second = self.inbound(api, sid("CA", 723), queue)
        api.missing.update({first.call_sid, second.call_sid})  # both hung up
        apply = type(self.Entry)._cron_apply

        errors = iter([SerializationFailure(), DeadlockDetected()])

        def changed(model, entry, *args):
            if entry == first:
                # what Postgres says when a webhook committed or holds this row
                raise next(errors)
            return apply(model, entry, *args)

        with (
            patch.object(type(self.Entry), "_cron_apply", changed),
            self.mock_api(api.handler),
        ):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(first.state, "waiting", "left to the next run")
        self.assertEqual(second.state, "abandoned")
        # a deadlock with a phone webhook is left to the next run the same way
        _response, third = self.inbound(api, sid("CA", 725), queue)
        api.missing.add(third.call_sid)
        with (
            patch.object(type(self.Entry), "_cron_apply", changed),
            self.mock_api(api.handler),
        ):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(first.state, "waiting")
        self.assertEqual(third.state, "abandoned")

    def test_duplicate_gets_a_name_of_its_own(self):
        queue = self.queue(name="Sales")
        duplicate = queue.copy()
        self.assertEqual(duplicate.name, "Sales (copy)")
        self.assertNotEqual(duplicate.token, queue.token)
        self.assertFalse(duplicate.sid)

    def test_cron_fallback_retry_and_ghost_cleanup(self):
        queue = self.queue(wait_timeout=60)
        api = QueueApi()
        call_sid = sid("CA", 631)
        _response, entry = self.inbound(api, call_sid, queue)
        entry.enqueued_at = entry.enqueued_at - timedelta(seconds=61)
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(entry.state, "timeout")
        dequeue = next(
            request
            for request in api.requests
            if request.method == "POST" and "/Members/" in request.url.path
        )
        body = form(dequeue)
        self.assertEqual(
            body["Url"], f"{BASE_URL}/voiceml/webhook/queue/fallback/{entry.id}"
        )
        self.assertEqual(body["Method"], "POST")
        with self.mock_api(api.handler):
            fallback = self.post(
                f"/voiceml/webhook/queue/fallback/{entry.id}", {"CallSid": call_sid}
            )
        self.assertEqual(tags(fallback), ["Say", "Hangup"])
        with self.mock_api(api.handler):
            retry = self.post(
                f"/voiceml/webhook/queue/fallback/{entry.id}", {"CallSid": call_sid}
            )
        self.assertEqual(retry.text, fallback.text)
        # Terminal caller status and a translated provider 404 both remove ghosts.
        ghost_sid = sid("CA", 632)
        _response, ghost = self.inbound(api, ghost_sid, queue)
        api.call_details[ghost_sid] = {"sid": ghost_sid, "status": "completed"}
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(ghost.state, "abandoned")
        missing_sid = sid("CA", 633)
        _response, missing = self.inbound(api, missing_sid, queue)
        api.missing.add(missing_sid)
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(missing.state, "abandoned")
        # A ringing caller is left to the Dial timeout, not redirected by cron.
        ringing_sid = sid("CA", 634)
        _response, ringing = self.inbound(api, ringing_sid, queue)
        self.pickup(api, ringing)
        self.post(
            f"/voiceml/webhook/queue/agent/{ringing.id}", {"CallSid": ringing_sid}
        )
        self.assertTrue(ringing.agent_document)
        ringing.enqueued_at = ringing.enqueued_at - timedelta(seconds=61)
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(ringing.state, "ringing")
        with self.mock_api(api.handler):
            no_answer = self.post(
                f"/voiceml/webhook/queue/agent-left/{ringing.id}",
                {
                    "CallSid": ringing_sid,
                    "DialBridged": "false",
                    "DialCallStatus": "no-answer",
                },
            )
        self.assertEqual(tags(no_answer), ["Say", "Hangup"])
        self.assertEqual(ringing.state, "done")
        self.assertEqual(ringing.end_reason, "no-answer")

    def test_pickup_member_404_requires_proof_and_preserves_fallback(self):
        queue = self.queue()
        api = QueueApi()
        call_sid = sid("CA", 651)
        _response, entry = self.inbound(api, call_sid, queue)
        calls = self.Call.with_user(self.user)
        with self.mock_api(api.handler):
            calls.action_browser_queue_pick_up(entry.id)
        api.missing_members.add(call_sid)
        with self.mock_api(api.handler):
            with self.assertRaisesRegex(UserError, "could not dequeue"):
                calls.action_browser_queue_dequeue(entry.id)
        entry.invalidate_recordset()
        self.assertEqual(entry.state, "ringing")
        self.assertFalse(entry.agent_document)
        self.assertFalse(entry.fallback_document)

        # A fetched agent document is evidence that an earlier dequeue won.
        api.missing_members.remove(call_sid)
        with self.mock_api(api.handler):
            document = self.post(
                f"/voiceml/webhook/queue/agent/{entry.id}", {"CallSid": call_sid}
            )
        self.assertIn("Dial", document.text)
        api.missing_members.add(call_sid)
        with self.mock_api(api.handler):
            retried = calls.action_browser_queue_dequeue(entry.id)
        self.assertEqual(retried["state"], "ringing")

        # Without agent evidence, a fallback document must survive a 404.
        other_sid = sid("CA", 652)
        _response, other = self.inbound(api, other_sid, queue)
        with self.mock_api(api.handler):
            calls.action_browser_queue_pick_up(other.id)
        fallback = other.queue_id._fallback(self.env, self.company, other)
        api.missing_members.add(other_sid)
        with self.mock_api(api.handler):
            with self.assertRaisesRegex(UserError, "could not dequeue"):
                calls.action_browser_queue_dequeue(other.id)
        other.invalidate_recordset()
        self.assertEqual(other.fallback_document, fallback.decode())
        self.assertEqual(other.state, "ringing")

    def test_late_answered_callback_never_resurrects_a_terminal_entry(self):
        queue = self.queue()
        api = QueueApi()
        call_sid = sid("CA", 661)
        _response, entry = self.inbound(api, call_sid, queue)
        self.pickup(api, entry)
        browser_sid = sid("CA", 662)
        api.call_details[browser_sid] = {
            "sid": browser_sid,
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity(entry.agent_id)}",
            "status": "in-progress",
            "parent_call_sid": call_sid,
        }

        # Terminate while the answered callback is reading the provider leg.
        def timeout_during_lookup(sid_value):
            if sid_value == browser_sid:
                current = (
                    http_request.env["voiceml.queue.call"]
                    .sudo()
                    .search([("id", "=", entry.id)], limit=1)
                )
                current._finish("timeout", "timeout")

        api.on_call_get = timeout_during_lookup
        with self.mock_api(api.handler):
            late = self.post(
                f"/voiceml/webhook/queue/answered/{entry.id}",
                {"CallSid": browser_sid, "ParentCallSid": call_sid},
            )
        entry.invalidate_recordset()
        self.assertEqual(entry.state, "timeout")
        self.assertFalse(self.Phone.search([("browser_sid", "=", browser_sid)]))
        self.assertEqual(late.status_code, 204, late.text)
        api.on_call_get = None

        # A Dial action which already took the no-answer fallback also wins.
        other_sid = sid("CA", 663)
        _response, other = self.inbound(api, other_sid, queue)
        self.pickup(api, other)
        other_browser = sid("CA", 664)
        with self.mock_api(api.handler):
            no_answer = self.post(
                f"/voiceml/webhook/queue/agent-left/{other.id}",
                {
                    "CallSid": other_sid,
                    "DialBridged": "false",
                    "DialCallStatus": "no-answer",
                },
            )
        self.assertEqual(tags(no_answer), ["Say", "Hangup"])
        fallback = other.fallback_document
        with self.mock_api(api.handler):
            late = self.post(
                f"/voiceml/webhook/queue/answered/{other.id}",
                {"CallSid": other_browser, "ParentCallSid": other_sid},
            )
        other.invalidate_recordset()
        self.assertEqual(other.state, "done")
        self.assertEqual(other.end_reason, "no-answer")
        self.assertEqual(other.fallback_document, fallback)
        self.assertFalse(self.Phone.search([("browser_sid", "=", other_browser)]))
        self.assertEqual(late.status_code, 204, late.text)

    def test_cron_fallback_delivery_and_lost_response_member_404(self):
        queue = self.queue(wait_timeout=60)
        api = QueueApi()
        call_sid = sid("CA", 671)
        _response, entry = self.inbound(api, call_sid, queue)
        entry.enqueued_at = entry.enqueued_at - timedelta(seconds=61)
        delivered = []

        def deliver_fallback(request, member_sid):
            if member_sid == call_sid:
                delivered.append(
                    self.post(
                        f"/voiceml/webhook/queue/fallback/{entry.id}",
                        {"CallSid": call_sid},
                    )
                )
            return json_response(
                {
                    "call_sid": member_sid,
                    "queue_sid": QU,
                    "wait_time": 0,
                    "position": 1,
                }
            )

        api.on_member = [deliver_fallback]
        with self.mock_api(api.handler):
            self.Entry._cron_queue_cleanup()
        api.on_member = []
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0].status_code, 200)
        entry.invalidate_recordset()
        self.assertEqual(entry.state, "timeout")
        document = entry.fallback_document
        self.assertTrue(document)
        with self.mock_api(api.handler):
            replay = self.post(
                f"/voiceml/webhook/queue/fallback/{entry.id}", {"CallSid": call_sid}
            )
        self.assertEqual(replay.text, document)

        # The provider applied a dequeue and stored its fallback, but the local
        # state transition and response were lost. A member 404 is not a ghost.
        other_queue = self.queue(name="Lost response", wait_timeout=60)
        other_api = QueueApi()
        other_sid = sid("CA", 672)
        _response, other = self.inbound(
            other_api, other_sid, other_queue, to=SECOND_LINE
        )
        other.enqueued_at = other.enqueued_at - timedelta(seconds=61)
        fallback = other_queue._fallback(self.env, self.company, other).decode()
        other_api.missing_members.add(other_sid)
        with self.mock_api(other_api.handler):
            self.Entry._cron_queue_cleanup()
        other.invalidate_recordset()
        self.assertEqual(other.state, "timeout")
        self.assertNotEqual(other.state, "abandoned")
        self.assertEqual(other.fallback_document, fallback)
        with self.mock_api(other_api.handler):
            replay = self.post(
                f"/voiceml/webhook/queue/fallback/{other.id}",
                {"CallSid": other_sid},
            )
        self.assertEqual(replay.text, fallback)

    def test_control_before_answered_webhook_links_after_http(self):
        queue = self.queue()
        api = QueueApi()
        call_sid = sid("CA", 701)
        _response, entry = self.inbound(api, call_sid, queue)
        self.pickup(api, entry)
        browser_sid = sid("CA", 702)
        api.call_details[browser_sid] = {
            "sid": browser_sid,
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity(entry.agent_id)}",
            "status": "in-progress",
            "parent_call_sid": call_sid,
        }
        with self.mock_api(api.handler):
            held = self.Call.with_user(self.user).action_browser_hold(browser_sid)
        item = self.Phone.search([("browser_sid", "=", browser_sid)])
        self.assertEqual(held["id"], item.id)
        self.assertEqual(item.state, "held")
        self.assertEqual(item.queue_entry_id, entry)
        entry.invalidate_recordset()
        self.assertEqual(entry.state, "active")
        self.assertEqual(entry.agent_call_id, item)
        self.assertEqual(entry.call_id.user_id, self.user)

        # The authoritative callback may arrive after the control request;
        # it links an existing row idempotently without undoing the hold.
        with self.mock_api(api.handler):
            answered = self.post(
                f"/voiceml/webhook/queue/answered/{entry.id}",
                {"CallSid": browser_sid, "ParentCallSid": call_sid},
            )
        self.assertEqual(answered.status_code, 200)
        item.invalidate_recordset()
        entry.invalidate_recordset()
        self.assertEqual(item.state, "held")
        self.assertEqual(entry.state, "active")
        self.assertEqual(entry.agent_call_id, item)

        # Held hangup also defers a linked entry until its redirect returns.
        with self.mock_api(api.handler):
            self.Call.with_user(self.user).action_browser_hangup_held(item.id)
        item.invalidate_recordset()
        entry.invalidate_recordset()
        self.assertEqual(item.state, "done")
        self.assertEqual(entry.state, "done")

    def test_panel_expiry_leaves_ringing_to_the_provider_dial(self):
        queue = self.queue(wait_timeout=60)
        api = QueueApi()
        call_sid = sid("CA", 681)
        _response, entry = self.inbound(api, call_sid, queue)
        self.pickup(api, entry)
        entry.enqueued_at = entry.enqueued_at - timedelta(seconds=61)
        queue._panel_data(self.user)
        self.assertEqual(entry.state, "ringing")
        browser_sid = sid("CA", 682)
        agent_call = self.answer_pickup(api, entry, browser_sid)
        self.assertEqual(entry.state, "active")
        self.assertEqual(agent_call.queue_entry_id, entry)

        other_sid = sid("CA", 683)
        _response, other = self.inbound(api, other_sid, queue)
        self.pickup(api, other)
        other.enqueued_at = other.enqueued_at - timedelta(seconds=61)
        queue._panel_data(self.user)
        self.assertEqual(other.state, "ringing")
        with self.mock_api(api.handler):
            no_answer = self.post(
                f"/voiceml/webhook/queue/agent-left/{other.id}",
                {
                    "CallSid": other_sid,
                    "DialBridged": "false",
                    "DialCallStatus": "no-answer",
                },
            )
        self.assertEqual(tags(no_answer), ["Say", "Hangup"])
        self.assertEqual(other.state, "done")
        self.assertEqual(other.end_reason, "no-answer")

    def test_fallback_user_keeps_normal_browser_controls(self):
        queue = self.queue(fallback_user_id=self.other_agent.id)
        queue.agent_ids = [(5,)]
        api = QueueApi()
        call_sid = sid("CA", 691)
        response, entry = self.inbound(api, call_sid, queue)
        self.assertEqual(entry.state, "done")
        self.assertEqual(entry.end_reason, "no_agents")
        self.assertIn("Dial", tags(response))
        browser_sid = sid("CA", 692)
        api.call_details[browser_sid] = {
            "sid": browser_sid,
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity(self.other_agent)}",
            "status": "in-progress",
            "parent_call_sid": call_sid,
        }
        with self.mock_api(api.handler):
            held = self.Call.with_user(self.other_agent).action_browser_hold(
                browser_sid
            )
        item = self.Phone.search([("browser_sid", "=", browser_sid)])
        self.assertEqual(held["id"], item.id)
        self.assertEqual(item.state, "held")
        self.assertFalse(item.queue_entry_id)

    def test_queue_capacity_update_timeout_and_validation(self):
        queue = self.queue(max_size=1)
        api = QueueApi()
        first_sid = sid("CA", 641)
        _response, first = self.inbound(api, first_sid, queue)
        queue.max_size = 2
        second_sid = sid("CA", 642)
        response, second = self.inbound(api, second_sid, queue)
        self.assertIn("Enqueue", tags(response))
        updates = [
            form(request)
            for request in api.requests
            if request.method == "POST"
            and request.url.path.endswith(f"/Queues/{QU}.json")
        ]
        self.assertEqual(updates[-1]["MaxSize"], "2")
        api.remote["current_size"] = 2
        _response, full = self.inbound(api, sid("CA", 643), queue)
        self.assertEqual(full.state, "full")
        other_queue = self.queue(name="Timeout", wait_timeout=60)
        other_api = QueueApi()
        call_sid = sid("CA", 644)
        _response, entry = self.inbound(
            other_api, call_sid, other_queue, to=SECOND_LINE
        )
        entry.enqueued_at = entry.enqueued_at - timedelta(seconds=61)
        with self.assertRaisesRegex(UserError, "no longer waiting"):
            self.pickup(other_api, entry)
        self.assertEqual(entry.state, "waiting")
        with self.mock_api(other_api.handler):
            self.Entry._cron_queue_cleanup()
        self.assertEqual(entry.state, "timeout")
        self.assertEqual(first.state, "waiting")
        self.assertEqual(second.state, "waiting")
        self.assertEqual(first.number_id, second.number_id)
        with self.assertRaises(ValidationError):
            self.queue(max_size=0)
        with self.assertRaises(ValidationError):
            self.queue(wait_timeout=4)
        with self.assertRaises(ValidationError):
            self.queue(wait_timeout=601)
        self.queue(name="Minimum", wait_timeout=5)
        self.queue(name="Maximum", wait_timeout=600)
        valid = self.queue(name="Valid")
        other_company = self.env["res.company"].create({"name": "Other"})
        outsider = new_test_user(
            self.env, "vml_queue_other_company", groups="base.group_user"
        )
        outsider.write(
            {"company_ids": [(6, 0, other_company.ids)], "company_id": other_company.id}
        )
        with self.assertRaises(ValidationError):
            valid.agent_ids = [(6, 0, outsider.ids)]
