import logging
import re
from functools import partial
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from voiceml.models import StartRecordingRequest

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.base.models.res_partner import _tzs

from ..tools import client, profile
from ..tools.markup import E, response
from ..tools.spoken import say

_logger = logging.getLogger(__name__)
BCP47 = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
# a word check, not a judgment: the greeting must name an AI, a bot or the like
AI_DISCLOSURE = re.compile(
    r"(?<![A-Za-z])(AI|A\.I\.|IA|KI|(?i:(artifici|automat|virtu|robot)[a-z]*))(?![A-Za-z])"
)


def _object(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _string(maximum, minimum=0, pattern=None):
    schema = {"type": "string", "minLength": minimum, "maxLength": maximum}
    if pattern:
        schema["pattern"] = pattern
    return schema


# The same schemas are checked in the relay and here; tools/jsonschema is the subset.
TOOL_SCHEMAS = {
    "find_contact": _object({}),
    "update_contact": _object(
        {
            "name": _string(200, 1),
            "email": _string(254, 3, r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
        }
    ),
    "create_record": _object(
        {"name": _string(200, 1), "description": _string(5000)},
        ("name", "description"),
    ),
    "schedule_callback": _object(
        {
            "user_id": {"type": "integer", "minimum": 1},
            "due_date": _string(10, 10, r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
            "note": _string(1000),
        },
        ("user_id", "due_date"),
    ),
    "log_note": _object({"note": _string(5000, 1)}, ("note",)),
    "transfer": _object({"user_id": {"type": "integer", "minimum": 1}}, ("user_id",)),
    "end_call": _object({}),
    "press_keys": _object({"digits": _string(32, 1, r"^[0-9w#*]+$")}, ("digits",)),
    "switch_language": _object(
        {"language": _string(35, 2, BCP47.pattern)}, ("language",)
    ),
}
GATED_TOOLS = {"press_keys": "send_digits", "switch_language": "language_switch"}


def tool_allowed(key, active):
    """A provider-gated tool exists only while its flag is true."""
    return key not in GATED_TOOLS or bool(active[GATED_TOOLS[key]])


class VoiceMLAgentTool(models.Model):
    _name = "voiceml.agent.tool"
    _description = "VoiceML Agent Tool"
    _order = "id"

    key = fields.Char(required=True, readonly=True)
    name = fields.Char(required=True, readonly=True)
    description = fields.Text(readonly=True)

    _key_uniq = models.Constraint("UNIQUE (key)", "The tool key must be unique.")


class VoiceMLAgent(models.Model):
    _name = "voiceml.agent"
    _description = "VoiceML AI Agent"
    _inherit = ["voiceml.target.mixin"]
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    language = fields.Char(required=True, default="en-US")
    voice = fields.Char(help="A voice ID of the account's text-to-speech provider.")
    welcome_greeting = fields.Text(
        required=True,
        default="Hello, you are speaking with an AI assistant. How can I help you?",
    )
    system_prompt = fields.Text(required=True, default="Help the caller concisely.")
    tool_ids = fields.Many2many("voiceml.agent.tool", string="Enabled Tools")
    handoff_user_ids = fields.Many2many(
        "res.users", "voiceml_agent_handoff_rel", string="Handoff Targets"
    )
    max_duration = fields.Integer("Maximum Call Duration", default=600, help="Seconds.")
    max_turns = fields.Integer(default=30)
    record_call = fields.Boolean("Record Calls")
    call_start = fields.Float("Calling Window Starts", default=9.0, help="Hour, 0-24.")
    call_end = fields.Float("Calling Window Ends", default=17.0, help="Hour, 0-24.")
    call_timezone = fields.Selection(_tzs, default="UTC", required=True)
    call_use_partner_tz = fields.Boolean(
        "Use the Contact's Timezone",
        help="Check the calling window in the contact's own timezone when it has "
        "one, instead of the calling timezone above. Leave this off unless your "
        "contacts' timezones are maintained: Odoo fills a new contact's timezone "
        "with the timezone of the user who creates it, not the contact's.",
    )
    interruptible = fields.Selection(
        [
            ("any", "Any input"),
            ("speech", "Speech"),
            ("dtmf", "DTMF"),
            ("none", "None"),
        ],
        default="any",
    )
    speech_timeout = fields.Integer(
        "Speech Timeout (ms)", help="Zero: provider default."
    )
    tts_provider = fields.Selection(
        [("Google", "Google"), ("Amazon", "Amazon"), ("ElevenLabs", "ElevenLabs")],
        "TTS Provider",
    )
    transcription_provider = fields.Selection(
        [("Google", "Google"), ("Deepgram", "Deepgram")]
    )
    per_call_provider = fields.Boolean(compute="_compute_provider_flags")
    honours_interruptible = fields.Boolean(compute="_compute_provider_flags")
    honours_speech_timeout = fields.Boolean(compute="_compute_provider_flags")

    @api.depends("company_id.voiceml_provider")
    def _compute_provider_flags(self):
        for agent in self:
            current = profile.get(self.env, agent.company_id.voiceml_provider)
            honoured = current["relay_attributes"]
            agent.per_call_provider = current["provider_attributes"] == "per_call"
            agent.honours_interruptible = honoured == "*" or "interruptible" in honoured
            agent.honours_speech_timeout = (
                honoured == "*" or "speechTimeout" in honoured
            )

    @api.constrains(
        "language",
        "voice",
        "welcome_greeting",
        "system_prompt",
        "max_duration",
        "max_turns",
        "call_start",
        "call_end",
        "call_timezone",
        "speech_timeout",
        "tool_ids",
        "company_id",
    )
    def _check_agent(self):
        for agent in self:
            errors = (
                not BCP47.fullmatch(agent.language or ""),
                len(agent.voice or "") > 100,
                not AI_DISCLOSURE.search(agent.welcome_greeting or "")
                or len(agent.welcome_greeting) > 500,
                not (agent.system_prompt or "").strip()
                or len(agent.system_prompt) > 20000,
                not 10 <= agent.max_duration <= 14400,
                not 1 <= agent.max_turns <= 100,
                not 0 <= agent.call_start <= 24 or not 0 <= agent.call_end <= 24,
                agent.call_timezone not in dict(_tzs),
                not 0 <= agent.speech_timeout <= 5000 or 0 < agent.speech_timeout < 600,
            )
            if any(errors):
                raise ValidationError(
                    self.env._(
                        "Check the agent's language, greeting, limits and window."
                    )
                )
            current = profile.get(self.env, agent.company_id.voiceml_provider)
            if any(not tool_allowed(tool.key, current) for tool in agent.tool_ids):
                raise ValidationError(
                    self.env._("The provider does not support an enabled tool.")
                )

    @api.constrains("target_model_id")
    def _check_record_target(self):
        for agent in self.filtered("target_model_id"):
            fields_map = self.env[agent.target_model_id.model]._fields
            if not agent._voiceml_record_mapping(fields_map):
                raise ValidationError(
                    self.env._(
                        "The record target needs a name, description and partner link."
                    )
                )

    def _voiceml_record_mapping(self, fields_map):
        """The (description, partner link) fields, or None when no record fits."""
        self.ensure_one()
        link = self._voiceml_partner_link(fields_map)
        text = next(
            (name for name in ("description", "comment") if name in fields_map), None
        )
        return (text, link) if link and text and "name" in fields_map else None

    def _voiceml_twiml(self, binding=None):
        """The <Connect> document: call data is resolved through Odoo, never markup.

        ``binding`` is the call's relay secret, sent in the relay URL.
        """
        self.ensure_one()
        # the relay URL and provider are not secrets; the webhook user may not
        # read res.company, so they are read here explicitly
        company = self.company_id.sudo()
        if not company.voiceml_relay_url:
            raise UserError(self.env._("Set the company's public relay URL first."))
        current = profile.get(self.env, company.voiceml_provider)
        attrs = {
            "url": f"{company.voiceml_relay_url.rstrip('/')}/ws/{company.id}"
            + (f"?t={binding}" if binding else ""),
            "language": self.language,
            "voice": self.voice or None,
            "welcomeGreeting": self.welcome_greeting,
            "dtmfDetection": True,
            "interruptible": self.interruptible or None,
            "speechTimeout": self.speech_timeout or None,
            "applicationReconnect": True,
        }
        if current["provider_attributes"] == "per_call":
            attrs.update(
                ttsProvider=self.tts_provider or None,
                transcriptionProvider=self.transcription_provider or None,
            )
        honoured = current["relay_attributes"]
        if honoured != "*":  # url and dtmfDetection are always sent
            keep = {"url", "dtmfDetection", *honoured}
            attrs = {name: value for name, value in attrs.items() if name in keep}
        return response(
            E(
                "Connect",
                E("ConversationRelay", **attrs),
                action=company._voiceml_signed_url(
                    f"/voiceml/webhook/agent/{self.id}/done"
                ),
            )
        )

    def _voiceml_connect(self, params):
        self.ensure_one()
        # retry: called first by the number webhook, before any provider request
        call = self.env["voiceml.call"]._voiceml_log(
            self.company_id,
            params.get("CallSid"),
            "inbound",
            params.get("From"),
            params.get("To"),
            retry=True,
            agent_id=self.id,
        )
        if not call or not self.active or not self.company_id.sudo().voiceml_relay_url:
            spoken = self.company_id._voiceml_spoken()
            return response(
                say(spoken, spoken._("Sorry, this call cannot be connected.")),
                E("Hangup"),
            )
        binding = call.sudo().relay_binding
        if not binding:
            binding = call._voiceml_relay_new_binding()
            call.sudo().relay_binding = binding
        return self._voiceml_twiml(binding)

    def _voiceml_start_recording(self, call):
        """Reserve recording under the call lock, then ask after commit.

        The reservation makes concurrent starts record once. The provider call is
        deliberately outside that lock, so a slow provider cannot delay webhooks.
        """
        self.ensure_one()
        url = call.company_id._voiceml_signed_url("/voiceml/webhook/recording")
        if not (self.record_call and url):
            return
        if call.recording_requested or call.recording_sid:
            return  # asked once: a restarted session records no second file
        call.recording_requested = True
        self.env.cr.postcommit.add(
            partial(self._voiceml_start_recording_after_commit, call.id, self.id, url)
        )

    @api.model
    def _voiceml_start_recording_after_commit(self, call_id, agent_id, url):
        """Start the reserved recording without holding the call's row lock.

        It runs inside the commit of a start the relay was already granted:
        nothing may escape, or the relay is told the start failed.
        """
        try:
            self._voiceml_start_reserved_recording(call_id, agent_id, url)
        except Exception:  # noqa: BLE001 - a granted start stays granted
            _logger.exception("Recording of agent call %s not started", call_id)

    @api.model
    def _voiceml_start_reserved_recording(self, call_id, agent_id, url):
        call = self.env["voiceml.call"].browse(call_id)
        agent = self.env["voiceml.agent"].browse(agent_id)
        if (
            not call.exists()
            or not agent.exists()
            or not agent.record_call
            or not call.recording_requested
            or call.recording_sid
        ):
            return
        try:
            with client.client(call.company_id) as sdk:
                sdk.calls.start_recording(
                    call.sid,
                    StartRecordingRequest(
                        recording_status_callback=url,
                        recording_status_callback_method="POST",
                        recording_status_callback_event=["completed"],
                    ),
                )
        except Exception as exc:
            _logger.warning("Recording of agent call %s not started: %s", call.sid, exc)
            self._voiceml_clear_recording_request(call_id)

    @api.model
    def _voiceml_clear_recording_request(self, call_id):
        """Release a failed reservation so a later start can retry it."""
        with self.env.registry.cursor() as cr:
            fresh = self.env(cr=cr)
            call = fresh["voiceml.call"].browse(call_id)
            if call.exists():
                if call.recording_requested and not call.recording_sid:
                    call.recording_requested = False
                return
        # A call created in the current transaction is not visible to a fresh
        # cursor. Use that environment when the committed call is unavailable.
        call = self.env["voiceml.call"].browse(call_id)
        if call.exists() and call.recording_requested and not call.recording_sid:
            call.recording_requested = False

    def _voiceml_window_open(self, partner, now):
        self.ensure_one()
        # the agent's calling timezone rules; a contact's timezone is Odoo's
        # guess (its creator's) unless the agent is told that it is maintained
        zone = (self.call_use_partner_tz and partner.tz) or self.call_timezone
        try:
            local = now.astimezone(ZoneInfo(zone))
        except ZoneInfoNotFoundError:
            return False
        hour = local.hour + local.minute / 60
        if self.call_start == self.call_end:
            return True
        if self.call_start < self.call_end:
            return self.call_start <= hour < self.call_end
        return hour >= self.call_start or hour < self.call_end

    def action_call_partner(self):
        self.ensure_one()
        partner = self.env["res.partner"].browse(
            self.env.context.get("voiceml_partner_id")
        )
        if not partner:
            raise UserError(
                self.env._("Open the agent from a contact to call that contact.")
            )
        call = partner.voiceml_agent_call(self)
        return {
            "type": "ir.actions.act_window",
            "res_model": "voiceml.call",
            "res_id": call.id,
            "view_mode": "form",
        }
