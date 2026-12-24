"""Company-scoped inbound queues and agent pickup for the browser phone."""

import logging
import secrets
from datetime import timedelta
from itertools import pairwise
from statistics import median

import voiceml
from psycopg2.errors import UniqueViolation
from voiceml.models import CreateQueueRequest, DequeueRequest, UpdateQueueRequest

from odoo import api, fields, models
from odoo.exceptions import ConcurrencyError, UserError, ValidationError

from ..tools import client
from ..tools.markup import E, response
from ..tools.spoken import say
from .voiceml_call import CALL_SID, DURATION, STATUS_RANK
from .voiceml_number import E164
from .voiceml_queue_call import TERMINAL_QUEUE_STATES, _error_status

_logger = logging.getLogger(__name__)


class VoiceMLQueue(models.Model):
    _name = "voiceml.queue"
    _description = "VoiceML Inbound Queue"
    _order = "name, id"

    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        ondelete="cascade",
    )
    name = fields.Char(required=True)
    token = fields.Char(
        required=True,
        default=lambda self: secrets.token_hex(12),
        readonly=True,
        copy=False,
    )
    sid = fields.Char(readonly=True, copy=False)
    active = fields.Boolean(default=True)
    agent_ids = fields.Many2many(
        "res.users",
        "voiceml_queue_agent_rel",
        "queue_id",
        "user_id",
        "Agents",
        domain=[("share", "=", False)],
    )
    max_size = fields.Integer(default=100, required=True)
    wait_timeout = fields.Integer("Wait Timeout (seconds)", default=300, required=True)
    fallback_user_id = fields.Many2one(
        "res.users",
        ondelete="set null",
        domain=[("share", "=", False)],
    )
    entry_ids = fields.One2many("voiceml.queue.call", "queue_id")

    _name_uniq = models.Constraint(
        "UNIQUE (company_id, name)", "A queue name is used once per company."
    )

    def copy_data(self, default=None):
        """A duplicate needs a name of its own: names are unique per company."""
        vals_list = super().copy_data(default=default)
        if default and "name" in default:
            return vals_list
        return [
            dict(vals, name=self.env._("%s (copy)", queue.name))
            for queue, vals in zip(self, vals_list, strict=True)
        ]

    def write(self, vals):
        # The company is also part of the remote queue name and signed URLs.
        if "company_id" in vals and any(
            queue.company_id.id != vals["company_id"] for queue in self
        ):
            raise ValidationError(
                self.env._("Create a new queue to use a different company.")
            )
        return super().write(vals)

    @api.constrains(
        "company_id", "max_size", "wait_timeout", "agent_ids", "fallback_user_id"
    )
    def _check_queue(self):
        for queue in self:
            if not 1 <= queue.max_size <= 5000:
                raise ValidationError(self.env._("A queue holds 1 to 5000 callers."))
            if not 5 <= queue.wait_timeout <= 600:
                raise ValidationError(self.env._("A queue wait is 5 to 600 seconds."))
            for user in queue.agent_ids | queue.fallback_user_id:
                if queue.company_id not in user.company_ids:
                    raise ValidationError(
                        self.env._("Queue agents must belong to the queue's company.")
                    )

    def _agent_endpoints(self, user):
        """The destinations available to the agent picking up in Odoo."""
        company = self.company_id.sudo()
        if (
            user not in self.agent_ids
            or not user._voiceml_eligible(company)
            or user._voiceml_dnd()
            or not company._voiceml_phone_ready()
            or not user.with_user(user).has_group(
                "voiceml_connector.group_voiceml_user"
            )
        ):
            return False, False
        extension = user._voiceml_extension(company)
        return (
            user._voiceml_browser_client(company),
            extension._voiceml_sip_uri(company) if extension else False,
        )

    def _provider_name(self):
        self.ensure_one()
        namespace = self.env["res.users"]._voiceml_phone_namespace(self.company_id)
        return f"{namespace}_q_{self.token}"

    def _ensure_provider(self, sdk):
        """Find or create the provider queue and return its SID."""
        self.ensure_one()
        if self.sid:
            return self.sid
        name = self._provider_name()
        remote = None
        for candidate in sdk.queues.iter():
            if candidate.friendly_name == name:
                remote = candidate
                break
        if remote is None:
            remote = sdk.queues.create(
                CreateQueueRequest(friendly_name=name, max_size=self.max_size)
            )
        self.sid = remote.sid
        return self.sid

    def _provider_queue(self, sdk):
        """Recover a deleted queue once, strictly on a queue resource 404."""
        cached = self.sid
        try:
            return sdk.queues.get(self._ensure_provider(sdk))
        except voiceml.NotFoundError:
            if not cached:
                raise
            self.sid = False
            return sdk.queues.get(self._ensure_provider(sdk))

    def _caller_id(self):
        self.ensure_one()
        caller = (
            self.env["voiceml.caller.id"]
            .sudo()
            .search(
                [
                    ("company_id", "=", self.company_id.id),
                    ("state", "=", "validated"),
                    ("is_default", "=", True),
                ],
                limit=1,
            )
        )
        if not caller:
            raise UserError(
                self.env._(
                    "Sync a number, choose a caller ID and use an https base URL first."
                )
            )
        return caller.phone

    def _fallback(self, env, company, entry):
        """Return the fallback document once, and replay it exactly on retries."""
        from ..controllers.main import VoiceMLWebhooks, hangup

        entry = entry._wait_for_lock()
        entry.invalidate_recordset()
        if entry.fallback_document:
            return entry.fallback_document.encode()
        user = self.fallback_user_id
        if user and user.sudo()._voiceml_eligible(company):
            entry.call_id.user_id = user.id
            document = VoiceMLWebhooks()._dial_user(
                env, company, user, number=entry.number_id
            )
        else:
            document = hangup(
                env,
                env._("No agent is available right now. Please try again later."),
            )
        entry.fallback_document = document.decode()
        return document

    def _enqueue_document(self, entry):
        """Build and remember the initial Enqueue document for exact retries."""
        signed = self.company_id._voiceml_signed_url
        wait = signed(f"/voiceml/webhook/queue/wait/{entry.id}")
        left = signed(f"/voiceml/webhook/queue/left/{entry.id}")
        if not (wait and left):
            raise UserError(self.env._("Odoo's base URL must use https."))
        document = response(
            E(
                "Enqueue",
                self._provider_name(),
                waitUrl=wait,
                waitUrlMethod="POST",
                action=left,
                method="POST",
            )
        )
        entry.enqueue_document = document.decode()
        return document

    def _replay(self, env, entry):
        """Replay an initial number webhook without repeating its side effects."""
        from ..controllers.main import hangup

        entry = entry._wait_for_lock()
        entry.invalidate_recordset()
        if entry.enqueue_document:
            return entry.enqueue_document.encode()
        if entry.fallback_document:
            return entry.fallback_document.encode()
        if entry.state == "waiting":
            return self._enqueue_document(entry)
        if entry.state == "abandoned":
            return hangup(env)
        return response()

    def _enqueue(self, env, company, params, call, number=None):
        """Log and enqueue one inbound leg, or take the full/no-agent fallback."""
        from ..controllers.main import hangup

        self.ensure_one()
        sid = params.get("CallSid", "")
        if (
            not CALL_SID.fullmatch(sid)
            or self.company_id != company
            or not call
            or call.company_id != company
            or call.sid != sid
            or (number and number.company_id != company)
        ):
            return hangup(env)
        Entry = self.env["voiceml.queue.call"].sudo()
        existing = Entry.search(
            [("company_id", "=", company.id), ("call_sid", "=", sid)], limit=1
        )
        if existing:
            if existing.queue_id != self or not existing._consistent():
                return hangup(env)
            return self._replay(env, existing)
        try:
            with self.env.cr.savepoint():
                entry = Entry.create(
                    {
                        "queue_id": self.id,
                        "company_id": company.id,
                        "call_id": call.id,
                        "number_id": number.id if number else False,
                        "call_sid": sid,
                        "remote": params.get("From", ""),
                    }
                )
        except UniqueViolation:
            # A concurrent retry of the same provider leg replays its document.
            entry = Entry.search(
                [("company_id", "=", company.id), ("call_sid", "=", sid)], limit=1
            )
            if not entry:
                # It committed after this transaction began (REPEATABLE READ):
                # only a fresh transaction sees it. Nothing was asked of the
                # provider yet, so the webhook runs again and replays it.
                raise ConcurrencyError(
                    f"Queue entry of {sid} was made by a concurrent request"
                ) from None
            if entry.queue_id != self or not entry._consistent():
                return hangup(env)
            return self._replay(env, entry)
        if not self.active or not any(
            any(self._agent_endpoints(user)) for user in self.agent_ids
        ):
            entry._finish("done", "no_agents")
            return self._fallback(env, company, entry)
        try:
            with client.client(company) as sdk:
                remote = self._provider_queue(sdk)
                if remote.max_size != self.max_size:
                    remote = sdk.queues.update(
                        self.sid, UpdateQueueRequest(max_size=self.max_size)
                    )
                waiting = Entry.search_count(
                    [
                        ("queue_id", "=", self.id),
                        ("company_id", "=", company.id),
                        ("state", "in", ("waiting", "ringing")),
                    ]
                )
                if remote.current_size >= self.max_size or waiting > self.max_size:
                    entry._finish("full", "full")
                    return self._fallback(env, company, entry)
                document = self._enqueue_document(entry)
        except (voiceml.VoiceMLError, UserError) as exc:
            _logger.info("Queue %s could not enqueue %s: %s", self.id, sid, exc)
            entry._finish("done", "error")
            return self._fallback(env, company, entry)
        entry._notify()
        return document

    def _pickup_interval(self):
        """Typical seconds per pickup while callers were already waiting.

        Queue exits include abandonment. Use only recent verified answers,
        ignoring gaps where no one was known to be waiting. A smaller pool
        of eligible agents slows the forecast; new capacity is unproven.
        """
        now = fields.Datetime.now()
        answered = (
            self.env["voiceml.queue.call"]
            .sudo()
            .search(
                [
                    ("company_id", "=", self.company_id.id),
                    ("queue_id", "=", self.id),
                    ("answered_at", ">=", now - timedelta(minutes=30)),
                    ("answered_at", "<=", now),
                ],
                order="answered_at desc, id desc",
                limit=30,
            )
        )
        if len(answered) < 4 or answered[0].answered_at < now - timedelta(minutes=5):
            return None
        gaps = [
            (later.answered_at - earlier.answered_at).total_seconds()
            for later, earlier in pairwise(answered)
            if later.enqueued_at <= earlier.answered_at
            and later.answered_at > earlier.answered_at
        ]
        if len(gaps) < 3:
            return None
        agents = sum(any(self._agent_endpoints(user)) for user in self.agent_ids)
        if not agents:
            return None
        return median(gaps) * max(1, len(answered.agent_id) / agents)

    def _wait_position(self, company, params, entry):
        raw = params.get("QueuePosition", "")
        if raw.isascii() and raw.isdigit() and len(raw) <= 4 and 1 <= int(raw) <= 5000:
            return int(raw)
        # Some providers omit position. Fetch only this member, even if the
        # queue is longer than one page.
        try:
            with client.client(company) as sdk:
                member = sdk.queues.get_member(
                    self._ensure_provider(sdk), entry.call_sid
                )
                if member.call_sid == entry.call_sid and 1 <= member.position <= 5000:
                    return member.position
        except (voiceml.VoiceMLError, UserError) as exc:
            _logger.info("Queue %s position is unavailable: %s", self.id, exc)
        return None

    def _wait(self, env, company, params, entry_id):
        """Answer a waiting caller, or leave when its own timeout elapsed."""
        entry = self.env["voiceml.queue.call"]._for_callback(company, entry_id)
        if (
            not entry
            or entry.call_sid != params.get("CallSid")
            or entry.state in TERMINAL_QUEUE_STATES
            or entry._expired()
        ):
            return response(E("Leave"))
        if entry.agent_document or entry.state == "active":
            # A late wait poll must not tear down the agent call being established.
            return response(say(env, env._("Please hold.")), E("Pause", length=20))
        position = self._wait_position(company, params, entry)
        remaining = entry._remaining()
        elapsed = params.get("QueueTime", "")
        if elapsed.isascii() and elapsed.isdigit() and len(elapsed) <= 3:
            remaining = min(remaining, self.wait_timeout - int(elapsed))
        if remaining <= 0:
            return response(E("Leave"))
        message = env._("Please hold.")
        if position:
            message = env._("Please hold. You are number %s in the queue.", position)
            estimate = entry._estimate(position, self._pickup_interval())
            if estimate and estimate < remaining:
                message += " " + env._(
                    "Your estimated remaining wait is about %s seconds.", estimate
                )
        return response(say(env, message), E("Pause", length=min(20, remaining)))

    def _left_bridged(self, entry, params, terminal):
        call = entry.call_id
        if terminal:
            entry._finish("done", "completed")
        elif entry.state == "ringing" and entry.agent_id:
            entry.write({"state": "active"})
            entry._notify()
        elif not entry.agent_id:
            entry._finish("done", "completed")
        if call and params.get("CallStatus"):
            call._voiceml_status(params)
        return response()

    def _left_redirected(self, entry, terminal):
        agent_call = entry.agent_call_id
        if agent_call and agent_call.state in ("held", "parked", "conference"):
            # Hold, park and conference setup intentionally redirect the leg.
            entry._notify()
        elif terminal:
            entry._finish("done", "completed")
        else:
            # A redirect alone is not proof that the agent call ended.
            entry._notify()
        return response()

    def _left(self, env, company, params, entry_id):
        """Handle the provider's reason for a caller leaving the queue."""
        from ..controllers.main import hangup

        entry = self.env["voiceml.queue.call"]._for_callback(company, entry_id)
        if not entry or entry.call_sid != params.get("CallSid"):
            return hangup(env)
        if entry.fallback_document:
            return entry.fallback_document.encode()
        result = params.get("QueueResult", "")
        if result in ("leave", "error", "queue-full", "system-error"):
            if result == "queue-full":
                entry._finish("full", "queue-full")
            elif result == "leave":
                entry._finish("timeout", "timeout")
            else:
                entry._finish("done", result)
            return self._fallback(env, company, entry)
        if entry.state in TERMINAL_QUEUE_STATES:
            return response()
        terminal = (
            STATUS_RANK.get(params.get("CallStatus"), -1) == 4
            or STATUS_RANK.get(params.get("DialCallStatus"), -1) == 4
        )
        if result == "hangup":
            entry._finish("abandoned", "hangup")
            if entry.call_id and params.get("CallStatus"):
                entry.call_id._voiceml_status(params)
            return hangup(env)
        if result in ("bridged", "bridging-in-process"):
            return self._left_bridged(entry, params, terminal)
        if result in ("redirected", "redirected-from-bridged"):
            return self._left_redirected(entry, terminal)
        entry._finish("done", result or "completed")
        return hangup(env)

    def _agent_document(self, env, company, entry):
        """Ring the selected agent's browser or extension for this dequeued caller."""
        from ..controllers.main import hangup, recording_callback

        entry = entry._wait_for_lock()
        entry.invalidate_recordset()
        if entry.state in TERMINAL_QUEUE_STATES:
            return hangup(env)
        if entry.agent_document:
            return entry.agent_document.encode()
        if entry.state == "waiting" or not entry.agent_id:
            # the claim was given up while its dequeue was on its way: the caller
            # goes back in the queue for any agent, not to the fallback
            if entry.enqueue_document:
                return entry.enqueue_document.encode()
            return self._enqueue_document(entry)
        identity, uri = self._agent_endpoints(entry.agent_id)
        remaining = entry._remaining()
        if not (identity or uri):
            entry._finish("done", "no_agents")
            return self._fallback(env, company, entry)
        if remaining < 5:
            # The provider accepts 5..600; the overall queue deadline still wins.
            entry._finish("timeout", "timeout")
            return self._fallback(env, company, entry)
        caller_id = (
            entry.remote if E164.fullmatch(entry.remote or "") else self._caller_id()
        )
        left = company._voiceml_signed_url(
            f"/voiceml/webhook/queue/agent-left/{entry.id}"
        )
        answered = company._voiceml_signed_url(
            f"/voiceml/webhook/queue/answered/{entry.id}"
        )
        if not (left and answered):
            raise UserError(self.env._("Odoo's base URL must use https."))
        legs = []
        progress = {"statusCallback": answered, "statusCallbackEvent": "answered"}
        if identity:
            legs.append(
                E(
                    "Client",
                    E("Identity", identity),
                    E("Parameter", name="QueueEntry", value=entry.id),
                    **progress,
                )
            )
        if uri:
            legs.append(E("Sip", uri, **progress))
        record = {}
        if company.sudo().voiceml_browser_recording == "always":
            # every call answered in the browser is recorded, from the answer
            record = {
                "record": "record-from-answer",
                "recordingStatusCallback": recording_callback(company),
            }
        document = response(
            E(
                "Dial",
                *legs,
                action=left,
                method="POST",
                answerOnBridge=True,
                callerId=caller_id,
                timeout=min(remaining, 600),
                **record,
            )
        )
        entry.agent_document = document.decode()
        return document

    def _pickup(self, entry, user):
        """Claim this entry for an agent; the caller then invokes dequeue separately."""
        self.ensure_one()
        entry.ensure_one()
        if not entry._consistent() or user not in self.agent_ids:
            raise UserError(self.env._("You are not an agent of this queue."))
        if entry._expired():
            raise UserError(self.env._("This call is no longer waiting."))
        if entry.state == "ringing":
            if entry.agent_id == user:
                if not entry.agent_document:
                    entry.claimed_at = fields.Datetime.now()  # a retry is still alive
                return {
                    "remote": entry.remote or "",
                    "queue_id": self.id,
                    "entry_id": entry.id,
                    "state": entry.state,
                }
            if not entry._claim_stale():
                raise UserError(self.env._("Another agent is picking up this call."))
            # the other agent's claim never reached the provider: take it over
        elif entry.state != "waiting":
            raise UserError(self.env._("This call is no longer waiting."))
        if not any(self._agent_endpoints(user)):
            raise UserError(
                self.env._("This agent cannot take a browser or extension call.")
            )
        # Only local work happens under the claim lock. The provider call is a
        # separate RPC after this transaction commits.
        entry.write(
            {
                "state": "ringing",
                "agent_id": user.id,
                "claimed_at": fields.Datetime.now(),
                "end_reason": False,
            }
        )
        entry._notify()
        return {
            "remote": entry.remote or "",
            "queue_id": self.id,
            "entry_id": entry.id,
            "state": entry.state,
        }

    def _dequeue(self, entry, user):
        """Dequeue the claimed caller without holding its row lock across HTTP."""
        self.ensure_one()
        entry.ensure_one()
        if (
            not entry._consistent()
            or entry.agent_id != user
            or entry.state not in ("ringing", "active")
            or entry._expired()
            or not any(self._agent_endpoints(user))
        ):
            raise UserError(self.env._("This call is no longer waiting."))
        url = self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/queue/agent/{entry.id}"
        )
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https."))
        try:
            with client.client(self.company_id) as sdk:
                queue_sid = self._ensure_provider(sdk)
                sdk.queues.dequeue_member(
                    queue_sid,
                    entry.call_sid,
                    DequeueRequest(url=url, method="POST"),
                )
        except (voiceml.ApiError, UserError) as exc:
            if _error_status(exc) != 404:
                raise
            entry.invalidate_recordset()
            if not entry.agent_document:
                # A member 404 alone proves neither a previous dequeue nor a
                # disappeared call leg. Do not turn it into a false success or
                # destroy a fallback which may already be on its way.
                raise UserError(
                    self.env._(
                        "The provider could not dequeue this call. Retry the pickup."
                    )
                ) from exc
            # The stored agent document proves that the provider fetched the
            # dequeue destination before an earlier response was lost.
        # Lock and re-read only after provider HTTP has finished: a timeout or
        # agent-left callback may have won the race while the request was out, and
        # a change committed meanwhile surfaces as a retry, not as stale data. The
        # provider's fetch of the agent document waits the moment this one holds it.
        current = (
            self.env["voiceml.queue.call"].sudo()._for_update(self.company_id, entry.id)
        )
        if (
            not current
            or current.agent_id != user
            or current.state not in ("ringing", "active")
        ):
            raise UserError(self.env._("This call is no longer waiting."))
        current._notify()
        return {
            "remote": current.remote or "",
            "queue_id": self.id,
            "entry_id": current.id,
            "state": current.state,
        }

    def _answered(self, env, company, params, entry_id):
        """Authoritatively link an answered agent leg, even with recording off."""
        entry = self.env["voiceml.queue.call"]._for_callback(company, entry_id)
        parent = params.get("ParentCallSid") or (entry and entry.call_sid) or ""
        if (
            not entry
            or parent != entry.call_sid
            or not entry.agent_id
            or entry.state not in ("ringing", "active")
        ):
            return None
        try:
            with client.client(company) as sdk:
                item = (
                    self.env["voiceml.phone.call"]
                    .sudo()
                    ._for_control(
                        company,
                        entry.agent_id,
                        params.get("CallSid", ""),
                        sdk,
                        queue_entry=entry,
                    )
                )
                entry.invalidate_recordset()
                if (
                    entry.state not in ("ringing", "active")
                    or item.queue_entry_id != entry
                ):
                    raise UserError(self.env._("This call is no longer waiting."))
                # _for_control may already have linked this answer; the
                # idempotent join also covers an existing browser row.
                entry._agent_joined(item, params.get("CallSid", ""))
        except UserError:
            entry.invalidate_recordset()
            if entry.state in TERMINAL_QUEUE_STATES:
                # A delayed duplicate is acknowledged, never resurrected.
                return None
            raise
        return response()

    def _agent_left(self, env, company, params, entry_id):
        """Handle the actual Dial action shape for the agent's Client leg."""
        from ..controllers.main import hangup

        entry = self.env["voiceml.queue.call"]._for_callback(company, entry_id)
        if not entry or entry.call_sid != params.get("CallSid"):
            return hangup(env)
        if entry.fallback_document:
            return entry.fallback_document.encode()
        entry._wait_for_lock()
        entry.invalidate_recordset()
        if entry.fallback_document:
            return entry.fallback_document.encode()
        if entry.state in TERMINAL_QUEUE_STATES:
            # A late Dial action is acknowledged without creating a new
            # fallback or changing the terminal outcome.
            return response()
        status = params.get("DialCallStatus", "")
        bridged = params.get("DialBridged") == "true"
        agent_call = entry.agent_call_id
        if agent_call:
            # a hold, park or transfer of this call may hold it: wait, as for
            # the entry (an error answer here would drop the caller)
            agent_call._wait_for_lock()
            agent_call.invalidate_recordset()
        if agent_call and agent_call.state in ("held", "parked", "conference"):
            # Intentional control redirects are not call termination.
            entry._notify()
            return response()
        if (
            not bridged
            and STATUS_RANK.get(params.get("CallStatus", ""), -1) == 4
        ):
            # The caller hung up while the agent rang: no fallback for a call
            # that has ended.
            entry._finish("abandoned", "hangup")
            return response()
        call = entry.call_id
        if bridged:
            if entry.state == "ringing" and entry.agent_id:
                entry.write({"state": "active"})
                entry._notify()
            if entry.agent_id and not call.user_id:
                call.user_id = entry.agent_id
            # The Dial duration belongs to the selected agent leg. Only the
            # parent's own status callback can report its total elapsed time.
            duration = params.get("DialCallDuration", "")
            if DURATION.fullmatch(duration):
                entry.agent_duration = int(duration)
            if (
                STATUS_RANK.get(status, -1) == 4
                and entry.state == "active"
                or not entry.agent_id
            ):
                entry._finish("done", "completed")
            return response()
        # No answer, busy, failure or rejection takes the fallback.
        entry._finish("done", status or "no-answer")
        return self._fallback(env, company, entry)

    def _panel_data(self, user):
        """This agent's queue and its current waiting/ringing list."""
        self.ensure_one()
        Entry = self.env["voiceml.queue.call"].sudo()
        entries = Entry.search(
            [
                ("queue_id", "=", self.id),
                ("company_id", "=", self.company_id.id),
                ("state", "in", ("waiting", "ringing")),
            ],
            order="enqueued_at, id",
        ).filtered(lambda entry: entry._consistent() and not entry._expired())
        interval = self._pickup_interval() if entries else None
        # Positions as the provider counts them: a caller whose agent document
        # was sent has left its queue and has none; the callers after them
        # move up.
        waiting, position = [], 0
        for entry in entries:
            if entry.agent_document:
                waiting.append(entry._panel_data(user, None, interval))
                continue
            position += 1
            waiting.append(entry._panel_data(user, position, interval))
        return {
            "id": self.id,
            "name": self.name,
            "max_size": self.max_size,
            "wait_timeout": self.wait_timeout,
            "waiting": waiting,
        }
