"""One caller waiting in a company queue, and the agent who took it."""

import logging
from datetime import timedelta

import voiceml
from voiceml.models import DequeueRequest

from odoo import api, fields, models
from odoo.exceptions import LockError, UserError

from ..tools import client
from .voiceml_call import STATUS_RANK

_logger = logging.getLogger(__name__)
TERMINAL_QUEUE_STATES = ("done", "abandoned", "timeout", "full")


def _error_status(exc):
    """The provider status, including errors translated by tools.client."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        status = getattr(exc, "status_code", None)
        if status is not None:
            return status
        exc = exc.__cause__
    return None


class VoiceMLQueueCall(models.Model):
    _name = "voiceml.queue.call"
    _description = "Queued Browser Phone Call"
    _order = "enqueued_at, id"

    queue_id = fields.Many2one("voiceml.queue", required=True, ondelete="cascade")
    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    call_id = fields.Many2one("voiceml.call", required=True, ondelete="cascade")
    number_id = fields.Many2one("voiceml.number", readonly=True, ondelete="set null")
    call_sid = fields.Char(required=True, readonly=True, index=True)
    remote = fields.Char("Caller", readonly=True)
    state = fields.Selection(
        [
            ("waiting", "Waiting"),
            ("ringing", "Ringing Agent"),
            ("active", "With an Agent"),
            ("done", "Finished"),
            ("abandoned", "Abandoned"),
            ("timeout", "Timed Out"),
            ("full", "Queue Full"),
        ],
        required=True,
        default="waiting",
        readonly=True,
    )
    end_reason = fields.Char(readonly=True)
    enqueued_at = fields.Datetime(
        required=True, default=fields.Datetime.now, readonly=True
    )
    agent_id = fields.Many2one("res.users", readonly=True, ondelete="set null")
    agent_call_id = fields.Many2one(
        "voiceml.phone.call", readonly=True, ondelete="set null"
    )
    # Exact documents for idempotent provider retries; no side effects on replay.
    enqueue_document = fields.Text(readonly=True)
    agent_document = fields.Text(readonly=True)
    fallback_document = fields.Text(readonly=True)

    _call_sid_uniq = models.Constraint(
        "UNIQUE (call_sid)", "A provider leg waits in one queue entry."
    )

    @api.model
    def _for_update(self, company, entry_id):
        entry = self.search(
            [
                ("id", "=", entry_id if isinstance(entry_id, int) else 0),
                ("company_id", "=", company.id),
            ],
            limit=1,
        )
        if not entry:
            return self.browse()
        entry = entry.try_lock_for_update()
        if not entry:
            raise LockError("The queue entry is busy; retry the request.")
        entry.invalidate_recordset()
        return entry

    def _notify(self):
        for entry in self:
            for agent in entry.queue_id.agent_ids:
                entry.env["bus.bus"].sudo()._sendone(
                    agent.partner_id,
                    "voiceml_phone/queue",
                    {
                        "queue_id": entry.queue_id.id,
                        "entry_id": entry.id,
                        "state": entry.state,
                    },
                )

    def _finish(self, state, reason):
        for entry in self:
            if entry.state in TERMINAL_QUEUE_STATES:
                continue
            entry.write({"state": state, "end_reason": reason})
            # Set the terminal state first: ending the agent row calls back here.
            if entry.agent_call_id:
                entry.agent_call_id._end()
            entry._notify()

    def _agent_joined(self, call, sid):
        """The agent answered: link the row and assign the call log to them."""
        self.ensure_one()
        if self.state not in ("ringing", "active") or call.queue_entry_id != self:
            raise UserError(self.env._("This call is no longer waiting."))
        if (
            self.state == "active"
            and self.agent_call_id == call
            and self.call_id.user_id == call.user_id
        ):
            return
        self.write(
            {
                "state": "active",
                "agent_id": call.user_id.id,
                "agent_call_id": call.id,
                "end_reason": False,
            }
        )
        self.call_id.user_id = call.user_id.id
        self._notify()

    def _agent_row_ended(self, call, _previous_state):
        """An agent row ending finishes its entry, never a control redirect."""
        self.ensure_one()
        if self.state not in TERMINAL_QUEUE_STATES:
            self._finish("done", "completed")

    def _expire(self):
        """Mark a waiting entry whose own queue's wait elapsed.

        Once an agent document exists, the provider Dial action owns the
        ringing result, including an answer during its timeout grace window.
        """
        self.ensure_one()
        if self.state != "waiting":
            return False
        deadline = fields.Datetime.now() - timedelta(seconds=self.queue_id.wait_timeout)
        if self.enqueued_at >= deadline:
            return False
        self._finish("timeout", "timeout")
        return True

    def _current_if_same(self, entry, state, agent, enqueued_at):
        """Lock and return the entry only if the expected version is unchanged."""
        current = self._for_update(entry.company_id, entry.id)
        if (
            not current
            or current.state != state
            or current.agent_id != agent
            or current.enqueued_at != enqueued_at
        ):
            return self.browse()
        return current

    def _cron_apply(self, entry, state, agent, enqueued_at, action):
        """Apply one pending result after every provider request has finished."""
        current = self._current_if_same(entry, state, agent, enqueued_at)
        if not current:
            return
        if action == "abandoned":
            current._finish("abandoned", "hangup")
        elif action == "terminal":
            current._finish(
                "done" if current.state == "active" else "abandoned",
                "completed" if current.state == "active" else "hangup",
            )
        elif action == "timeout":
            current._finish("timeout", "timeout")
        elif action == "fallback-timeout" and current.fallback_document:
            # The member 404 may be a lost response, not a disappeared leg.
            current._finish("timeout", "timeout")

    @api.model
    def _cron_queue_cleanup(self, limit=0):
        """Reconcile ended legs and redirect only callers still waiting.

        The first phase performs all provider HTTP without entry locks. The
        second phase locks and applies pending results, so no lock survives
        into another iteration's provider request.
        """
        entries = self.search(
            [("state", "in", ("waiting", "ringing", "active"))],
            order="enqueued_at, id",
        )
        pending = []
        processed = 0
        for entry in entries:
            expected_state = entry.state
            expected_agent = entry.agent_id
            expected_enqueued = entry.enqueued_at
            deadline = fields.Datetime.now() - timedelta(
                seconds=entry.queue_id.wait_timeout
            )
            stale = expected_enqueued < deadline
            try:
                with client.client(entry.company_id) as sdk:
                    try:
                        remote = sdk.calls.get(entry.call_sid)
                    except (voiceml.ApiError, UserError) as exc:
                        if _error_status(exc) == 404:
                            pending.append(
                                (
                                    entry,
                                    expected_state,
                                    expected_agent,
                                    expected_enqueued,
                                    "abandoned",
                                )
                            )
                        else:
                            _logger.info(
                                "Queue entry %s status check failed: %s", entry.id, exc
                            )
                        continue
                    # Compare after the response, without holding a lock across HTTP.
                    entry.invalidate_recordset()
                    if (
                        entry.state != expected_state
                        or entry.agent_id != expected_agent
                        or entry.enqueued_at != expected_enqueued
                    ):
                        continue
                    if STATUS_RANK.get(remote.status, -1) == 4:
                        pending.append(
                            (
                                entry,
                                expected_state,
                                expected_agent,
                                expected_enqueued,
                                "terminal",
                            )
                        )
                        continue
                    if expected_state != "waiting" or not stale:
                        # Active calls and the provider Dial timeout own these phases.
                        continue
                    if limit and processed >= limit:
                        break
                    processed += 1
                    url = entry.company_id._voiceml_signed_url(
                        f"/voiceml/webhook/queue/fallback/{entry.id}"
                    )
                    if not url:
                        raise UserError(self.env._("Odoo's base URL must use https."))
                    queue_sid = entry.queue_id._ensure_provider(sdk)
                    try:
                        sdk.queues.dequeue_member(
                            queue_sid,
                            entry.call_sid,
                            DequeueRequest(url=url, method="POST"),
                        )
                    except (voiceml.ApiError, UserError) as exc:
                        if _error_status(exc) == 404:
                            # A member 404 is not a call-leg 404. It can be the
                            # retry of a dequeue whose response was lost. Never
                            # discard a fallback that may already have been sent.
                            entry.invalidate_recordset()
                            if entry.fallback_document:
                                pending.append(
                                    (
                                        entry,
                                        expected_state,
                                        expected_agent,
                                        expected_enqueued,
                                        "fallback-timeout",
                                    )
                                )
                            _logger.info(
                                "Queue entry %s dequeue is unconfirmed: %s",
                                entry.id,
                                exc,
                            )
                        else:
                            _logger.info(
                                "Queue entry %s dequeue failed: %s", entry.id, exc
                            )
                        continue
                    pending.append(
                        (
                            entry,
                            expected_state,
                            expected_agent,
                            expected_enqueued,
                            "timeout",
                        )
                    )
            except (voiceml.ApiError, UserError) as exc:
                _logger.info("Queue entry %s cleanup failed: %s", entry.id, exc)

        # No provider HTTP follows this phase. Locks taken here therefore
        # cannot block a callback needed by a later provider request.
        for entry, state, agent, enqueued_at, action in pending:
            try:
                self._cron_apply(entry, state, agent, enqueued_at, action)
            except (voiceml.ApiError, UserError) as exc:
                _logger.info("Queue entry %s cleanup failed: %s", entry.id, exc)

    def _panel_data(self, user, position):
        self.ensure_one()
        partner = self.call_id.partner_id
        name = ""
        if partner and partner.with_user(user).has_access("read"):
            name = partner.display_name
        wait_time = max(
            0,
            int((fields.Datetime.now() - self.enqueued_at).total_seconds()),
        )
        return {
            "id": self.id,
            "remote": self.remote or "",
            "name": name,
            "state": self.state,
            "since": fields.Datetime.to_string(self.enqueued_at),
            "wait_time": wait_time,
            "position": position,
            "agent_id": self.agent_id.id or False,
            "agent_name": self.agent_id.name or "",
        }
