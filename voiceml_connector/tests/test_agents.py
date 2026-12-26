import json
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest import TestCase
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from voiceml.webhooks import compute_signature

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import mute_logger, new_test_user, tagged

from ..models.voiceml_agent import TOOL_SCHEMAS
from ..models.voiceml_relay import (
    BINDING_KEY,
    BINDING_SINCE,
    CONNECTION_TYPE_KEY,
    LEASE_GRACE,
    PROVIDER_SESSION_KEY,
    RECONNECT_ATTEMPT_KEY,
    SESSION_KEY,
)
from ..tools import profile
from .common import (
    API_KEY,
    BASE_URL,
    PROVIDER,
    VoiceMLCase,
    VoiceMLHttpCase,
    json_response,
    sid,
)

ACTIVE = profile.PROFILES[PROVIDER]
CALLER = "+15005550100"
LINE = "+15005550006"
RELAY = "wss://relay.example.com"
FIRST, SECOND = "a" * 32, "b" * 32  # two relay sockets
PROVIDER_SESSION = "VX" + "1" * 32  # the provider's logical session
OTHER_PROVIDER_SESSION = "VX" + "2" * 32
DUE = f"{datetime.now().year + 1}-12-25"  # always in the future
UTC = ZoneInfo("UTC")
TOOLS = (
    "find_contact",
    "update_contact",
    "create_record",
    "schedule_callback",
    "log_note",
    "transfer",
    "end_call",
)
GATED = tuple(
    tool
    for tool, flag in (
        ("press_keys", "send_digits"),
        ("switch_language", "language_switch"),
    )
    if ACTIVE[flag]
)
CONSENT = {
    "voiceml_ai_consent": "written",
    "voiceml_ai_consent_source": "signed web form",
    "voiceml_ai_consent_date": "2026-01-01 10:00:00",
    "voiceml_ai_consent_scope": "appointment reminders",
}


@contextmanager
def at(hour, minute=0):
    """Freeze the clock res_partner reads, on 2026-12-11 UTC."""
    fixed = datetime(2026, 12, 11, hour, minute, tzinfo=UTC)
    with patch("odoo.addons.voiceml_connector.models.res_partner.datetime") as clock:
        clock.now.return_value = fixed
        yield fixed


def moment(hour, minute=0):
    return datetime(2026, 12, 11, hour, minute, tzinfo=UTC)


def no_provider_call(request):
    raise AssertionError(f"no provider call expected, got {request.url.path}")


class AgentSetup:
    @classmethod
    def _agent_setup(cls):
        cls.company.write(
            {
                "voiceml_relay_url": RELAY,
                "voiceml_llm_url": "https://llm.example.com/v1",
                "voiceml_llm_model": "test-model",
                "voiceml_llm_key": "llm-secret",
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Caller Co", "phone": CALLER}
        )
        cls.user = new_test_user(
            cls.env,
            "vml_agent_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        cls.target = new_test_user(
            cls.env,
            "vml_agent_target",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
        )
        cls.outsider = new_test_user(
            cls.env, "vml_agent_outsider", groups="base.group_user"
        )
        cls.number = cls.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 1)}
        )
        tools = cls.env["voiceml.agent.tool"]
        cls.agent = cls.env["voiceml.agent"].create(
            {
                "name": "Support",
                "tool_ids": [Command.set(tools.search([("key", "in", TOOLS)]).ids)],
                # the outsider is a handoff target without a phone
                "handoff_user_ids": [Command.set([cls.target.id, cls.outsider.id])],
            }
        )
        cls.relay_user = cls.env.ref("voiceml_connector.user_voiceml_relay")
        # the calls these tests make without a relay secret count as logged
        # before the upgrade that gave calls one (see the binding test)
        cls.env["ir.config_parameter"].sudo().set_str(
            BINDING_SINCE, "2999-01-01 00:00:00"
        )

    def relay(self, session=None, **context):
        """The relay's calls, with optional socket and provider identities."""
        relay = self.env["voiceml.call"].with_user(self.relay_user)
        if session is not None:
            context[SESSION_KEY] = session
        return relay.with_context(**context) if context else relay

    def run_postcommit(self):
        """Run callbacks explicitly in Odoo's transaction test cursor."""
        self.env.cr.postcommit.run()

    def agent_call(self, n=1, **values):
        return self.env["voiceml.call"].create(
            {
                "sid": sid("CA", n),
                "company_id": self.company.id,
                "direction": "inbound",
                "agent_id": self.agent.id,
                **values,
            }
        )

    def tool(self, name, args, call_sid=None, session=None):
        """Run one tool as the relay on the agent call ``n``."""
        relay = self.relay(session)
        return relay.voiceml_relay_tool(call_sid or sid("CA", 1), name, args)

    def consent(self, **values):
        self.partner.write({**CONSENT, "voiceml_ai_consent_revoked": False, **values})


@tagged("post_install", "-at_install")
class TestAgents(AgentSetup, VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._agent_setup()

    def refused(self, message):
        with (
            self.mock_api(no_provider_call),
            self.assertRaisesRegex(UserError, message),
        ):
            self.partner.with_user(self.user).voiceml_agent_call(self.agent)

    def test_agent_validation(self):
        for value in ("english", "en_US!", "e", "en-"):
            with self.assertRaises(ValidationError, msg=value):
                self.agent.language = value
        for value in (
            "Hello there",
            "x" * 501,
            "You are through to Bob",
            "Hello, how can I assist you?",  # an assistant, but not said to be an AI
            "Bonjour, j'ai bien reçu votre appel.",  # "ai" inside French
        ):
            with self.assertRaises(ValidationError, msg=value):
                self.agent.welcome_greeting = value
        for value in ("fr-FR", "pt-BR", "zh"):
            self.agent.language = value
        for value in (
            "Vous parlez à un assistant virtuel.",
            "Sie sprechen mit einem KI-Assistenten.",
            "AIアシスタントです。",
            "Hablas con una inteligencia artificial.",
            "This call is handled by AI.",
        ):
            self.agent.welcome_greeting = value
        for field, bad in (
            ("voice", "v" * 101),
            ("system_prompt", "  "),
            ("system_prompt", "x" * 20001),
            ("max_duration", 9),
            ("max_duration", 14401),
            ("max_turns", 0),
            ("max_turns", 101),
            ("call_start", 25),
            ("call_end", -1),
            ("speech_timeout", 599),
            ("speech_timeout", 5001),
            ("speech_timeout", -1),
        ):
            with self.assertRaises(ValidationError, msg=f"{field}={bad}"):
                self.agent[field] = bad
        with self.assertRaises(ValueError):
            self.agent.call_timezone = "Mars/Planet"
        for field, good in (
            ("max_duration", 14400),
            ("max_turns", 100),
            ("call_start", 24),
            ("call_end", 0),
            ("speech_timeout", 0),
            ("speech_timeout", 600),
            ("speech_timeout", 5000),
        ):
            self.agent[field] = good

    def test_tool_follows_provider(self):
        tool = self.env.ref
        for name in ("press_keys", "switch_language"):
            link = [Command.link(tool(f"voiceml_connector.tool_{name}").id)]
            if name in GATED:
                self.agent.tool_ids = link
            else:
                with (
                    self.assertRaisesRegex(ValidationError, "provider"),
                    self.cr.savepoint(),
                ):
                    self.agent.tool_ids = link
        self.env.invalidate_all()
        self.assertEqual(len(self.agent.tool_ids), len(TOOLS) + len(GATED))

    def test_form_shows_what_the_provider_honours(self):
        flags = ["honours_interruptible", "honours_speech_timeout"]
        for honoured, expected in (
            (["url", "interruptible"], (True, False)),
            (["url", "speechTimeout"], (False, True)),
            (["url"], (False, False)),
            ("*", (True, True)),
        ):
            with self.subTest(honoured=honoured):
                with patch.dict(ACTIVE, {"relay_attributes": honoured}):
                    self.agent.invalidate_recordset(flags)
                    self.assertEqual(
                        (
                            self.agent.honours_interruptible,
                            self.agent.honours_speech_timeout,
                        ),
                        expected,
                    )
        self.agent.invalidate_recordset(flags)

    def test_tool_schema_keywords(self):
        # the relay validates with a fixed keyword set; the schemas Odoo sends
        # must stay inside it or the relay will refuse every tool call
        allowed = {
            "type",
            "required",
            "properties",
            "additionalProperties",
            "minLength",
            "maxLength",
            "pattern",
            "minimum",
            "title",
            "description",
        }

        def walk(schema):
            for key, value in schema.items():
                self.assertIn(key, allowed)  # every schema key is a keyword
                if key == "properties":
                    for prop in value.values():
                        walk(prop)
                elif isinstance(value, dict):
                    walk(value)

        for schema in TOOL_SCHEMAS.values():
            walk(schema)

    def test_record_target(self):
        self.agent.target_model_id = self.env["ir.model"]._get("res.partner")
        fields_map = dict(self.env["res.partner"]._fields)
        mapping = self.agent._voiceml_record_mapping
        self.assertEqual(mapping(fields_map), ("comment", "parent_id"))
        for missing in ("name", "comment", "parent_id"):
            self.assertIsNone(
                mapping({k: v for k, v in fields_map.items() if k != missing}), missing
            )
        self.agent.target_defaults = "{'company_id': 1}"
        with self.assertRaises(ValidationError):
            self.agent.target_defaults = "os.system('true')"

    def test_agent_twiml(self):
        root = ET.fromstring(self.agent._voiceml_twiml())
        connect, relay = root[0], root[0][0]
        self.assertEqual(root.tag, "Response")
        self.assertEqual(connect.tag, "Connect")
        self.assertEqual(
            connect.get("action"),
            f"{BASE_URL}/voiceml/webhook/agent/{self.agent.id}/done",
        )
        self.assertEqual(relay.tag, "ConversationRelay")
        self.assertEqual(relay.get("url"), f"{RELAY}/ws/{self.company.id}")
        self.assertEqual(
            (relay.get("language"), relay.get("dtmfDetection")),
            ("en-US", "true"),
        )
        self.assertEqual(relay.get("welcomeGreeting"), self.agent.welcome_greeting)
        always = {"url", "language", "welcomeGreeting", "dtmfDetection"}
        honoured = ACTIVE["relay_attributes"]
        sent = honoured == "*" or "interruptible" in honoured
        reconnect = honoured == "*" or "applicationReconnect" in honoured
        self.assertEqual(
            set(relay.keys()),
            always
            | ({"interruptible"} if sent else set())
            | ({"applicationReconnect"} if reconnect else set()),
        )
        self.assertEqual(
            relay.get("applicationReconnect"), "true" if reconnect else None
        )
        self.agent.write(
            {"voice": "alloy", "speech_timeout": 1200, "tts_provider": "Google"}
        )
        relay = ET.fromstring(self.agent._voiceml_twiml())[0][0]
        self.assertEqual(relay.get("voice"), "alloy")
        self.assertEqual(
            "speechTimeout" in relay.attrib,
            honoured == "*" or "speechTimeout" in honoured,
        )
        self.assertEqual(
            "ttsProvider" in relay.attrib, ACTIVE["provider_attributes"] == "per_call"
        )
        # both default profiles set the speech providers per call
        self.assertEqual(relay.get("ttsProvider"), "Google")
        self.agent.write({"transcription_provider": "Deepgram"})
        relay = ET.fromstring(self.agent._voiceml_twiml())[0][0]
        self.assertEqual(relay.get("transcriptionProvider"), "Deepgram")
        self.agent.write(
            {
                "speech_timeout": 0,
                "tts_provider": False,
                "transcription_provider": False,
            }
        )
        self.assertNotIn("CA", ET.tostring(connect).decode(), "no call data")
        self.company.voiceml_relay_url = False
        with self.assertRaisesRegex(UserError, "relay URL"):
            self.agent._voiceml_twiml()
        self.company.voiceml_relay_url = RELAY

    def test_calling_window(self):
        agent, partner = self.agent, self.partner
        for hour, minute, open_ in (
            (12, 0, True),
            (9, 0, True),
            (16, 59, True),
            (17, 0, False),
            (18, 0, False),
            (8, 59, False),
        ):
            self.assertEqual(
                agent._voiceml_window_open(partner, moment(hour, minute)),
                open_,
                f"{hour}:{minute:02d}",
            )
        # a contact's timezone is its creator's by default, so it does not count
        partner.tz = "America/New_York"
        self.assertTrue(agent._voiceml_window_open(partner, moment(13, 0)))
        self.assertFalse(agent._voiceml_window_open(partner, moment(18, 0)))
        # until the agent is told that contacts' timezones are maintained
        agent.call_use_partner_tz = True
        self.assertTrue(agent._voiceml_window_open(partner, moment(14, 30)))
        self.assertFalse(agent._voiceml_window_open(partner, moment(13, 0)))
        partner.tz = False
        self.assertTrue(agent._voiceml_window_open(partner, moment(13, 0)))
        agent.write({"call_start": 22, "call_end": 6})
        for hour, open_ in ((23, True), (12, False), (5, True), (6, False)):
            self.assertEqual(
                agent._voiceml_window_open(partner, moment(hour)), open_, f"{hour}h"
            )
        agent.write({"call_start": 0, "call_end": 0})
        self.assertTrue(agent._voiceml_window_open(partner, moment(3)))
        partner.tz = "Europe/Brussels"
        self.assertTrue(agent._voiceml_window_open(partner, moment(3)))
        # an unusable zone cannot be stored; should one ever be read, stay closed
        with patch(
            "odoo.addons.voiceml_connector.models.voiceml_agent.ZoneInfo",
            side_effect=ZoneInfoNotFoundError,
        ):
            self.assertFalse(agent._voiceml_window_open(partner, moment(3)))

    def test_outbound_agent_call(self):
        self.consent()
        created = []

        def handler(request):
            created.append(httpx.QueryParams(request.content.decode()))
            return json_response(
                {"sid": sid("CA", 8 + len(created)), "status": "queued"}
            )

        with at(12), self.mock_api(handler) as requests:
            call = self.partner.with_user(self.user).voiceml_agent_call(self.agent)
        form = created[0]
        self.assertEqual(len(requests), 1)
        self.assertEqual((form["To"], form["From"]), (CALLER, LINE))
        self.assertEqual(form["MachineDetection"], "Enable")
        self.assertEqual(form["TimeLimit"], "600")
        self.assertEqual(
            form["StatusCallback"], f"{BASE_URL}/voiceml/webhook/call-status"
        )
        self.assertEqual(
            form.get_list("StatusCallbackEvent"), ["answered", "completed"]
        )
        # the verdict is asked for on its own callback, the documented route
        self.assertEqual(
            (form["AsyncAmd"], form["AsyncAmdStatusCallback"]),
            ("true", f"{BASE_URL}/voiceml/webhook/amd"),
        )
        self.assertNotIn("Record", form)
        root = ET.fromstring(form["Twiml"])
        connect = root[0]
        self.assertEqual((root.tag, connect.tag), ("Response", "Connect"))
        self.assertEqual(connect[0].tag, "ConversationRelay")
        # the call's relay secret, made before the call and kept on its log
        binding = call.sudo().relay_binding
        self.assertRegex(binding, r"^[0-9a-f]{64}$")
        self.assertEqual(
            connect[0].get("url"), f"{RELAY}/ws/{self.company.id}?t={binding}"
        )
        self.assertEqual(
            (call.direction, call.partner_id, call.user_id, call.agent_id),
            ("outbound", self.partner, self.user, self.agent),
        )
        self.assertEqual((call.from_number, call.to_number), (LINE, CALLER))
        # a validated default caller ID is preferred over the first synced number
        did = self.env["voiceml.caller.id"].create(
            {"phone": "+15005550007", "kind": "did"}
        )
        did.write({"state": "validated", "is_default": True})
        self.agent.max_duration = 120
        with at(12), self.mock_api(handler):
            second = self.partner.with_user(self.user).voiceml_agent_call(self.agent)
        self.assertEqual(
            (created[1]["From"], created[1]["TimeLimit"]),
            ("+15005550007", "120"),
        )
        self.assertEqual(second.from_number, "+15005550007")

    def test_outbound_refusals(self):
        for field in CONSENT:
            self.consent(**{field: "  " if field.endswith("source") else False})
            self.refused("consent")
        self.consent(voiceml_ai_consent_revoked="2026-02-01 00:00:00")
        self.refused("consent")
        self.consent(voiceml_ai_consent_date="2026-12-11 13:00:00")
        with at(12):
            self.refused("future")
        self.consent()
        with at(20):
            self.refused("calling window")
        self.partner.tz = "America/New_York"
        self.agent.call_use_partner_tz = True
        with at(13):
            self.refused("calling window")
        self.agent.call_use_partner_tz = False
        self.partner.tz = False
        self.partner.company_id = self.env["res.company"].create({"name": "Far"})
        with (
            at(12),
            self.mock_api(no_provider_call),
            self.assertRaisesRegex(AccessError, "top-secret"),
        ):
            self.partner.with_user(self.user).voiceml_agent_call(self.agent)
        self.partner.company_id = False
        self.agent.active = False
        with at(12):
            self.refused("active agent")
        self.agent.active = True
        self.partner.phone = "abc"
        with at(12):
            self.refused("E.164")
        self.partner.phone = CALLER
        self.number.with_context(voiceml_sync=True).ignored = True
        with at(12):
            self.refused("Sync a number")
        self.number.with_context(voiceml_sync=True).ignored = False
        param = self.env["ir.config_parameter"].sudo()
        param.set_str("web.base.url", "http://odoo.example.com")
        with at(12):
            self.refused("https base URL")
        param.set_str("web.base.url", BASE_URL)
        self.company.voiceml_relay_url = False
        with at(12):
            self.refused("relay URL")
        self.company.voiceml_relay_url = RELAY
        with (
            self.mock_api(no_provider_call),
            self.assertRaisesRegex(AccessError, "VoiceML users"),
        ):
            self.partner.with_user(self.outsider).voiceml_agent_call(self.agent)
        self.assertFalse(self.env["voiceml.call"].search([]))

    def test_agent_call_from_partner(self):
        self.consent()
        action = self.partner.with_user(self.user).action_voiceml_agent_call()
        self.assertEqual(action["res_model"], "voiceml.agent")
        opened = self.agent.with_user(self.user).with_context(
            voiceml_partner_id=self.partner.id
        )
        with (
            at(12),
            self.mock_api(
                lambda request: json_response({"sid": sid("CA", 9), "status": "queued"})
            ),
        ):
            self.assertEqual(opened.action_call_partner()["res_model"], "voiceml.call")
        self.assertEqual(self.env["voiceml.call"].search([]).agent_id, self.agent)
        with self.assertRaisesRegex(UserError, "from a contact"):
            self.agent.with_user(self.user).action_call_partner()

    def test_machine_answer(self):
        updates = []

        def handler(request):
            updates.append(
                (request.url.path, httpx.QueryParams(request.content.decode()))
            )
            return json_response({"sid": sid("CA", 21), "status": "completed"})

        call = self.agent_call(21, direction="outbound")
        with self.mock_api(handler) as requests:
            call._voiceml_status(
                {"CallStatus": "in-progress", "AnsweredBy": "machine_end_beep"}
            )
            call._voiceml_status({"CallStatus": "in-progress", "AnsweredBy": "fax"})
            call._voiceml_status({"CallStatus": "completed", "CallDuration": "4"})
        self.assertEqual((call.agent_outcome, call.status), ("machine", "completed"))
        self.assertEqual(len(requests), 1, "one hang-up")
        self.assertIn(f"/Calls/{sid('CA', 21)}", updates[0][0])
        self.assertEqual(updates[0][1]["Status"], "completed")
        human = self.agent_call(22, direction="outbound")
        plain = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 23),
                "company_id": self.company.id,
                "direction": "inbound",
            }
        )
        with self.mock_api(handler) as requests:
            human._voiceml_status({"CallStatus": "in-progress", "AnsweredBy": "human"})
            plain._voiceml_status(
                {"CallStatus": "in-progress", "AnsweredBy": "machine_end_silence"}
            )
        self.assertFalse(requests, "a person and a non-agent call are left alone")
        self.assertFalse(human.agent_outcome)
        # a session that was only disconnected has not said how the call ended
        dropped = self.agent_call(
            25, direction="outbound", agent_outcome="disconnected"
        )
        with self.mock_api(handler) as requests:
            dropped._voiceml_status(
                {"CallStatus": "in-progress", "AnsweredBy": "machine_start"}
            )
        self.assertEqual((dropped.agent_outcome, len(requests)), ("machine", 1))
        broken = self.agent_call(24, direction="outbound")
        with (
            self.mock_api(lambda request: json_response({"message": "down"}, 500)),
            self.assertLogs("odoo.addons.voiceml_connector", "ERROR"),
        ):
            broken._voiceml_status(
                {"CallStatus": "in-progress", "AnsweredBy": "machine_end_other"}
            )
        self.assertEqual(broken.agent_outcome, "machine", "still logged")


@tagged("post_install", "-at_install")
class TestAgentWebhooks(AgentSetup, VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._agent_setup()

    def call(self, path, **params):
        response = self.post(path, params)
        self.assertEqual(response.status_code, 200, response.text)
        return ET.fromstring(response.content)

    def inbound(self, n=1):
        return self.call(
            "/voiceml/webhook/number",
            CallSid=sid("CA", n),
            From=CALLER,
            To=LINE,
            Direction="inbound",
        )

    def test_amd_callback(self):
        updates = []

        def handler(request):
            updates.append(request.url.path)
            return json_response({"sid": sid("CA", 31), "status": "completed"})

        call = self.agent_call(31, direction="outbound")
        plain = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 32),
                "company_id": self.company.id,
                "direction": "inbound",
            }
        )
        with self.mock_api(handler):
            for call_sid, answered in (
                (sid("CA", 31), "human"),
                (sid("CA", 32), "machine_start"),  # not an agent call
                (sid("CA", 33), "machine_start"),  # unknown
                (sid("CA", 31), "machine_start"),
                (sid("CA", 31), "fax"),  # a repeated verdict changes nothing
            ):
                response = self.post(
                    "/voiceml/webhook/amd",
                    {"CallSid": call_sid, "AnsweredBy": answered},
                )
                self.assertEqual(response.status_code, 204)
            bad = self.post(
                "/voiceml/webhook/amd",
                {"CallSid": sid("CA", 31), "AnsweredBy": "fax"},
                signature="bad",
            )
        self.assertEqual(bad.status_code, 403)
        self.assertEqual((call.agent_outcome, plain.agent_outcome), ("machine", False))
        self.assertEqual(len(updates), 1, "one hang-up, for the agent call only")

    def test_agent_twiml_honours_the_profile_list(self):
        limited = {"relay_attributes": ["language"], "provider_attributes": "per_call"}
        self.agent.voice = "Polly.Joanna"
        with patch.dict(ACTIVE, limited):
            relay = ET.fromstring(self.agent._voiceml_twiml())[0][0]
        self.assertEqual(
            sorted(relay.attrib), ["dtmfDetection", "language", "url"], relay.attrib
        )

    def test_agent_without_relay_url_is_polite(self):
        self.number.with_context(voiceml_sync=True).agent_id = self.agent
        self.company.voiceml_relay_url = False
        root = self.inbound()
        self.assertEqual([e.tag for e in root], ["Say", "Hangup"])

    def test_consent_is_tracked(self):
        for name, field in self.env["res.partner"]._fields.items():
            if name.startswith("voiceml_ai_consent"):
                self.assertTrue(field.tracking, name)

    def test_number_to_agent(self):
        self.number.with_context(voiceml_sync=True).agent_id = self.agent
        root = self.inbound()
        relay = root[0][0]
        binding = (
            self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))]).sudo()
        ).relay_binding
        self.assertRegex(binding, r"^[0-9a-f]{64}$", "the call's relay secret")
        self.assertEqual(
            (root.tag, root[0].tag, relay.tag, relay.get("url")),
            (
                "Response",
                "Connect",
                "ConversationRelay",
                f"{RELAY}/ws/{self.company.id}?t={binding}",
            ),
        )
        self.assertNotIn("CA", ET.tostring(root).decode())
        # a retried webhook gets the same secret
        self.assertEqual(self.inbound()[0][0].get("url"), relay.get("url"))
        call = self.env["voiceml.call"].search([])
        self.assertEqual(
            (call.direction, call.agent_id, call.partner_id),
            ("inbound", self.agent, self.partner),
        )
        self.inbound()
        self.assertEqual(self.env["voiceml.call"].search_count([]), 1)
        with self.assertRaises(ValidationError):
            self.number.user_id = self.user
        far = self.env["res.company"].create({"name": "Far Co"})
        with self.assertRaises(ValidationError):
            self.number.agent_id = self.env["voiceml.agent"].create(
                {"name": "Far", "company_id": far.id}
            )
        self.agent.active = False
        self.assertEqual([el.tag for el in self.inbound(2)], ["Say", "Hangup"])
        self.agent.active = True
        self.assertEqual(
            [el.tag for el in self.call("/voiceml/webhook/number", CallSid="bad")],
            ["Say", "Hangup"],
        )
        self.assertEqual(
            self.env["voiceml.call"].search([]).mapped("sid"),
            [sid("CA", 2), sid("CA", 1)],
        )

    def test_agent_done(self):
        self.number.with_context(voiceml_sync=True).agent_id = self.agent
        self.inbound()
        call = self.env["voiceml.call"].search([])
        path = f"/voiceml/webhook/agent/{self.agent.id}/done"
        response = self.post(path, {"CallSid": sid("CA", 1)}, signature="bad")
        self.assertEqual((response.status_code, response.text), (403, ""))
        handoff = {
            "CallSid": sid("CA", 1),
            "SessionStatus": "ended",
            "HandoffData": json.dumps(
                {"action": "transfer", "user_id": self.target.id}
            ),
        }
        root = self.call(path, **handoff)
        dial, number = root[0], root[0][0]
        self.assertEqual((dial.tag, number.tag), ("Dial", "Number"))
        self.assertEqual(number.text, "+15005550200")
        self.assertEqual(
            number.get("url"), f"{BASE_URL}/voiceml/webhook/screen/{self.target.id}"
        )
        self.assertEqual(
            dial.get("action"), f"{BASE_URL}/voiceml/webhook/dial/{self.target.id}"
        )
        self.assertEqual(call.handoff_target_id, self.target)
        far = self.env["res.company"].create({"name": "Far"})
        stranger = new_test_user(
            self.env,
            "vml_agent_stranger",
            groups="base.group_user",
            company_id=far.id,
            company_ids=far.ids,
            voiceml_phone="+15005550299",
        )
        self.agent.handoff_user_ids = [Command.link(stranger.id)]
        refused = [
            {"action": "transfer", "user_id": self.outsider.id},  # no phone
            {"action": "transfer", "user_id": stranger.id},  # another company
            {"action": "transfer", "user_id": self.user.id},  # not a target
            {"action": "transfer"},  # no target
            {"action": "transfer", "user_id": str(self.target.id)},
            {"action": "transfer", "user_id": 0},
            {"action": "transfer", "user_id": 999},
            {"action": "call", "user_id": self.target.id},
            {"action": "hangup"},
            {"action": "transfer", "user_id": self.target.id, "extra": 1},
            [],
            {"user_id": self.target.id},
            {"action": "transfer", "user_id": self.target.id, "extra": None},
        ]
        for data in [
            *refused,
            "{not json",
            "[" * 400,
            json.dumps(refused[0]) + "x" * 1600,
        ]:
            with self.subTest(data=str(data)[:60]):
                call.handoff_target_id = False
                root = self.call(path, **{**handoff, "HandoffData": data})
                self.assertEqual(
                    [(el.tag, el.text) for el in root],
                    [("Say", "Thank you for calling, goodbye."), ("Hangup", None)],
                )
                self.assertFalse(call.handoff_target_id)
        failed = {
            **handoff,
            "SessionStatus": "failed",
            "ErrorCode": "64102",
            "ErrorMessage": "No route",
            "HandoffData": "",
        }
        with self.assertLogs(
            "odoo.addons.voiceml_connector.controllers.main", "WARNING"
        ):
            self.call(path, **failed)
        self.assertEqual(call.agent_outcome, "error", "a failed session is logged")
        self.call(path, **{**handoff, "HandoffData": ""})
        self.assertEqual(call.agent_outcome, "error", "set once")
        # the relay saw its socket go; the provider then says the session failed
        call.agent_outcome = "disconnected"
        self.call(path, **{**handoff, "HandoffData": ""})
        self.assertEqual(call.agent_outcome, "disconnected", "ended is no verdict")
        with self.assertLogs(
            "odoo.addons.voiceml_connector.controllers.main", "WARNING"
        ):
            self.call(path, **failed)
        self.assertEqual(call.agent_outcome, "error")
        call.agent_outcome = "hangup"
        self.call(path, **failed)
        self.assertEqual(call.agent_outcome, "hangup", "a final outcome stands")

    def test_agent_done_for_another_agents_call(self):
        """A done webhook touches only a call of its own, active agent."""
        other = self.agent.copy({"name": "Sales"})
        call = self.agent_call(1)
        data = {
            "CallSid": sid("CA", 1),
            "SessionStatus": "failed",
            "HandoffData": json.dumps(
                {"action": "transfer", "user_id": self.target.id}
            ),
        }
        goodbye = [("Say", "Thank you for calling, goodbye."), ("Hangup", None)]
        root = self.call(f"/voiceml/webhook/agent/{other.id}/done", **data)
        self.assertEqual([(el.tag, el.text) for el in root], goodbye)
        self.assertFalse(call.handoff_target_id or call.agent_outcome)
        self.agent.active = False
        root = self.call(f"/voiceml/webhook/agent/{self.agent.id}/done", **data)
        self.assertEqual([(el.tag, el.text) for el in root], goodbye)
        self.assertFalse(call.handoff_target_id or call.agent_outcome)

    def test_machine_hangup_failure_is_acknowledged(self):
        """An unreadable answer to the hang-up never fails the webhook."""
        call = self.agent_call(31, direction="outbound")
        for path, extra in (
            ("/voiceml/webhook/amd", {}),
            ("/voiceml/webhook/call-status", {"CallStatus": "in-progress"}),
        ):
            call.agent_outcome = False
            with (
                self.mock_api(lambda request: json_response([1])),
                self.assertLogs("odoo.addons.voiceml_connector", "ERROR"),
            ):
                response = self.post(
                    path,
                    {"CallSid": sid("CA", 31), "AnsweredBy": "machine_start", **extra},
                )
            self.assertEqual(response.status_code, 204, path)
            self.assertEqual(call.agent_outcome, "machine")


@tagged("post_install", "-at_install")
class TestRelayMethods(AgentSetup, VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._agent_setup()

    def test_relay_group_required(self):
        webhook = self.env.ref("voiceml_connector.user_voiceml_webhook")
        calls = {
            "voiceml_relay_verify": (self.company.id, RELAY, "sig"),
            "voiceml_relay_start": (sid("CA", 1), self.company.id),
            "voiceml_relay_tool": (sid("CA", 1), "end_call", {}),
            "voiceml_relay_finish": (sid("CA", 1), "", "", "completed"),
        }
        for method, values in calls.items():
            for user in (self.user, webhook):
                with self.subTest(method=method, user=user.login):
                    with self.assertRaisesRegex(AccessError, "relay user"):
                        getattr(self.env["voiceml.call"].with_user(user), method)(
                            *values
                        )

    def test_verify(self):
        relay, url = self.relay(), f"{RELAY}/ws/{self.company.id}"
        self.assertTrue(
            relay.voiceml_relay_verify(
                self.company.id, url, compute_signature(API_KEY, url)
            )
        )
        # with a call's secret, signed over the whole URL; no other query
        bound = f"{url}?t={'e' * 64}"
        self.assertTrue(
            relay.voiceml_relay_verify(
                self.company.id, bound, compute_signature(API_KEY, bound)
            )
        )
        for other in (f"{url}?t=e", f"{url}?t={'E' * 64}", f"{bound}&x=1", f"{url}?"):
            self.assertFalse(
                relay.voiceml_relay_verify(
                    self.company.id, other, compute_signature(API_KEY, other)
                ),
                other,
            )
        for bad in (
            "",
            "bad",
            compute_signature("other-key", url),
            compute_signature(API_KEY, url + "?x=1"),
            None,
            ["x"],
        ):
            self.assertFalse(relay.voiceml_relay_verify(self.company.id, url, bad))
        forged = f"{RELAY}/ws/999"
        self.assertFalse(
            relay.voiceml_relay_verify(
                self.company.id, forged, compute_signature(API_KEY, forged)
            )
        )
        self.assertFalse(relay.voiceml_relay_verify(self.company.id, "x" * 2049, "x"))
        for company_id in (0, str(self.company.id), None, True):
            with self.assertRaisesRegex(UserError, "Unknown company"):
                relay.voiceml_relay_verify(company_id, url, "x")

    def test_gated_tools_refused_where_the_provider_lacks_them(self):
        # both shipped profiles allow the gated tools; a profile without them
        # must still refuse them when linked, offered or called
        off = {"send_digits": False, "language_switch": False}
        gated = ("press_keys", "switch_language")
        links = [
            Command.link(self.env.ref(f"voiceml_connector.tool_{name}").id)
            for name in gated
        ]
        with patch.dict(ACTIVE, off):
            for link in links:
                with (
                    self.assertRaisesRegex(ValidationError, "provider"),
                    self.cr.savepoint(),
                ):
                    self.agent.tool_ids = [link]
        self.agent.tool_ids = links
        self.agent_call(1)
        with patch.dict(ACTIVE, off):
            with self.mock_api(no_provider_call):
                start = self.relay().voiceml_relay_start(sid("CA", 1), self.company.id)
            offered = {tool["name"] for tool in start["tools"]}
            self.assertFalse(offered & set(gated), offered)
            for name, args in zip(
                gated, ({"digits": "1"}, {"language": "fr-CA"}), strict=True
            ):
                with self.assertRaisesRegex(AccessError, "not enabled"):
                    self.tool(name, args)

    def test_a_session_starts_only_with_its_calls_secret(self):
        call = self.agent_call(1, partner_id=self.partner.id)
        call.sudo().relay_binding = "c" * 64
        for given in (None, "d" * 64, "C" * 64, 5):
            context = {} if given is None else {BINDING_KEY: given}
            with (
                self.subTest(given=given),
                self.assertRaisesRegex(UserError, "not for this call"),
            ):
                self.relay(**context).voiceml_relay_start(sid("CA", 1), self.company.id)
        with self.mock_api(no_provider_call):
            start = self.relay(**{BINDING_KEY: "c" * 64}).voiceml_relay_start(
                sid("CA", 1), self.company.id
            )
        self.assertEqual(start["agent"]["prompt"], self.agent.system_prompt)
        # a call without a secret: refused, unless logged before the upgrade
        # that gave calls one (the moment its migration recorded)
        self.agent_call(2, partner_id=self.partner.id)
        params = self.env["ir.config_parameter"].sudo()
        params.set_str(BINDING_SINCE, "")  # a fresh install records none
        with self.assertRaisesRegex(UserError, "not for this call"):
            self.relay().voiceml_relay_start(sid("CA", 2), self.company.id)
        # nor with a well-formed secret: a refusal, not a server error
        with self.assertRaisesRegex(UserError, "not for this call"):
            self.relay(**{BINDING_KEY: "e" * 64}).voiceml_relay_start(
                sid("CA", 2), self.company.id
            )
        params.set_str(BINDING_SINCE, "2000-01-01 00:00:00")
        with self.assertRaisesRegex(UserError, "not for this call"):
            self.relay().voiceml_relay_start(sid("CA", 2), self.company.id)
        params.set_str(BINDING_SINCE, "2999-01-01 00:00:00.123456")
        with self.mock_api(no_provider_call):
            self.relay().voiceml_relay_start(sid("CA", 2), self.company.id)

    def test_a_status_callback_logging_first_keeps_the_secret(self):
        call = self.agent_call(3)
        self.assertFalse(call.sudo().relay_binding)
        self.env["voiceml.call"].sudo()._voiceml_log(
            self.company, sid("CA", 3), "outbound", LINE, CALLER, relay_binding="f" * 64
        )
        self.assertEqual(call.sudo().relay_binding, "f" * 64)

    def test_start(self):
        self.agent_call(1, partner_id=self.partner.id)
        with self.mock_api(no_provider_call):
            start = self.relay().voiceml_relay_start(sid("CA", 1), self.company.id)
        self.assertEqual(start["agent"]["prompt"], self.agent.system_prompt)
        self.assertEqual(start["agent"]["max_turns"], 30)
        self.assertEqual(
            start["context"],
            {"name": "Caller Co", "company": "", "open_activities": 0},
        )
        self.assertEqual(
            sorted(tool["name"] for tool in start["tools"]),
            sorted(self.agent.tool_ids.mapped("key")),
        )
        self.assertEqual(start["tools"][0]["schema"]["type"], "object")
        self.assertEqual(
            start["llm"],
            {
                "base_url": "https://llm.example.com/v1",
                "model": "test-model",
                "key": "llm-secret",
            },
        )
        self.assertEqual(start["profile"], ACTIVE)
        self.assertNotIn("session", start, "a relay that names none holds no lease")
        self.agent.record_call = True
        recordings = []

        def handler(request):
            recordings.append(httpx.QueryParams(request.content.decode()))
            return json_response({"sid": sid("RE", 5), "status": "in-progress"})

        with self.mock_api(handler) as requests:
            self.relay().voiceml_relay_start(sid("CA", 1), self.company.id)
            self.run_postcommit()
        self.assertEqual(len(requests), 1, "recording starts with the session")
        self.assertEqual(
            recordings[0]["RecordingStatusCallback"],
            f"{BASE_URL}/voiceml/webhook/recording",
        )
        self.assertEqual(
            recordings[0].get_list("RecordingStatusCallbackEvent"), ["completed"]
        )
        # a restarted session asks for no second recording
        with self.mock_api(no_provider_call):
            self.relay().voiceml_relay_start(sid("CA", 1), self.company.id)
        # a start that failed is asked for again, once
        retried = self.agent_call(7)
        with (
            self.mock_api(lambda request: json_response({"message": "down"}, 500)),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING"),
        ):
            self.relay().voiceml_relay_start(sid("CA", 7), self.company.id)
            self.run_postcommit()
        self.assertFalse(retried.recording_requested)
        with self.mock_api(handler) as requests:
            self.relay().voiceml_relay_start(sid("CA", 7), self.company.id)
            self.relay().voiceml_relay_start(sid("CA", 7), self.company.id)
            self.run_postcommit()
        self.assertEqual(len(requests), 1)
        for company_id in (None, True, str(self.company.id)):
            with self.assertRaisesRegex(UserError, "Unknown agent call"):
                self.relay().voiceml_relay_start(sid("CA", 1), company_id)
        self.company.voiceml_llm_key = False
        with self.assertRaisesRegex(UserError, "language model"):
            self.relay().voiceml_relay_start(sid("CA", 1), self.company.id)
        self.company.voiceml_llm_key = "llm-secret"

    def test_start_refusals(self):
        relay = self.relay()
        other = self.env["res.company"].create({"name": "Far"})
        self.relay_user.sudo().company_ids = [Command.unlink(other.id)]
        values = {"sid": sid("CA", 2), "direction": "inbound"}
        self.env["voiceml.call"].create(
            {**values, "company_id": other.id, "agent_id": self.agent.id}
        )
        self.env["voiceml.call"].create(
            {"sid": sid("CA", 3), "company_id": self.company.id, "direction": "inbound"}
        )
        self.agent_call()
        for call_sid, company_id in (
            (sid("CA", 2), other.id),  # not the relay user's company
            (sid("CA", 2), self.company.id),  # another company's call
            (sid("CA", 3), self.company.id),  # not an agent call
            (sid("CA", 4), self.company.id),  # unknown
            ("CA-bad", self.company.id),
            (None, self.company.id),
        ):
            for method in (
                "voiceml_relay_start",
                "voiceml_relay_tool",
                "voiceml_relay_finish",
            ):
                args = {
                    "voiceml_relay_start": (call_sid, company_id),
                    "voiceml_relay_tool": (call_sid, "end_call", {}),
                    "voiceml_relay_finish": (call_sid, "", "", "completed"),
                }[method]
                with self.subTest(method=method, call_sid=call_sid):
                    with self.assertRaisesRegex(UserError, "Unknown agent call"):
                        getattr(relay, method)(*args)
        self.agent.active = False
        with self.assertRaisesRegex(UserError, "cannot start"):
            relay.voiceml_relay_start(sid("CA", 1), self.company.id)
        self.agent.active = True
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        # a call that has an outcome, or has ended, is over for the relay
        for values in ({"agent_outcome": "machine"}, {"status": "completed"}):
            call.write({"agent_outcome": False, "status": "queued", **values})
            with self.subTest(values=values):
                with self.assertRaisesRegex(UserError, "Unknown agent call"):
                    relay.voiceml_relay_start(sid("CA", 1), self.company.id)
                with self.assertRaisesRegex(UserError, "Unknown agent call"):
                    relay.voiceml_relay_tool(sid("CA", 1), "end_call", {})

    def test_contact_tools(self):
        self.agent_call(1, partner_id=self.partner.id)
        other = self.env["res.partner"].create(
            {"name": "Someone Else", "phone": "+15005550999"}
        )
        todo = {"act_type_xmlid": "mail.mail_activity_data_todo"}
        self.partner.activity_schedule(**todo, user_id=self.target.id)
        other.activity_schedule(**todo, user_id=self.target.id)
        self.partner.parent_id = self.env["res.partner"].create(
            {"name": "Caller Group"}
        )
        contact = {"name": "Caller Co", "company": "Caller Group", "open_activities": 1}
        self.assertEqual(self.tool("find_contact", {}), contact)
        self.assertEqual(
            self.tool("update_contact", {"name": "Caller Inc"}),
            {**contact, "name": "Caller Inc"},
        )
        self.assertEqual(
            self.tool("update_contact", {"email": "info@caller.example"}),
            {**contact, "name": "Caller Inc"},
        )
        self.assertEqual(
            (self.partner.name, self.partner.email),
            ("Caller Inc", "info@caller.example"),
        )
        for name, args in (
            ("update_contact", {"phone": "+15005550111"}),
            ("update_contact", {"email": "not-an-email"}),
            ("update_contact", {}),
            ("update_contact", []),
            ("update_contact", {"name": "x" * 201}),
            ("find_contact", {"user_id": other.id}),
            ("find_contact", {"name": "x"}),
        ):
            with self.subTest(name=name, args=args):
                with self.assertRaisesRegex(UserError, "Invalid tool|Provide"):
                    self.tool(name, args)
        self.assertEqual(self.partner.phone, CALLER, "nothing else is written")
        self.agent_call(5)
        for name, args in (
            ("update_contact", {"name": "Nope"}),
            ("log_note", {"note": "Nope"}),
            (
                "schedule_callback",
                {"user_id": self.target.id, "due_date": DUE},
            ),
        ):
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(UserError, "no contact"),
            ):
                self.tool(name, args, sid("CA", 5))
        self.agent_call(6, partner_id=self.partner.id, from_number=CALLER)
        self.assertEqual(
            self.tool(
                "log_note",
                {"note": "Wants <b>two</b> seats\nnear the window"},
                sid("CA", 6),
            ),
            {"ok": True},
        )
        last = self.partner.message_ids[:1]
        self.assertIn("Wants &lt;b&gt;two&lt;/b&gt; seats", last.body)
        self.assertIn("<br", last.body)
        self.agent.target_model_id = self.env["ir.model"]._get("res.partner")
        made = self.tool(
            "create_record",
            {"name": "  Site visit  ", "description": "Gate <b>code</b> is 42"},
            sid("CA", 6),
        )
        self.assertEqual((made["model"], made["name"]), ("res.partner", "Site visit"))
        record = self.env["res.partner"].browse(made["id"])
        self.assertEqual(
            (record.parent_id, record.company_id), (self.partner, self.company)
        )
        self.assertIn("Gate &lt;b&gt;code&lt;/b&gt; is 42", record.comment)
        self.assertIn(CALLER, record.comment, "the caller's number is kept")
        for args in (
            {"name": "   ", "description": "x"},
            {"name": "Visit"},
            {"name": "V" * 201, "description": "x"},
            {"name": "Visit", "description": "d" * 5001},
        ):
            with self.subTest(args=str(args)[:40]):
                with self.assertRaisesRegex(UserError, "blank|Invalid tool"):
                    self.tool("create_record", args, sid("CA", 6))
        self.agent.target_model_id = False
        with self.assertRaisesRegex(UserError, "record target"):
            self.tool(
                "create_record", {"name": "Visit", "description": "x"}, sid("CA", 6)
            )
        self.assertEqual(
            self.env["res.partner"].search_count([("parent_id", "=", self.partner.id)]),
            1,
        )

    def test_a_record_target_takes_the_rights_of_who_sets_it(self):
        admin = new_test_user(
            self.env,
            "vml_target_admin",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_admin",
        )
        agent = self.agent.with_user(admin)
        model = self.env["ir.model"]._get
        # a model they may not create in, for a number's records (the same rule)
        number = self.env["voiceml.number"].create(
            {"phone": "+15005550077", "sid": sid("PN", 77)}
        )
        with self.assertRaises(AccessError), self.cr.savepoint():
            number.with_user(admin).target_model_id = model("mail.blacklist")
        # a record they may not read, as a default
        far = self.env["res.company"].create({"name": "Far"})
        hidden = self.env["res.partner"].create({"name": "Far", "company_id": far.id})
        with self.assertRaises(AccessError), self.cr.savepoint():
            agent.write(
                {
                    "target_model_id": model("res.partner").id,
                    "target_defaults": f"{{'parent_id': {hidden.id}}}",
                }
            )
        # their own rights are enough
        agent.write({"target_model_id": model("res.partner").id})
        # the superuser, as an install or an upgrade, is not asked
        number.target_model_id = model("mail.blacklist")

    def test_create_record_runs_in_the_calls_company(self):
        self.agent.target_model_id = self.env["ir.model"]._get("res.partner")
        self.agent_call(6, partner_id=self.partner.id, from_number=CALLER)
        seen = []
        create = type(self.env["res.partner"]).create

        def spy(records, vals_list):
            seen.append(records.env.company)
            return create(records, vals_list)

        with patch.object(type(self.env["res.partner"]), "create", spy):
            self.tool(
                "create_record", {"name": "Visit", "description": "x"}, sid("CA", 6)
            )
        self.assertIn(self.agent.company_id, seen)
        self.assertEqual(seen[-1], self.agent.company_id)

    def test_update_contact_spares_logins(self):
        self.agent_call(1, partner_id=self.target.partner_id.id)
        before = self.target.partner_id.email
        with self.assertRaisesRegex(UserError, "login"):
            self.tool("update_contact", {"email": "thief@example.com"})
        self.target.active = False  # an archived login is still a login
        with self.assertRaisesRegex(UserError, "login"):
            self.tool("update_contact", {"name": "Thief"})
        self.assertEqual(self.target.partner_id.email, before)

    def test_update_contact_spares_companies(self):
        """A caller showing the company's main number cannot rename the company."""
        own = self.company.partner_id
        self.agent_call(1, partner_id=own.id)
        before = (own.name, own.email)
        for args in ({"name": "Thief Ltd"}, {"email": "thief@example.com"}):
            with self.assertRaisesRegex(UserError, "company's own contact"):
                self.tool("update_contact", args)
        self.assertEqual((own.name, own.email), before)

    def test_schedule_callback(self):
        self.agent_call(1, partner_id=self.partner.id)
        done = self.tool(
            "schedule_callback",
            {
                "user_id": self.target.id,
                "due_date": DUE,
                "note": "After <lunch>",
            },
        )
        self.assertEqual((done["user_id"], done["due_date"]), (self.target.id, DUE))
        activity = self.env["mail.activity"].browse(done["id"])
        self.assertEqual(
            (activity.res_id, activity.user_id, activity.date_deadline.isoformat()),
            (self.partner.id, self.target, DUE),
        )
        self.assertIn("After &lt;lunch&gt;", activity.note)
        for args in (
            {"user_id": self.user.id, "due_date": DUE},
            {"user_id": 999, "due_date": DUE},
            {"user_id": self.target.id, "due_date": DUE[:5] + "02-30"},
            {"user_id": self.target.id, "due_date": "tomorrow"},
            {"user_id": self.target.id},
            {"user_id": True, "due_date": DUE},
            {"user_id": self.target.id, "due_date": "2020-01-01"},  # in the past
        ):
            with self.subTest(args=args), self.assertRaises(UserError):
                self.tool("schedule_callback", args)
        self.assertEqual(len(self.partner.activity_ids), 1)

    def test_schedule_callback_today_is_the_agents_day(self):
        """West of UTC "today" is still yesterday's date in UTC terms."""
        self.agent_call(1, partner_id=self.partner.id)
        self.agent.call_timezone = "Pacific/Honolulu"
        args = {"user_id": self.target.id, "due_date": "2026-12-11"}
        clock = "odoo.addons.voiceml_connector.models.voiceml_relay.datetime"
        with patch(clock) as now:
            # 05:00 UTC on the 12th is 19:00 on the 11th in Honolulu
            now.now.side_effect = lambda zone: datetime(
                2026, 12, 12, 5, 0, tzinfo=UTC
            ).astimezone(zone)
            self.assertEqual(
                self.tool("schedule_callback", args)["due_date"], "2026-12-11"
            )
            with self.assertRaisesRegex(UserError, "in the past"):
                self.tool("schedule_callback", {**args, "due_date": "2026-12-10"})
            self.agent.call_timezone = "UTC"
            with self.assertRaisesRegex(UserError, "in the past"):
                self.tool("schedule_callback", args)

    def test_call_tools(self):
        self.agent_call()
        self.assertEqual(
            self.tool("transfer", {"user_id": self.target.id}),
            {"action": "transfer", "user_id": self.target.id},
        )
        for args in (
            {"user_id": self.outsider.id},
            {"user_id": self.user.id},
            {},
            {"user_id": "1"},
        ):
            with self.subTest(args=args), self.assertRaises(UserError):
                self.tool("transfer", args)
        self.assertEqual(self.tool("end_call", {}), {"action": "hangup"})
        with self.assertRaisesRegex(UserError, "Invalid tool arguments"):
            self.tool("end_call", {"reason": "x"})
        for name, args, result in (
            (
                "press_keys",
                {"digits": "1ww408#"},
                {"action": "sendDigits", "digits": "1ww408#"},
            ),
            (
                "switch_language",
                {"language": "fr-CA"},
                {"action": "language", "language": "fr-CA"},
            ),
        ):
            if name in GATED:
                self.agent.tool_ids = [
                    Command.link(self.env.ref(f"voiceml_connector.tool_{name}").id)
                ]
                self.assertEqual(self.tool(name, args), result)
                for bad in (
                    {"digits": "abc"},
                    {"digits": ""},
                    {"language": "french"},
                    {"language": "en_US"},
                ):
                    with self.assertRaisesRegex(UserError, "Invalid tool arguments"):
                        self.tool(name, bad)
            else:
                with self.assertRaisesRegex(AccessError, "not enabled"):
                    self.tool(name, args)
        for name in ("unknown", "execute", "_voiceml_tool_end_call", ""):
            with self.assertRaisesRegex(AccessError, "not enabled"):
                self.tool(name, {})
        self.agent.tool_ids = [
            Command.set(self.env.ref("voiceml_connector.tool_transfer").ids)
        ]
        with self.assertRaisesRegex(AccessError, "not enabled"):
            self.tool("log_note", {"note": "x"})

    def test_finish(self):
        call = self.agent_call()
        self.assertTrue(
            self.relay().voiceml_relay_finish(
                sid("CA", 1), "Caller: hello", "Short call.", "completed"
            )
        )
        self.assertEqual(
            (call.transcript, call.summary, call.agent_outcome),
            ("Caller: hello", "Short call.", "completed"),
        )
        for transcript, summary, outcome in (
            ("x" * 200001, "", "completed"),
            ("", "y" * 10001, "completed"),
            ("", "", "won"),
            (None, "", "completed"),
            ("", None, "completed"),
            ([], "", "completed"),
            ("", "", ["completed"]),
        ):
            with self.subTest(outcome=outcome):
                with self.assertRaisesRegex(UserError, "Invalid relay result"):
                    self.relay().voiceml_relay_finish(
                        sid("CA", 1), transcript, summary, outcome
                    )
        self.assertEqual(call.agent_outcome, "completed")
        # a repeated delivery changes nothing; the transcript may arrive late
        call.status = "completed"
        self.assertTrue(
            self.relay().voiceml_relay_finish(sid("CA", 1), "other", "other", "error")
        )
        self.assertEqual(
            (call.transcript, call.agent_outcome), ("Caller: hello", "completed")
        )
        # an outcome the provider reported stands
        machine = self.agent_call(2, agent_outcome="machine", status="completed")
        self.relay().voiceml_relay_finish(sid("CA", 2), "t", "s", "completed")
        self.assertEqual((machine.transcript, machine.agent_outcome), ("t", "machine"))
        # a session without a word is finished too: nothing arrives after it
        silent = self.agent_call(3)
        self.relay().voiceml_relay_finish(sid("CA", 3), "", "", "error")
        self.assertTrue(silent.relay_finished_at)
        silent.status = "completed"
        self.relay().voiceml_relay_finish(sid("CA", 3), "late", "late", "completed")
        self.assertFalse(silent.transcript or silent.summary)
        self.assertEqual(silent.agent_outcome, "error")

    def start(self, session=None, n=1, provider=None, reconnect=False):
        context = {}
        if provider:
            context[PROVIDER_SESSION_KEY] = provider
            context[CONNECTION_TYPE_KEY] = "reconnect" if reconnect else "initial"
            if reconnect:
                context[RECONNECT_ATTEMPT_KEY] = 1
        return self.relay(session, **context).voiceml_relay_start(
            sid("CA", n), self.company.id
        )

    def finish(
        self, session, transcript, summary, outcome, n=1, provider=None, reconnect=False
    ):
        context = {}
        if provider:
            context[PROVIDER_SESSION_KEY] = provider
            context[CONNECTION_TYPE_KEY] = "reconnect" if reconnect else "initial"
            if reconnect:
                context[RECONNECT_ATTEMPT_KEY] = 1
        return self.relay(session, **context).voiceml_relay_finish(
            sid("CA", n), transcript, summary, outcome
        )

    def result(self, call):
        return (call.transcript, call.summary, call.agent_outcome)

    @contextmanager
    def meanwhile(self, call, **columns):
        """What another request commits while this one waits for the call's row.

        Two connections cannot race inside one test transaction. The wait is
        played instead: once the row lock is taken, the row is changed in SQL,
        behind the cache, as a request that held the lock before would have
        left it. The relay method must then decide on those values.
        """
        model = type(self.env["voiceml.call"])
        lock = model._voiceml_relay_lock
        names = ", ".join(f"{name} = %s" for name in columns)

        def locked(record):
            lock(record)
            record.env.cr.execute(  # pylint: disable=sql-injection
                f"UPDATE voiceml_call SET {names} WHERE id = %s",
                [*columns.values(), call.id],
            )

        self.env.flush_all()  # each request is a transaction: nothing is pending
        # the values a request would have read before it waited
        stale = {name: call[name] for name in columns}
        self.assertNotEqual(stale, columns)
        with patch.object(model, "_voiceml_relay_lock", locked):
            yield

    def test_one_session_holds_the_call(self):
        call = self.agent_call()
        self.agent.max_duration = 60
        with self.mock_api(no_provider_call):
            start = self.start(FIRST)
        self.assertEqual(start["session"], FIRST)
        self.assertEqual(call.relay_session, FIRST)
        life = timedelta(seconds=60 + LEASE_GRACE)
        self.assertAlmostEqual(
            call.relay_lease_until,
            fields.Datetime.now() + life,
            delta=timedelta(seconds=10),
        )
        # no other session while that one lives, named or not
        for other in (SECOND, None):
            with self.subTest(other=other):
                with self.assertRaisesRegex(UserError, "Another relay session"):
                    self.start(other)
                with self.assertRaisesRegex(UserError, "does not hold"):
                    self.relay(other).voiceml_relay_tool(sid("CA", 1), "end_call", {})
        self.assertEqual(call.relay_session, FIRST)
        # the same session asking again is given the same answer
        self.assertEqual(self.start(FIRST), start)
        self.assertEqual(
            self.relay(FIRST).voiceml_relay_tool(sid("CA", 1), "end_call", {}),
            {"action": "hangup"},
        )
        for bad in ("", "short", 5, ["a" * 32], "a" * 65, "a" * 31 + "!"):
            relay = self.relay(bad)
            for method, args in (
                ("voiceml_relay_start", (sid("CA", 1), self.company.id)),
                ("voiceml_relay_tool", (sid("CA", 1), "end_call", {})),
                ("voiceml_relay_finish", (sid("CA", 1), "", "", "completed")),
            ):
                with self.subTest(bad=bad, method=method):
                    with self.assertRaisesRegex(UserError, "Invalid relay session"):
                        getattr(relay, method)(*args)
        self.assertFalse(call.relay_finished_at)

    def test_first_finish_of_the_holder_wins(self):
        call = self.agent_call()
        self.start(FIRST)
        # neither another session nor a relay naming none delivers for this one
        for other in (SECOND, None):
            self.assertTrue(self.finish(other, "theirs", "theirs", "error"))
            self.assertEqual(self.result(call), (False, False, False))
        self.assertTrue(call.relay_lease_until and not call.relay_finished_at)
        self.assertTrue(self.finish(FIRST, "Caller: hello", "Short.", "completed"))
        self.assertEqual(self.result(call), ("Caller: hello", "Short.", "completed"))
        self.assertTrue(call.relay_finished_at)
        self.assertEqual((call.relay_session, call.relay_lease_until), (FIRST, False))
        # a repeated delivery, even with other words, changes nothing
        finished = call.relay_finished_at
        for session in (FIRST, SECOND, None):
            self.assertTrue(self.finish(session, "other", "other", "error"))
        self.assertEqual(self.result(call), ("Caller: hello", "Short.", "completed"))
        self.assertEqual(call.relay_finished_at, finished)
        with self.assertRaisesRegex(UserError, "Unknown agent call"):
            self.start(SECOND)

    def test_disconnected_session_can_be_followed(self):
        call = self.agent_call(status="in-progress")
        self.start(FIRST)
        self.finish(FIRST, "Caller: one", "First part.", "disconnected")
        self.assertEqual(call.agent_outcome, "disconnected")
        self.assertFalse(call.relay_lease_until)
        # its result is in: that session neither starts again nor runs a tool
        with self.assertRaisesRegex(UserError, "cannot start"):
            self.start(FIRST)
        with self.assertRaisesRegex(UserError, "does not hold"):
            self.relay(FIRST).voiceml_relay_tool(sid("CA", 1), "end_call", {})
        # the provider connects again while the call goes on
        self.assertEqual(self.start(SECOND)["session"], SECOND)
        self.assertEqual(call.relay_session, SECOND)
        self.tool("find_contact", {}, session=SECOND)
        self.finish(FIRST, "late", "late", "error")
        self.assertEqual(
            self.result(call), ("Caller: one", "First part.", "disconnected")
        )
        self.finish(SECOND, "Caller: two", "Second part.", "hangup")
        self.assertEqual(
            self.result(call),
            ("Caller: one\nCaller: two", "First part.\nSecond part.", "hangup"),
        )
        with self.assertRaisesRegex(UserError, "Unknown agent call"):
            self.start("c" * 32)
        # what is added to stays within what one delivery may be
        long = self.agent_call(2)
        self.start(FIRST, 2)
        self.finish(FIRST, "x" * 200000, "y" * 10000, "disconnected", 2)
        self.start(SECOND, 2)
        self.finish(SECOND, "end", "end", "disconnected", 2)
        self.assertEqual((len(long.transcript), len(long.summary)), (200000, 10000))
        self.assertTrue(long.transcript.endswith("x\nend"))
        self.assertEqual(long.agent_outcome, "disconnected")
        # no session follows on a call that has ended meanwhile
        long.status = "completed"
        with self.assertRaisesRegex(UserError, "Unknown agent call"):
            self.start("c" * 32, 2)
        # an outcome the provider reported stands over a disconnected session's
        machine = self.agent_call(3)
        self.start(FIRST, 3)
        machine.agent_outcome = "machine"
        self.finish(FIRST, "t", "s", "disconnected", 3)
        self.assertEqual(self.result(machine), ("t", "s", "machine"))

    def test_reconnect_hands_the_lease_to_the_same_provider_session(self):
        call = self.agent_call(status="in-progress")
        self.start(FIRST, provider=PROVIDER_SESSION)
        self.assertEqual(call.relay_provider_session, PROVIDER_SESSION)
        with self.assertRaisesRegex(UserError, "Another relay session"):
            self.start(SECOND, provider=OTHER_PROVIDER_SESSION, reconnect=True)
        started = self.start(SECOND, provider=PROVIDER_SESSION, reconnect=True)
        self.assertEqual(started["session"], SECOND)
        self.assertEqual(call.relay_session, SECOND)
        with self.assertRaisesRegex(UserError, "does not hold"):
            self.tool("end_call", {}, session=FIRST)
        self.finish(FIRST, "stale", "stale", "disconnected")
        self.assertFalse(call.transcript or call.agent_outcome)
        self.finish(
            SECOND,
            "Caller: one\nCaller: two",
            "Full summary",
            "hangup",
            provider=PROVIDER_SESSION,
            reconnect=True,
        )
        self.assertEqual(
            self.result(call), ("Caller: one\nCaller: two", "Full summary", "hangup")
        )

    def test_reconnect_replaces_the_disconnected_checkpoint(self):
        call = self.agent_call(status="in-progress")
        self.start(FIRST, provider=PROVIDER_SESSION)
        self.finish(
            FIRST,
            "Caller: one",
            "First summary",
            "disconnected",
            provider=PROVIDER_SESSION,
        )
        self.assertEqual(call.agent_outcome, "disconnected")
        self.start(SECOND, provider=PROVIDER_SESSION, reconnect=True)
        self.assertFalse(call.relay_finished_at)
        self.finish(
            SECOND,
            "Caller: one\nCaller: two",
            "Full summary",
            "hangup",
            provider=PROVIDER_SESSION,
            reconnect=True,
        )
        self.assertEqual(
            self.result(call), ("Caller: one\nCaller: two", "Full summary", "hangup")
        )

    def test_failed_reconnect_does_not_replace_the_checkpoint(self):
        call = self.agent_call(status="in-progress")
        self.start(FIRST, provider=PROVIDER_SESSION)
        self.finish(
            FIRST,
            "Caller: one",
            "Previous summary",
            "disconnected",
            provider=PROVIDER_SESSION,
        )
        self.start(SECOND, provider=PROVIDER_SESSION, reconnect=True)
        self.finish(
            SECOND,
            "",
            "",
            "disconnected",
            provider=PROVIDER_SESSION,
        )
        self.assertEqual(
            self.result(call), ("Caller: one", "Previous summary", "disconnected")
        )

    def test_relay_state_checkpoint_is_returned_on_reconnect(self):
        call = self.agent_call(status="in-progress")
        self.start(FIRST, provider=PROVIDER_SESSION)
        state = {
            "history": [{"role": "system", "content": "prompt"}],
            "transcript": ["Caller: one"],
            "summary": "First summary",
            "turns": 1,
            "max_turns": 30,
            "deadline_at": 2000000000.0,
        }
        context = {
            PROVIDER_SESSION_KEY: PROVIDER_SESSION,
            CONNECTION_TYPE_KEY: "initial",
        }
        self.assertTrue(
            self.relay(FIRST, **context).voiceml_relay_state(sid("CA", 1), state)
        )
        self.assertEqual(json.loads(call.relay_state), state)
        answer = self.start(SECOND, provider=PROVIDER_SESSION, reconnect=True)
        self.assertEqual(answer["state"], state)
        with self.assertRaisesRegex(UserError, "does not hold"):
            self.relay(FIRST, **context).voiceml_relay_state(sid("CA", 1), state)

    def test_relay_state_is_refused_too_deep_and_goes_when_the_call_ends(self):
        call = self.agent_call(status="in-progress")
        self.start(FIRST, provider=PROVIDER_SESSION)
        relay = self.relay(
            FIRST,
            **{PROVIDER_SESSION_KEY: PROVIDER_SESSION, CONNECTION_TYPE_KEY: "initial"},
        )
        deep = {}
        level = deep
        for _ in range(40):
            level["x"] = {}
            level = level["x"]
        with self.assertRaisesRegex(UserError, "Invalid relay state"):
            relay.voiceml_relay_state(sid("CA", 1), deep)
        self.assertTrue(relay.voiceml_relay_state(sid("CA", 1), {"turns": 1}))
        self.assertTrue(call.relay_state)
        # the call is over: no reconnect will ask for the conversation again
        call._voiceml_status({"CallSid": call.sid, "CallStatus": "completed"})
        self.assertFalse(call.relay_state)

    def test_a_failed_recording_after_commit_keeps_the_granted_start(self):
        self.agent.record_call = True
        self.agent_call(2)
        Agent = type(self.env["voiceml.agent"])
        with (
            patch.object(
                Agent,
                "_voiceml_start_reserved_recording",
                side_effect=RuntimeError("lock"),
            ),
            self.assertLogs(
                "odoo.addons.voiceml_connector.models.voiceml_agent", "ERROR"
            ),
        ):
            answer = self.start(FIRST, 2)
            self.run_postcommit()
        self.assertEqual(answer["session"], FIRST)

    def test_lease_runs_out(self):
        call = self.agent_call()
        self.start(FIRST)
        past = fields.Datetime.now() - timedelta(seconds=1)
        call.relay_lease_until = past  # the relay died with the call
        self.assertEqual(self.start(SECOND)["session"], SECOND)
        self.assertEqual(call.relay_session, SECOND)
        self.assertGreater(call.relay_lease_until, fields.Datetime.now())
        # the session that lost the call runs no tool and delivers nothing
        with self.assertRaisesRegex(UserError, "does not hold"):
            self.tool("end_call", {}, session=FIRST)
        self.assertTrue(self.finish(FIRST, "late", "late", "error"))
        self.assertEqual(self.result(call), (False, False, False))
        # nobody took the call from the second: it acts past its lease
        call.relay_lease_until = past
        self.assertEqual(
            self.tool("end_call", {}, session=SECOND), {"action": "hangup"}
        )
        self.finish(SECOND, "Caller: hello", "", "idle")
        self.assertEqual(
            (call.transcript, call.agent_outcome), ("Caller: hello", "idle")
        )

    def test_relay_without_sessions_beside_one_with(self):
        """Relays of both kinds behind one address, while they are replaced."""
        call = self.agent_call(status="in-progress")
        self.start(FIRST)
        call.relay_lease_until = fields.Datetime.now() - timedelta(seconds=1)
        # the call is free again: a relay naming no session takes it, as it did
        self.assertNotIn("session", self.start())
        self.assertFalse(call.relay_session or call.relay_lease_until)
        with self.assertRaisesRegex(UserError, "does not hold"):
            self.tool("end_call", {}, session=FIRST)
        self.assertEqual(self.tool("end_call", {}), {"action": "hangup"})
        self.start()  # and starts again, as it could
        self.finish(None, "Caller: hello", "Short.", "completed")
        self.assertEqual(self.result(call), ("Caller: hello", "Short.", "completed"))
        # after a named session was disconnected, an unnamed one may follow
        other = self.agent_call(2, status="in-progress")
        self.start(FIRST, 2)
        self.finish(FIRST, "Caller: one", "", "disconnected", 2)
        self.start(None, 2)
        self.assertFalse(other.relay_session)
        self.assertEqual(self.tool("end_call", {}, sid("CA", 2)), {"action": "hangup"})
        self.finish(None, "Caller: two", "", "hangup", 2)
        self.assertEqual(self.result(other), ("Caller: one\nCaller: two", "", "hangup"))

    def test_start_decides_on_what_the_lock_waited_for(self):
        call = self.agent_call()
        self.agent.record_call = True
        until = fields.Datetime.now() + timedelta(minutes=5)
        # another session was given the call while this start waited
        with (
            self.meanwhile(call, relay_session=FIRST, relay_lease_until=until),
            self.mock_api(no_provider_call),
            # the other session's row is committed: the plain assertion, since
            # the test case's own rolls back to a savepoint, and that row with it
            TestCase.assertRaisesRegex(self, UserError, "Another relay session"),
        ):
            self.start(SECOND)
        call.invalidate_recordset()
        self.assertEqual(call.relay_session, FIRST)
        self.assertFalse(call.recording_requested)

    def test_recording_is_asked_for_once(self):
        self.agent.record_call = True
        # two starts of a relay naming no session: the first asked meanwhile
        call = self.agent_call()
        with (
            self.meanwhile(call, recording_requested=True),
            self.mock_api(no_provider_call),
        ):
            self.start()
        # and the same session starting twice
        named = self.agent_call(2)

        def handler(request):
            return json_response({"sid": sid("RE", 5), "status": "in-progress"})

        with self.mock_api(handler) as requests:
            self.start(FIRST, 2)
            self.start(FIRST, 2)
            self.assertEqual(len(requests), 0, "the provider waits for commit")
            self.run_postcommit()
        self.assertEqual(len(requests), 1)
        self.assertTrue(named.recording_requested)

    def test_finish_decides_on_what_the_lock_waited_for(self):
        now = fields.Datetime.now()
        # a relay naming no session: its first delivery came in meanwhile
        call = self.agent_call(status="completed")
        first = {"transcript": "first", "summary": "first", "agent_outcome": "hangup"}
        with self.meanwhile(call, relay_finished_at=now, **first):
            self.assertTrue(self.finish(None, "second", "second", "error"))
        call.invalidate_recordset()
        self.assertEqual(self.result(call), ("first", "first", "hangup"))
        # the session that holds the call: its first delivery came in meanwhile
        held = self.agent_call(2)
        self.start(FIRST, 2)
        with self.meanwhile(
            held, relay_finished_at=now, relay_lease_until=None, **first
        ):
            self.assertTrue(self.finish(FIRST, "second", "second", "error", 2))
        held.invalidate_recordset()
        self.assertEqual(self.result(held), ("first", "first", "hangup"))

    def test_session_fields_are_the_system_administrators(self):
        admin = new_test_user(
            self.env,
            "vml_lease_admin",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        for user in (self.user, admin):
            known = self.env["voiceml.call"].with_user(user).fields_get()
            self.assertIn("agent_outcome", known)
            self.assertFalse(
                {
                    "relay_session",
                    "relay_provider_session",
                    "relay_state",
                    "relay_lease_until",
                }
                & set(known)
            )

    def test_tool_query_count(self):
        self.agent_call()
        self.tool("find_contact", {})
        # the search for the call, its row lock and its fields read again after
        # the lock; the contact itself comes from cached relations
        with self.assertQueryCount(3):
            self.tool("find_contact", {})

    def test_access_rights(self):
        agent = self.env["voiceml.agent"]
        webhook = self.env.ref("voiceml_connector.user_voiceml_webhook")
        portal = new_test_user(self.env, "vml_portal", groups="base.group_portal")
        self.assertEqual(agent.with_user(self.user).search([]), self.agent)
        self.assertEqual(agent.with_user(webhook).search([]), self.agent)
        for user in (self.user, webhook, self.relay_user, portal):
            with self.subTest(step="write", user=user.login):
                with self.assertRaises(AccessError):
                    self.agent.with_user(user).write({"name": "Changed"})
        for user in (self.relay_user, portal):
            for step in ("read", "write", "create", "unlink"):
                with self.subTest(step=step, user=user.login):
                    with self.assertRaises(AccessError):
                        self.agent.with_user(user).browse([]).check_access(step)
            with self.subTest(step="tool", user=user.login):
                with self.assertRaises(AccessError):
                    self.env["voiceml.agent.tool"].with_user(user).search([])
        admin = new_test_user(
            self.env,
            "vml_tool_admin",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        tools = self.env["voiceml.agent.tool"].with_user(admin)
        self.assertTrue(tools.search([]), "administrators read the fixed list")
        with self.assertRaises(AccessError):
            tools.search([], limit=1).unlink()

    def test_relay_reaches_only_its_methods(self):
        """A leaked relay key gets no model rights at all."""
        call = self.agent_call()
        relay = self.relay_user
        for model in (
            "voiceml.call",
            "voiceml.agent",
            "voiceml.agent.tool",
            "res.partner",
            "res.users",
            "res.company",
            "mail.activity",
            "mail.message",
        ):
            for step in ("read", "write", "create", "unlink"):
                with self.subTest(model=model, step=step):
                    with self.assertRaises(AccessError):
                        self.env[model].with_user(relay).browse([]).check_access(step)
        for step in (
            lambda: (
                self.env["voiceml.call"]
                .with_user(relay)
                .browse(call.id)
                .write({"summary": "x"})
            ),
            lambda: (
                self.env["res.partner"]
                .with_user(relay)
                .browse(self.partner.id)
                .read(["name"])
            ),
            lambda: (
                self.env["res.partner"]
                .with_user(relay)
                .browse(self.partner.id)
                .write({"name": "Hijacked", "email": "x@y.zz"})
            ),
            lambda: (
                self.env["res.users"]
                .with_user(relay)
                .browse(self.target.id)
                .read(["voiceml_phone"])
            ),
        ):
            with self.assertRaises(AccessError):
                step()
        self.assertEqual(
            (self.partner.name, self.partner.email, call.summary),
            ("Caller Co", False, False),
        )


@tagged("post_install", "-at_install")
class TestRelayJson2(AgentSetup, VoiceMLHttpCase):
    """The real /json/2 route, with a real RPC key of the relay user."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._agent_setup()

        def key(user, name):
            env = cls.env(user=user.id, su=True)
            return env["res.users.apikeys"]._generate(
                scope="rpc", name=name, expiration_date=None
            )

        cls.api_key = key(cls.relay_user, "relay")
        cls.user_key = key(cls.user, "user")

    def rpc(self, model, method, payload, key=True):
        headers = {"Content-Type": "application/json"}
        if key is True:
            key = self.api_key
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return self.url_open(
            f"/json/2/{model}/{method}",
            data=json.dumps(payload).encode(),
            headers=headers,
            allow_redirects=False,
        )

    def test_json2_relay_surface(self):
        self.agent_call()
        call_sid = sid("CA", 1)
        url = f"{RELAY}/ws/{self.company.id}"
        verify = {"company_id": self.company.id, "url": url}
        good = self.rpc(
            "voiceml.call",
            "voiceml_relay_verify",
            {**verify, "signature": compute_signature(API_KEY, url)},
        )
        self.assertEqual((good.status_code, good.json()), (200, True))
        bad = self.rpc(
            "voiceml.call", "voiceml_relay_verify", {**verify, "signature": "bad"}
        )
        self.assertEqual((bad.status_code, bad.json()), (200, False))
        start = self.rpc(
            "voiceml.call",
            "voiceml_relay_start",
            {"call_sid": call_sid, "company_id": self.company.id},
        )
        self.assertEqual((start.status_code, start.json()["profile"]), (200, ACTIVE))
        tool = self.rpc(
            "voiceml.call",
            "voiceml_relay_tool",
            {"call_sid": call_sid, "name": "end_call", "args": {}},
        )
        self.assertEqual(tool.json(), {"action": "hangup"})
        finish = self.rpc(
            "voiceml.call",
            "voiceml_relay_finish",
            {
                "call_sid": call_sid,
                "transcript": "hello",
                "summary": "Hi",
                "outcome": "completed",
            },
        )
        self.assertEqual((finish.status_code, finish.json()), (200, True))
        self.assertEqual(self.env["voiceml.call"].search([]).agent_outcome, "completed")

    def test_json2_names_the_session_in_the_context(self):
        """The id travels in the request's context, as the relay sends it."""
        call = self.agent_call()
        call_sid = sid("CA", 1)
        named = {"context": {SESSION_KEY: FIRST}}
        start = {"call_sid": call_sid, "company_id": self.company.id}
        tool = {"call_sid": call_sid, "name": "end_call", "args": {}}
        answer = self.rpc("voiceml.call", "voiceml_relay_start", {**start, **named})
        self.assertEqual((answer.status_code, answer.json()["session"]), (200, FIRST))
        with mute_logger("odoo.http"):
            for other in ({}, {"context": {SESSION_KEY: SECOND}}):
                refused = self.rpc(
                    "voiceml.call", "voiceml_relay_start", {**start, **other}
                )
                self.assertEqual(refused.status_code, 422)
                self.assertIn("Another relay session", refused.json()["message"])
                refused = self.rpc(
                    "voiceml.call", "voiceml_relay_tool", {**tool, **other}
                )
                self.assertEqual(refused.status_code, 422)
                self.assertIn("does not hold", refused.json()["message"])
        answer = self.rpc("voiceml.call", "voiceml_relay_tool", {**tool, **named})
        self.assertEqual(answer.json(), {"action": "hangup"})
        finish = {
            "call_sid": call_sid,
            "transcript": "hello",
            "summary": "Hi",
            "outcome": "disconnected",
        }
        answer = self.rpc("voiceml.call", "voiceml_relay_finish", {**finish, **named})
        self.assertEqual((answer.status_code, answer.json()), (200, True))
        self.assertEqual(
            (call.transcript, call.agent_outcome, call.relay_lease_until),
            ("hello", "disconnected", False),
        )

    def test_json2_refusals(self):
        self.agent_call()
        prompt = self.agent.system_prompt
        call = self.env["voiceml.call"].search([])
        call_sid, call_id = call.sid, call.id
        start = {"call_sid": call_sid, "company_id": self.company.id}
        for key in (None, "not-a-key", self.user_key):
            with self.subTest(key=key and key[:4]), mute_logger("odoo.http"):
                response = self.rpc(
                    "voiceml.call", "voiceml_relay_start", start, key=key
                )
                self.assertIn(response.status_code, (401, 403))
        with mute_logger("odoo.http"):
            for model, method, payload in (
                ("voiceml.call", "_voiceml_relay_call", {"call_sid": call_sid}),
                (
                    "voiceml.call",
                    "write",
                    {"ids": [call_id], "vals": {"agent_outcome": "error"}},
                ),
                ("voiceml.call", "search", {"domain": []}),
                ("voiceml.call", "create", {"vals_list": [{"sid": sid("CA", 88)}]}),
                (
                    "res.partner",
                    "write",
                    {"ids": [self.partner.id], "vals": {"name": "Hijacked"}},
                ),
                ("res.partner", "search", {"domain": []}),
                (
                    "voiceml.agent",
                    "write",
                    {"ids": [self.agent.id], "vals": {"system_prompt": "pwned"}},
                ),
                (
                    "voiceml.agent",
                    "read",
                    {"ids": [self.agent.id], "fields": ["system_prompt"]},
                ),
                ("res.users.apikeys", "_generate", {"scope": "rpc", "name": "x"}),
                (
                    "res.users.apikeys",
                    "generate",
                    {
                        "key": self.api_key,
                        "scope": "rpc",
                        "name": "x",
                        "expiration_date": None,
                    },
                ),
                ("res.company", "search", {"domain": []}),
            ):
                with self.subTest(model=model, method=method):
                    response = self.rpc(model, method, payload)
                    self.assertGreaterEqual(response.status_code, 400, response.text)
            response = self.rpc(
                "voiceml.call", "voiceml_relay_start", {"call_sid": call_sid}
            )
            self.assertEqual(response.status_code, 422, "missing company_id")
            response = self.rpc(
                "voiceml.call",
                "voiceml_relay_finish",
                {
                    "call_sid": call_sid,
                    "transcript": "x" * 200001,
                    "summary": "",
                    "outcome": "completed",
                },
            )
            self.assertGreaterEqual(response.status_code, 400)
        self.assertEqual(self.partner.name, "Caller Co")
        self.assertEqual(self.agent.system_prompt, prompt)
        self.assertEqual(len(self.env["voiceml.call"].search([])), 1)
        self.assertFalse(call.agent_outcome or call.summary)
        self.assertEqual(
            self.env["res.users.apikeys"].search_count(
                [("user_id", "=", self.relay_user.id)]
            ),
            1,
        )
