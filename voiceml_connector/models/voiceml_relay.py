import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import plaintext2html

from ..tools import profile
from ..tools.jsonschema import SchemaError, validate
from .voiceml_agent import TOOL_SCHEMAS, tool_allowed
from .voiceml_call import CALL_SID, OUTCOMES, STATUS_RANK

RELAY_GROUP = "voiceml_connector.group_voiceml_relay"
# The relay names each WebSocket session in this context key of its requests. A
# context key is skipped by a connector that does not know it, and a relay that
# sends none is served as before, so either side can be upgraded first.
SESSION_KEY = "voiceml_relay_session"
SESSION = re.compile(r"[A-Za-z0-9_-]{16,64}")
# A session ends with its agent's maximum duration, and then has 15 seconds for the
# summary and 60 for the delivery: three minutes past the duration, no session
# that was given the call is left to hold it.
LEASE_GRACE = 180


def _joined(earlier, text, limit):
    """``text`` after what an earlier session delivered, cut at the start."""
    return "\n".join(part for part in (earlier, text) if part)[-limit:]


class VoiceMLRelay(models.Model):
    """The JSON-2 surface of the call log for the relay user, and nothing else."""

    _inherit = "voiceml.call"

    relay_finished_at = fields.Datetime(
        readonly=True, help="When the relay delivered the session's result."
    )
    recording_requested = fields.Boolean(
        readonly=True, help="The provider was asked to record this agent call."
    )
    # between relay processes the id is what lets one session act on the call
    relay_session = fields.Char(
        readonly=True,
        copy=False,
        groups="base.group_system",
        help="The relay session that holds this agent call, or held it last.",
    )
    relay_lease_until = fields.Datetime(
        readonly=True,
        copy=False,
        groups="base.group_system",
        help="Until when that session holds the call. Empty once it has finished.",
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

    def _voiceml_relay_session(self):
        """The id the relay gave its session, or None from a relay that names none."""
        session = self.env.context.get(SESSION_KEY)
        if session is None:
            return None
        if not isinstance(session, str) or not SESSION.fullmatch(session):
            raise UserError(self.env._("Invalid relay session."))
        return session

    def _voiceml_relay_call(self, call_sid, company_id=None, live=True):
        """The agent call in a relay company, locked: a superuser search after checks.

        ``live`` also refuses a call that has ended or has its final outcome.
        """
        self._voiceml_relay_guard()
        if not isinstance(call_sid, str) or not CALL_SID.fullmatch(call_sid):
            raise UserError(self.env._("Unknown agent call."))
        domain = [("sid", "=", call_sid), ("agent_id", "!=", False)]
        if company_id is not None:
            domain.append(("company_id", "=", company_id))
        call = self.sudo().search(domain, limit=1)
        if not call or call.company_id.id not in self._voiceml_relay_companies():
            raise UserError(self.env._("Unknown agent call."))
        # the relay's requests for one call run one after the other, and each
        # decides on what the one before it wrote, not on what was read earlier
        call._voiceml_relay_lock()
        call.invalidate_recordset()
        if live and (
            call._voiceml_agent_settled() or STATUS_RANK[call.status or "queued"] == 4
        ):
            raise UserError(self.env._("Unknown agent call."))
        return call

    def _voiceml_relay_lock(self):
        """Wait for the call's row and keep it until the request is committed."""
        self.ensure_one()
        # as an update of the row does, this leaves other rows free to refer to it
        self.env.cr.execute(
            "SELECT id FROM voiceml_call WHERE id = %s FOR NO KEY UPDATE", [self.id]
        )

    def _voiceml_relay_holds(self, session):
        """Whether ``session`` is the session that may act on the call."""
        self.ensure_one()
        if session:  # the one the call was given to, until its result is in
            return self.relay_session == session and bool(self.relay_lease_until)
        # a relay that names no session: wherever no named session holds the call
        until = self.relay_lease_until
        return not (until and until > fields.Datetime.now())

    def _voiceml_relay_lease(self, session):
        """Give the call to ``session`` for as long as a session can last."""
        self.ensure_one()
        now = fields.Datetime.now()
        held = bool(self.relay_lease_until and self.relay_lease_until > now)
        if held and self.relay_session != session:
            raise UserError(self.env._("Another relay session holds this agent call."))
        if session and self.relay_session == session and not self.relay_lease_until:
            # its result is in: a session does not start a second time
            raise UserError(self.env._("This agent call cannot start a session."))
        if session:
            life = self.agent_id.max_duration + LEASE_GRACE
            self.write(
                {
                    "relay_session": session,
                    "relay_lease_until": now + timedelta(seconds=life),
                }
            )
        elif self.relay_session:
            # what a named session left behind must not hold the call again
            self.write({"relay_session": False, "relay_lease_until": False})

    def voiceml_relay_verify(self, company_id, url, signature):
        """Check the relay handshake's signature; the API key never leaves Odoo."""
        company = self._voiceml_relay_company(company_id)
        base = (company.voiceml_relay_url or "").rstrip("/")
        url = url if isinstance(url, str) and len(url) <= 2048 else ""
        if not base or url != f"{base}/ws/{company.id}":
            return False
        return company._voiceml_verify(url, [], signature)

    def voiceml_relay_start(self, call_sid, company_id):
        """Open a session on the call, for the one relay session that may have it.

        A call has one live session. While the session named in the context holds
        the call, a start by any other is refused; the same session starting again
        gets the same answer. Another session can start once that one has finished
        without ending the call, or when its lease has run out.
        """
        if type(company_id) is not int:  # never a call of whichever company
            raise UserError(self.env._("Unknown agent call."))
        session = self._voiceml_relay_session()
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
        call._voiceml_relay_lease(session)
        agent._voiceml_start_recording(call)
        answer = {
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
        if session:
            # tells the relay that its session holds the call, and that this
            # connector takes the outcome of a session that was disconnected
            answer["session"] = session
        return answer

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
        if not call._voiceml_relay_holds(self._voiceml_relay_session()):
            raise UserError(
                self.env._("This relay session does not hold the agent call.")
            )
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
        session = self._voiceml_relay_session()
        call = self._voiceml_relay_call(call_sid, live=False)
        if (
            not isinstance(transcript, str)
            or len(transcript) > 200000
            or not isinstance(summary, str)
            or len(summary) > 10000
            or outcome not in OUTCOMES
        ):
            raise UserError(self.env._("Invalid relay result."))
        # The first delivery of the session that holds the call is stored. One
        # repeated, late, or from a session that does not hold the call changes
        # nothing, even after an empty transcript.
        if not call._voiceml_relay_holds(session):
            return True
        if not session and (call.relay_finished_at or call.transcript):
            return True  # a relay that names no session delivers once per call
        if call._voiceml_agent_settled():
            outcome = call.agent_outcome  # machine and error stand
        call.write(
            {
                # a session that follows a disconnected one adds to what that left
                "transcript": _joined(call.transcript, transcript, 200000),
                "summary": _joined(call.summary, summary, 10000),
                "agent_outcome": outcome,
                "relay_finished_at": fields.Datetime.now(),
                "relay_lease_until": False,
            }
        )
        return True
