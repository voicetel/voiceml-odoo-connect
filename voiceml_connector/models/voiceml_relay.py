from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import plaintext2html

from ..tools import profile
from ..tools.jsonschema import SchemaError, validate
from .voiceml_agent import TOOL_SCHEMAS, tool_allowed
from .voiceml_call import CALL_SID, OUTCOMES, STATUS_RANK

RELAY_GROUP = "voiceml_connector.group_voiceml_relay"


class VoiceMLRelay(models.Model):
    """The JSON-2 surface of the call log for the relay user, and nothing else."""

    _inherit = "voiceml.call"

    relay_finished_at = fields.Datetime(
        readonly=True, help="When the relay delivered the session's result."
    )
    recording_requested = fields.Boolean(
        readonly=True, help="The provider was asked to record this agent call."
    )

    def _voiceml_relay_guard(self):
        if not self.env.user.has_group(RELAY_GROUP):
            raise AccessError(
                self.env._("Only the VoiceML relay user can call this method.")
            )

    def _voiceml_relay_companies(self):
        return self.env.user.sudo()._get_company_ids()

    def _voiceml_relay_company(self, company_id):
        self._voiceml_relay_guard()
        if (
            type(company_id) is not int
            or company_id not in self._voiceml_relay_companies()
        ):
            raise UserError(self.env._("Unknown company."))
        return self.env["res.company"].sudo().browse(company_id)

    def _voiceml_relay_call(self, call_sid, company_id=None, live=True):
        """The agent call in a relay company; one superuser search after checks.

        ``live`` also refuses a call that has ended or already has an outcome.
        """
        self._voiceml_relay_guard()
        if not isinstance(call_sid, str) or not CALL_SID.fullmatch(call_sid):
            raise UserError(self.env._("Unknown agent call."))
        domain = [("sid", "=", call_sid), ("agent_id", "!=", False)]
        if company_id is not None:
            domain.append(("company_id", "=", company_id))
        call = self.sudo().search(domain, limit=1)
        over = live and (
            call.agent_outcome or STATUS_RANK[call.status or "queued"] == 4
        )
        if (
            not call
            or over
            or call.company_id.id not in self._voiceml_relay_companies()
        ):
            raise UserError(self.env._("Unknown agent call."))
        return call

    def voiceml_relay_verify(self, company_id, url, signature):
        """Check the relay handshake's signature; the API key never leaves Odoo."""
        company = self._voiceml_relay_company(company_id)
        base = (company.voiceml_relay_url or "").rstrip("/")
        url = url if isinstance(url, str) and len(url) <= 2048 else ""
        if not base or url != f"{base}/ws/{company.id}":
            return False
        return company._voiceml_verify(url, [], signature)

    def voiceml_relay_start(self, call_sid, company_id):
        if type(company_id) is not int:  # never a call of whichever company
            raise UserError(self.env._("Unknown agent call."))
        call = self._voiceml_relay_call(call_sid, company_id)
        agent, company = call.agent_id, call.company_id
        if not agent.active:
            raise UserError(self.env._("This agent call cannot start a session."))
        llm = (
            company.voiceml_llm_url,
            company.voiceml_llm_model,
            company.voiceml_llm_key,
        )
        if not all(llm):
            raise UserError(
                self.env._("The company's language model settings are incomplete.")
            )
        current = profile.get(self.env, company.voiceml_provider)
        agent._voiceml_start_recording(call)
        return {
            "agent": {
                "prompt": agent.system_prompt,
                "greeting": agent.welcome_greeting,
                "language": agent.language,
                "voice": agent.voice or "",
                "max_duration": agent.max_duration,
                "max_turns": agent.max_turns,
            },
            "context": self._voiceml_contact(call),
            "tools": [
                {
                    "name": tool.key,
                    "description": tool.description,
                    "schema": TOOL_SCHEMAS[tool.key],
                }
                for tool in agent.tool_ids
                if tool.key in TOOL_SCHEMAS and tool_allowed(tool.key, current)
            ],
            "llm": dict(zip(("base_url", "model", "key"), llm, strict=False)),
            "profile": current,
        }

    def _voiceml_contact(self, call):
        partner = call.partner_id
        if not partner:
            return {}
        return {
            "name": partner.name or "",
            "company": partner.parent_id.name or "",
            "open_activities": len(partner.activity_ids),
        }

    def voiceml_relay_tool(self, call_sid, name, args):
        call = self._voiceml_relay_call(call_sid)
        agent = call.agent_id
        current = profile.get(self.env, call.company_id.voiceml_provider)
        if (
            name not in TOOL_SCHEMAS
            or name not in agent.tool_ids.mapped("key")
            or not tool_allowed(name, current)
        ):
            raise AccessError(
                self.env._("This tool is not enabled for the call's agent.")
            )
        try:
            validate(args, TOOL_SCHEMAS[name])
        except SchemaError as exc:
            raise UserError(self.env._("Invalid tool arguments: %s", exc)) from exc
        if name == "update_contact" and not args:
            raise UserError(self.env._("Provide a name or an email to update."))
        # every handler is fixed by the validated name and bound to ``call``
        return getattr(self, f"_voiceml_tool_{name}")(call, args)

    def _voiceml_tool_find_contact(self, call, args):
        return self._voiceml_contact(call)

    def _voiceml_tool_update_contact(self, call, args):
        self._voiceml_contact_required(call, "update")
        # caller ID is not identity: never move a login's reset mail on its say-so
        if call.partner_id.with_context(active_test=False).user_ids:
            raise UserError(self.env._("A person must update a contact with a login."))
        # nor rename a company because its main number is on the display
        companies = self.env["res.company"].sudo().with_context(active_test=False)
        if companies.search_count([("partner_id", "=", call.partner_id.id)], limit=1):
            raise UserError(self.env._("A person must update a company's own contact."))
        call.partner_id.write(args)
        return self._voiceml_contact(call)

    def _voiceml_tool_create_record(self, call, args):
        agent = call.agent_id
        if not agent.target_model_id:
            raise UserError(self.env._("This agent has no usable record target."))
        model = call.env[agent.target_model_id.model]
        mapping = agent._voiceml_record_mapping(model._fields)
        if not mapping:
            raise UserError(self.env._("This agent has no usable record target."))
        text, link = mapping
        if not args["name"].strip():
            raise UserError(self.env._("The record name cannot be blank."))
        # only an administrator's target and defaults, plus the schema-checked values
        values = agent._voiceml_target_defaults()
        caller = call.from_number if call.direction == "inbound" else call.to_number
        description = f"{args['description']}\n{caller or ''}".strip()
        if model._fields[text].type == "html":
            description = plaintext2html(description)
        values.update(
            {"name": args["name"].strip(), text: description, link: call.partner_id.id}
        )
        if "company_id" in model._fields:
            values["company_id"] = call.company_id.id
        record = model.create(values)
        return {"id": record.id, "model": model._name, "name": record.name}

    def _voiceml_handoff_user(self, call, user_id, reachable=False):
        user = call.agent_id.handoff_user_ids.filtered(
            lambda item: item.id == user_id
            and call.company_id in item.company_ids
            and (not reachable or item.sudo()._voiceml_reachable(call.company_id))
        )
        if not user:
            raise UserError(self.env._("This user is not an available handoff target."))
        return user

    def _voiceml_contact_required(self, call, what):
        if not call.partner_id:
            raise UserError(self.env._("This call has no contact to %s.", what))

    def _voiceml_tool_schedule_callback(self, call, args):
        self._voiceml_contact_required(call, "schedule a callback")
        user = self._voiceml_handoff_user(call, args["user_id"])
        try:
            due = date.fromisoformat(args["due_date"])
        except ValueError as exc:
            raise UserError(
                self.env._("The callback due date must be YYYY-MM-DD.")
            ) from exc
        # "today" is the agent's day, not UTC's: west of UTC it starts later
        try:
            today = datetime.now(ZoneInfo(call.agent_id.call_timezone or "UTC")).date()
        except ZoneInfoNotFoundError:
            today = fields.Date.today()
        if due < today:
            raise UserError(self.env._("The callback due date is in the past."))
        activity = call.partner_id.activity_schedule(
            act_type_xmlid="mail.mail_activity_data_todo",
            date_deadline=due,
            summary=self.env._("VoiceML callback"),
            note=plaintext2html(args.get("note", "")),
            user_id=user.id,
        )
        return {"id": activity.id, "user_id": user.id, "due_date": due.isoformat()}

    def _voiceml_tool_log_note(self, call, args):
        self._voiceml_contact_required(call, "log a note")
        call.partner_id._message_log(body=plaintext2html(args["note"]))
        return {"ok": True}

    def _voiceml_tool_transfer(self, call, args):
        user = self._voiceml_handoff_user(call, args["user_id"], reachable=True)
        return {"action": "transfer", "user_id": user.id}

    def _voiceml_tool_end_call(self, call, args):
        return {"action": "hangup"}

    def _voiceml_tool_press_keys(self, call, args):
        return {"action": "sendDigits", "digits": args["digits"]}

    def _voiceml_tool_switch_language(self, call, args):
        return {"action": "language", "language": args["language"]}

    def voiceml_relay_finish(self, call_sid, transcript, summary, outcome):
        call = self._voiceml_relay_call(call_sid, live=False)
        if (
            not isinstance(transcript, str)
            or len(transcript) > 200000
            or not isinstance(summary, str)
            or len(summary) > 10000
            or outcome not in OUTCOMES
        ):
            raise UserError(self.env._("Invalid relay result."))
        # a repeated delivery changes nothing, even after an empty transcript
        if not call.relay_finished_at and not call.transcript:
            outcome = call.agent_outcome or outcome  # machine and error stand
            call.write(
                {
                    "transcript": transcript,
                    "summary": summary,
                    "agent_outcome": outcome,
                    "relay_finished_at": fields.Datetime.now(),
                }
            )
        return True
