"""One caller waiting in a company queue, and the agent who took it."""

import logging
from datetime import timedelta
from math import ceil

import voiceml
from psycopg2.errors import DeadlockDetected, LockNotAvailable, SerializationFailure
from voiceml.models import DequeueRequest

from odoo import api, fields, models
from odoo.exceptions import LockError, UserError
from odoo.tools import SQL

from ..tools import client
from .voiceml_call import STATUS_RANK

_logger = logging.getLogger(__name__)
TERMINAL_QUEUE_STATES = ("done", "abandoned", "timeout", "full")
# A pickup claim whose dequeue never reached the provider is given up after this
# long; longer than one provider request (tools.client.TIMEOUT) and its retry.
CLAIM_SECONDS = 45
# How long a webhook waits for an entry another transaction holds: a provider
# fetch answered with an error drops the caller.
LOCK_WAIT = "5s"


# the queue clean-up: entries per company and run, and the seconds of a
# scheduled run kept for applying and committing what was asked
CLEANUP_BATCH = 100
CLEANUP_MARGIN = 30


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
    _check_company_auto = True

    queue_id = fields.Many2one(
        "voiceml.queue", required=True, ondelete="cascade", check_company=True
    )
    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    call_id = fields.Many2one(
        "voiceml.call", required=True, ondelete="cascade", check_company=True
    )
    number_id = fields.Many2one(
        "voiceml.number", readonly=True, ondelete="set null", check_company=True
    )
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
    answered_at = fields.Datetime(readonly=True, index=True)
    agent_duration = fields.Integer("Agent Talk Time (seconds)", readonly=True)
    agent_id = fields.Many2one("res.users", readonly=True, ondelete="set null")
    agent_call_id = fields.Many2one(
        "voiceml.phone.call", readonly=True, ondelete="set null"
    )
    # Exact documents for idempotent provider retries; no side effects on replay.
    enqueue_document = fields.Text(readonly=True)
    claimed_at = fields.Datetime(readonly=True, copy=False)
    agent_document = fields.Text(readonly=True)
    fallback_document = fields.Text(readonly=True)

    _call_sid_uniq = models.Constraint(
        "UNIQUE (call_sid)", "A provider leg waits in one queue entry."
    )

    def _consistent(self):
        """Reject legacy links left behind by moving a queue across companies."""
        self.ensure_one()
        return (
            self.company_id == self.queue_id.company_id == self.call_id.company_id
            and self.call_id.sid == self.call_sid
            and (not self.number_id or self.number_id.company_id == self.company_id)
        )

    @api.model
    def _for_callback(self, company, entry_id):
        entry = self.sudo().search(
            [("id", "=", entry_id), ("company_id", "=", company.id)], limit=1
        )
        return entry if entry and entry._consistent() else self.browse()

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
        entry = entry._wait_for_lock()
        entry.invalidate_recordset()
        return entry if entry._consistent() else self.browse()

    def _wait_for_lock(self):
        """Lock this entry, waiting a little for the transaction that holds it.

        When that one committed a change, Postgres refuses the lock with a
        serialization failure and Odoo runs the request again on fresh data.
        """
        self.ensure_one()
        cr = self.env.cr
        try:
            with cr.savepoint():
                cr.execute(SQL("SET LOCAL lock_timeout = %s", LOCK_WAIT))
                cr.execute(
                    SQL(
                        "SELECT id FROM %s WHERE id = %s FOR UPDATE",
                        SQL.identifier(self._table),
                        self.id,
                    )
                )
                cr.execute(SQL("SET LOCAL lock_timeout = DEFAULT"))
        except LockNotAvailable as exc:
            raise LockError("The queue entry is busy; retry the request.") from exc
        return self

    def _claim_stale(self):
        """Whether a pickup claim never reached the provider and can be given up."""
        self.ensure_one()
        if self.state != "ringing" or self.agent_document:
            return False
        since = self.claimed_at or self.write_date
        if since and fields.Datetime.now() - since > timedelta(seconds=CLAIM_SECONDS):
            return True
        # the claimant can no longer take the call (Do Not Disturb, no phone)
        return not any(self.queue_id._agent_endpoints(self.agent_id))

    def _release_claim(self):
        """Give a stale claim back to the queue for any agent."""
        for entry in self:
            entry.write({"state": "waiting", "agent_id": False, "claimed_at": False})
            entry._notify()

    def _notify(self):
        for entry in self:
            if not entry._consistent():
                continue
            for agent in entry.queue_id.agent_ids:
                if not agent._voiceml_eligible(entry.company_id) or not agent.with_user(
                    agent
                ).has_group("voiceml_connector.group_voiceml_user"):
                    continue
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
        if (
            self.state not in ("ringing", "active")
            or call.queue_entry_id != self
            or not self._consistent()
            or call.company_id != self.company_id
        ):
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
                "answered_at": self.answered_at or fields.Datetime.now(),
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

    def _remaining(self):
        """Seconds left under the original deadline, including a pending claim."""
        self.ensure_one()
        deadline = self.enqueued_at + timedelta(seconds=self.queue_id.wait_timeout)
        return int((deadline - fields.Datetime.now()).total_seconds())

    def _expired(self):
        # Only a fetched Dial document transfers timeout ownership to the
        # provider. Reading the panel or replying Leave does not confirm exit.
        return (
            self.state in ("waiting", "ringing")
            and not self.agent_document
            and self._remaining() <= 0
        )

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
        if action in ("timeout", "fallback-timeout") and not current._expired():
            return
        if action == "release":
            if current._claim_stale():
                current._release_claim()
        elif action == "abandoned":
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
    def _cron_queue_cleanup(self, limit=0, batch=CLEANUP_BATCH):
        """Reconcile ended legs and redirect only callers still waiting.

        Company by company, at most ``batch`` entries each, oldest first. Each
        company's results are applied, and in a scheduled run committed,
        before the next company's provider is asked: one company's slow or
        unreachable provider holds up nobody else, and an unreachable one is
        left for the next run after its first failure. Within a company the
        first phase performs all provider HTTP without entry locks; the second
        locks and applies, so no lock survives into a provider request.
        ``limit``: at most this many callers redirected to their fallback.
        """
        live = [("state", "in", ("waiting", "ringing", "active"))]
        companies = self.env["res.company"].browse(
            company.id for [company] in self._read_group(live, ["company_id"])
        )
        dequeued = 0
        for company in companies:
            if limit and dequeued >= limit:
                break
            # Callers still waiting or ringing first: their timeout and fallback
            # cannot wait behind long calls in progress, which fill the rest.
            mine = [("company_id", "=", company.id)]
            entries = self.search(
                [*mine, ("state", "in", ("waiting", "ringing"))],
                order="enqueued_at, id",
                limit=batch,
            )
            if len(entries) < batch:
                entries |= self.search(
                    [*mine, ("state", "=", "active")],
                    order="enqueued_at, id",
                    limit=batch - len(entries),
                )
            pending, count = self._cron_check(
                company, entries, limit - dequeued if limit else 0
            )
            dequeued += count
            # No provider HTTP follows this phase. Locks taken here therefore
            # cannot block a callback needed by a later provider request.
            self._cron_apply_all(pending)
            if self.env.context.get("cron_id"):
                # keep this company's results; stop while there is time left
                if self.env["ir.cron"]._commit_progress(len(entries)) < CLEANUP_MARGIN:
                    break

    @api.model
    def _cron_check(self, company, entries, limit):
        """Ask the provider about ``entries`` of ``company``; nothing locked.

        The results to apply, and how many callers were sent to their fallback.
        """
        pending = []
        dequeued = 0
        try:
            with client.client(company) as sdk:
                for entry in entries:
                    if limit and dequeued >= limit:
                        break
                    if entry._consistent() and entry._cron_check_one(sdk, pending):
                        dequeued += 1
        except (voiceml.VoiceMLError, UserError) as exc:
            # unreachable, or the account refuses: the rest waits for a later run
            _logger.info("Queue clean-up of %s stopped: %s", company.name, exc)
        return pending, dequeued

    def _cron_check_one(self, sdk, pending):
        """Ask about this entry; True when its caller was sent to the fallback.

        A connection failure or a timeout is raised: the provider is not
        answering, and asking about the next entry would only wait again.
        """
        entry = self
        expected_state = entry.state
        expected_agent = entry.agent_id
        expected_enqueued = entry.enqueued_at

        def result(action):
            pending.append(
                (entry, expected_state, expected_agent, expected_enqueued, action)
            )

        try:
            remote = sdk.calls.get(entry.call_sid)
        except voiceml.APIConnectionError:
            raise
        except (voiceml.ApiError, UserError) as exc:
            if _error_status(exc) == 404:
                result("abandoned")
            else:
                _logger.info("Queue entry %s status check failed: %s", entry.id, exc)
            return False
        # Compare after the response, without holding a lock across HTTP.
        entry.invalidate_recordset()
        if (
            entry.state != expected_state
            or entry.agent_id != expected_agent
            or entry.enqueued_at != expected_enqueued
        ):
            return False
        if STATUS_RANK.get(remote.status, -1) == 4:
            result("terminal")
            return False
        if not entry._expired():
            if entry._claim_stale():
                result("release")
            return False
        url = entry.company_id._voiceml_signed_url(
            f"/voiceml/webhook/queue/fallback/{entry.id}"
        )
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https."))
        queue_sid = entry.queue_id._ensure_provider(sdk)
        try:
            sdk.queues.dequeue_member(
                queue_sid, entry.call_sid, DequeueRequest(url=url, method="POST")
            )
        except voiceml.APIConnectionError:
            raise
        except (voiceml.ApiError, UserError) as exc:
            if _error_status(exc) == 404:
                # A member 404 is not a call-leg 404. It can be the retry of a
                # dequeue whose response was lost. Never discard a fallback
                # that may already have been sent.
                entry.invalidate_recordset()
                if entry.fallback_document:
                    result("fallback-timeout")
                _logger.info("Queue entry %s dequeue is unconfirmed: %s", entry.id, exc)
            else:
                _logger.info("Queue entry %s dequeue failed: %s", entry.id, exc)
            return True
        result("timeout")
        return True

    def _cron_apply_all(self, pending):
        """Apply the results, each on its own: a webhook that changed or holds an
        entry meanwhile leaves it to the next run instead of undoing the others."""
        for entry, state, agent, enqueued_at, action in pending:
            try:
                with self.env.cr.savepoint():
                    self._cron_apply(entry, state, agent, enqueued_at, action)
            except (voiceml.ApiError, UserError, LockError) as exc:
                _logger.info("Queue entry %s cleanup failed: %s", entry.id, exc)
            except (SerializationFailure, DeadlockDetected, LockNotAvailable):
                _logger.info("Queue entry %s changed meanwhile; next run", entry.id)

    def _estimate(self, position, interval):
        if not (interval and position) or self.state != "waiting":
            return None
        # Round up to 15 seconds. Avoid promising an answer past fallback.
        seconds = 15 * ceil(position * interval / 15)
        return seconds if seconds < self._remaining() else None

    def _panel_data(self, user, position, interval=None):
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
            "estimated_wait": self._estimate(position, interval),
            "position": position,
            "agent_id": self.agent_id.id or False,
            "agent_name": self.agent_id.name or "",
            # a claim another agent may take over
            "claim_stale": self.state == "ringing" and self._claim_stale(),
        }
