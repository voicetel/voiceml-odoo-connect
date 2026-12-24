"""The browser phone: access tokens, dial tickets and call control.

The browser runs the provider's own RTC SDK (the VoiceML RTC SDK, or Twilio's
Voice JavaScript SDK with the optional add-on). Odoo only signs a short-lived
access token, authorizes each call with a single-use ticket, and moves the
other party's leg with the REST API for hold and transfer. No SIP credential
and no call data ever reach the browser.
"""

import hmac
import json
import logging
import re
import secrets
from datetime import timedelta

import voiceml
from psycopg2.errors import LockNotAvailable, UniqueViolation
from voiceml.models import (
    StartRecordingRequest,
    UpdateCallRequest,
    UpdateRecordingRequest,
)

from odoo import api, fields, models
from odoo.exceptions import LockError, UserError
from odoo.tools import SQL

from ..tools import client, profile
from ..tools.markup import E, response
from ..tools.spoken import say
from .voiceml_call import CALL_SID
from .voiceml_queue_call import LOCK_WAIT, TERMINAL_QUEUE_STATES

_logger = logging.getLogger(__name__)

TICKET_TTL = timedelta(minutes=2)
KEEP = timedelta(days=1)
# longer than any call can last: a row whose final event never came goes then
KEEP_LIVE = timedelta(days=2)
# how long a held party waits before it is let go
MAX_HOLD = timedelta(minutes=15)
# how long a parked party waits before it rings the user who parked it
MAX_PARK = timedelta(minutes=3)
TICKET = re.compile(r"^[A-Za-z0-9_-]{32}$")
# what the call check's identity adds to the user's: nothing ever rings it
CHECK = "_check"
# the longest message two colleagues send each other during a call
MAX_CALL_MESSAGE = 1000
CALL_MESSAGE_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _twiml(*verbs):
    return response(*verbs).decode()


class VoiceMLPhoneCall(models.Model):
    """One browser call: its ticket, its two legs, and whether it is held."""

    _name = "voiceml.phone.call"
    _description = "Browser Phone Call"
    _order = "id desc"

    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    direction = fields.Selection(
        [("outbound", "Outbound"), ("inbound", "Inbound"), ("internal", "Internal")],
        required=True,
    )
    # an internal call: the colleague it rings
    colleague_id = fields.Many2one("res.users", readonly=True)
    # a direct extension call: the credential, never its SIP address in the browser
    extension_id = fields.Many2one(
        "voiceml.sip.credential", readonly=True, ondelete="cascade"
    )
    state = fields.Selection(
        [
            ("ticket", "Ticket Issued"),
            ("active", "Active"),
            ("held", "On Hold"),
            ("parked", "Parked"),
            ("conference", "In Conference"),
            ("done", "Finished"),
        ],
        required=True,
        default="ticket",
    )
    # single use: cleared when the provider brings it back
    ticket = fields.Char(copy=False)
    ticket_date = fields.Datetime()
    destination = fields.Char()
    caller_id = fields.Char("Caller ID")
    remote = fields.Char("Other Party")
    record_model_id = fields.Many2one("ir.model", "Record Type", ondelete="cascade")
    record_res_id = fields.Integer("Record ID")
    # the first browser leg of an outbound call: the dialed leg reports with it
    parent_sid = fields.Char("First Browser Leg", readonly=True)
    browser_sid = fields.Char("Browser Leg", readonly=True)
    other_sid = fields.Char("Other Party's Leg", readonly=True, index=True)
    held_since = fields.Datetime(readonly=True)
    # the call log entry of the dialed leg has its final status
    logged = fields.Boolean(readonly=True)
    # where the user sent the other party: a colleague or a number
    transfer_user_id = fields.Many2one("res.users", "Transferred To", readonly=True)
    transfer_number = fields.Char("Transferred To Number", readonly=True)
    # a parked call: its slot, and who parked it; picked up, it is the taker's
    park_slot = fields.Integer(readonly=True)
    parked_by_id = fields.Many2one("res.users", readonly=True)
    # A host rejoining a room, or a colleague accepting a browser invitation.
    conference_id = fields.Many2one(
        "voiceml.phone.conference", readonly=True, ondelete="set null"
    )
    conference_invite = fields.Boolean(readonly=True)
    # An agent's pickup of an inbound queue entry.
    queue_entry_id = fields.Many2one(
        "voiceml.queue.call", readonly=True, ondelete="set null"
    )

    # the browser leg whose SDK messages the provider reports to Odoo
    messages_sid = fields.Char(readonly=True)
    # the call check: a test call with Odoo's own message, which rings nobody
    is_check = fields.Boolean("Call Check", readonly=True)

    # placed as a video call: the two browsers exchange the media directly
    video = fields.Boolean("Video Call", readonly=True)

    _ticket_uniq = models.Constraint("UNIQUE (ticket)", "A ticket is issued once.")
    _parent_uniq = models.Constraint(
        "UNIQUE (parent_sid)", "A browser leg dials one destination."
    )
    _browser_uniq = models.Constraint(
        "UNIQUE (browser_sid)", "A browser leg belongs to one call."
    )
    _park_slot_uniq = models.UniqueIndex(
        "(company_id, park_slot) WHERE state = 'parked'",
        "A parking slot holds one call.",
    )

    # tickets

    @api.model
    def _drop_stale(self):
        """Drop the tickets that were never used and the rows of finished calls.

        A call that is still going on keeps its row beyond ``KEEP``: hold,
        transfer, parking and the conference all look it up. Past ``KEEP_LIVE``
        no call is still going on, and its row was left behind by a final
        event that never came.
        """
        now = fields.Datetime.now()
        self.search(
            [
                "|",
                ("create_date", "<", now - KEEP_LIVE),
                "&",
                ("create_date", "<", now - KEEP),
                ("state", "in", ("ticket", "done")),
            ]
        ).unlink()

    @api.model
    def _issue(
        self,
        company,
        user,
        destination,
        caller_id,
        record,
        colleague=None,
        video=False,
        extension=None,
    ):
        self._drop_stale()
        ticket = secrets.token_urlsafe(24)
        if extension:
            remote = extension.username
        elif colleague:
            remote = colleague.name
        else:
            remote = destination
        self.create(
            {
                "company_id": company.id,
                "user_id": user.id,
                "direction": "internal" if colleague or extension else "outbound",
                "colleague_id": colleague.id if colleague else False,
                "extension_id": extension.id if extension else False,
                "ticket": ticket,
                "ticket_date": fields.Datetime.now(),
                "destination": destination,
                "remote": remote,
                "video": video,
                "caller_id": caller_id.phone,
                "record_model_id": self.env["ir.model"]._get_id(record._name)
                if record
                else False,
                "record_res_id": record.id if record else 0,
            }
        )
        return ticket

    @api.model
    def _issue_check(self, company, user):
        """A ticket for the call check. It names no number and nobody to ring."""
        self._drop_stale()
        ticket = secrets.token_urlsafe(24)
        self.create(
            {
                "company_id": company.id,
                "user_id": user.id,
                "direction": "outbound",
                "ticket": ticket,
                "ticket_date": fields.Datetime.now(),
                "is_check": True,
            }
        )
        return ticket

    def _reissue(self):
        self.ensure_one()
        ticket = secrets.token_urlsafe(24)
        self.write({"ticket": ticket, "ticket_date": fields.Datetime.now()})
        return ticket

    def _fresh(self):
        """A ticket lives just long enough for the browser to dial."""
        self.ensure_one()
        return bool(
            self.ticket_date and self.ticket_date >= fields.Datetime.now() - TICKET_TTL
        )

    @api.model
    def _for_ticket(self, company, ticket):
        if not TICKET.fullmatch(ticket or ""):
            return self.browse()
        return self.search(
            [("ticket", "=", ticket), ("company_id", "=", company.id)], limit=1
        )

    def _use(self, env, sid, caller):
        """The TwiML for the browser leg ``sid`` that brought this ticket back."""
        # Redeem the ticket while holding its row lock. A concurrent request
        # with another Call SID skips the locked row instead of redeeming it too.
        self = self.try_lock_for_update()
        if not self:
            raise LockError("The browser call ticket is being redeemed; retry.")
        # Re-read after the lock, not from a cache filled before it.
        self.invalidate_recordset()
        self.ensure_one()
        identity = self.user_id._voiceml_phone_identity(self.company_id)
        if self.is_check:
            identity += CHECK
        allowed = bool(
            CALL_SID.fullmatch(sid)
            and self._fresh()
            and self.state in ("ticket", "held", "parked", "conference")
            and caller == f"client:{identity}"
        )
        if not allowed:
            return None
        conference = self.conference_id
        parked = self.state == "parked"
        resume = self.state in ("held", "parked")
        values = {"ticket": False, "browser_sid": sid, "state": "active"}
        if resume:
            values["held_since"] = False
            # brought back from a queue, it is an ordinary call
            values["video"] = False
        elif not conference or self.state == "ticket":
            # A host keeps the first leg as parent; an invite is a new call.
            values["parent_sid"] = sid
        if conference:
            # a room is audio only
            values["video"] = False
        if self.is_check:
            # over as soon as it is answered: there is nothing to control or log
            values["state"] = "done"
        try:
            with env.cr.savepoint():
                self.write(values)
        except UniqueViolation:  # the same leg reached Odoo twice
            return None
        if self.is_check:
            return self._check_document()
        if conference:
            conference._browser_joined(self, sid)
            return conference._browser_document(self).encode()
        signed = self.company_id._voiceml_signed_url
        dial = signed("/voiceml/webhook/phone/dial")
        if resume:
            if parked:
                self._log_pickup()
                self._notify_parked()
            else:
                self._notify()
            queue = (
                self._park_queue(self.park_slot)
                if parked
                else self.user_id._voiceml_phone_identity(self.company_id)
            )
            return response(
                E(
                    "Dial",
                    E("Queue", queue),
                    action=dial,
                    # the call goes on as it was: recorded under Always
                    **self._always_recorded(),
                )
            )
        if self.extension_id:
            return self._dial_extension(env, sid)
        if self.colleague_id:
            return self._dial_colleague(env, sid)
        events = signed("/voiceml/webhook/phone/status")
        # Odoo logs the leg to the destination; its events and the action name it
        return response(
            E(
                "Dial",
                E(
                    "Number",
                    self.destination,
                    statusCallback=events,
                    statusCallbackEvent="initiated completed",
                ),
                callerId=self.caller_id,
                action=dial,
                answerOnBridge=True,
                **self._always_recorded(),
            )
        )

    def _check_document(self):
        """What the call check hears. The SDK measures the call meanwhile."""
        env = self.company_id._voiceml_spoken()
        return response(
            E("Pause", length=1),
            say(
                env,
                env._(
                    "This is a test call from Odoo. If you can hear this message, "
                    "the sound of your phone reaches you."
                ),
            ),
            E("Pause", length=6),
            E("Hangup"),
        )

    def _dial_colleague(self, env, sid):
        """Ring the colleague like any call to them, and log the internal call.

        The colleague's phone is shown the caller's caller ID; their browser
        phone, the caller's identity.
        """
        from ..controllers.main import VoiceMLWebhooks  # the routing lives there

        env["voiceml.call"]._voiceml_log(
            self.company_id,
            sid,
            "internal",
            False,
            False,
            user_id=self.user_id.id,
            peer_user_id=self.colleague_id.id,
        )
        return VoiceMLWebhooks()._dial_user(
            env,
            self.company_id,
            self.colleague_id,
            caller_id=self.caller_id,
            events=self.company_id._voiceml_signed_url("/voiceml/webhook/phone/status"),
            record=self._recording_policy() == "always",
            recording_url=self._recording_url(),
            video=self.video and self.company_id._voiceml_phone_video(),
        )

    def _dial_extension(self, env, sid):
        """Ring only the extension named by this ticket, without exposing its URI."""
        extension = self.extension_id
        uri = extension._voiceml_sip_uri(self.company_id)
        if not uri:
            return response(E("Hangup"))
        user = extension.user_id
        env["voiceml.call"]._voiceml_log(
            self.company_id,
            sid,
            "internal",
            False,
            False,
            user_id=self.user_id.id,
            peer_user_id=user.id if user else False,
        )
        events = self.company_id._voiceml_signed_url("/voiceml/webhook/phone/status")
        return response(
            E(
                "Dial",
                E(
                    "Sip",
                    uri,
                    statusCallback=events,
                    statusCallbackEvent="initiated completed",
                ),
                timeout=user.voiceml_ring_timeout if user else 20,
                action=self.company_id._voiceml_signed_url(
                    "/voiceml/webhook/phone/dial"
                ),
                callerId=self.caller_id,
                **self._always_recorded(),
            )
        )

    def _is_video(self):
        """Whether this is either side of a call placed as a video call."""
        self.ensure_one()
        if self.direction == "internal":
            return self.video
        call = self._call_log() if self.direction == "inbound" else None
        return bool(
            call
            and call.direction == "internal"
            and self.search_count(
                [
                    ("company_id", "=", self.company_id.id),
                    ("parent_sid", "=", call.sid),
                    ("video", "=", True),
                ],
                limit=1,
            )
        )

    # recording

    def _recording_policy(self):
        self.ensure_one()
        return self.company_id.sudo().voiceml_browser_recording or "off"

    def _recording_url(self):
        self.ensure_one()
        return self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/recording/{self.id}"
        )

    def _always_recorded(self):
        """The <Dial> attributes of a company that records every browser call."""
        if self._recording_policy() != "always":
            return {}
        return {
            "record": "record-from-answer",
            "recordingStatusCallback": self._recording_url(),
        }

    def _recordings(self, leg):
        """The browser recordings of this call's leg ``leg`` in progress."""
        return self.env["voiceml.call.recording"].search(
            [("leg_sid", "=", leg), ("status", "=", "in-progress")]
        )

    def _recording_state(self):
        """What the panel shows: whether the call is recorded, and by whom."""
        self.ensure_one()
        policy = self._recording_policy()
        legs = [leg for leg in (self.browser_sid, self.parent_sid) if leg]
        running = self.env["voiceml.call.recording"].search(
            [("leg_sid", "in", legs), ("status", "=", "in-progress")]
        )
        # the number's own recording, or every browser call recorded at the dial
        # an internal call is recorded once, at the caller's <Dial>: the
        # colleague's leg needs no recording of its own; nor does a transferred
        # call's, recorded at the transfer's <Dial> under Always
        call = self._call_log()
        at_the_dial = (
            self.direction != "inbound"
            or call.direction == "internal"
            or bool(call.transferred_by_id)
        )
        automatic = (
            self._recorded()
            or (policy == "always" and at_the_dial)
            or any(running.mapped("automatic"))
        )
        return {
            "policy": policy,
            "recording": bool(automatic or running),
            "automatic": bool(automatic),
            "can_record": policy == "choice" and not automatic and not self._is_video(),
        }

    def _start_recording(self, sdk, leg, automatic=False):
        """Ask the provider to record the browser leg ``leg``."""
        self.ensure_one()
        policy = self._recording_policy()
        if policy == "off":
            raise UserError(self.env._("This company does not record browser calls."))
        if self._is_video():
            # the sound does not pass the provider's recorder
            raise UserError(self.env._("A video call cannot be recorded."))
        if self._recording_state()["recording"]:
            return
        call = self._call_log()
        url = self._recording_url()
        if not (call and url):
            raise UserError(self.env._("The call is not connected yet."))
        company = self.company_id.sudo()
        beep = (
            profile.get(self.env, company.voiceml_provider)["recording_beep"]
            and company.voiceml_recording_beep
        )
        recording = sdk.calls.start_recording(
            leg,
            StartRecordingRequest(
                RecordingStatusCallback=url,
                RecordingStatusCallbackMethod="POST",
                RecordingChannels="dual",
                PlayBeep=True if beep else None,
            ),
        )
        self.env["voiceml.call.recording"]._voiceml_note(
            call, recording.sid, leg, user=self.user_id, automatic=automatic
        )

    def _stop_recording(self, sdk, leg):
        """Stop the user's recording of ``leg``; the company's is not theirs to stop."""
        self.ensure_one()
        state = self._recording_state()
        if state["automatic"]:
            raise UserError(
                self.env._(
                    "This call is recorded by the company: it cannot be stopped."
                )
            )
        for item in self._recordings(leg).filtered(lambda item: not item.automatic):
            sdk.calls.update_recording(
                leg, item.sid, UpdateRecordingRequest(Status="stopped")
            )
            item.status = "stopped"

    # lookups

    @api.model
    def _for_parent(self, company, parent):
        """The outbound call whose first browser leg is ``parent``."""
        if not CALL_SID.fullmatch(parent or ""):
            return self.browse()
        return self.search(
            [("parent_sid", "=", parent), ("company_id", "=", company.id)], limit=1
        )

    @api.model
    def _for_browser(self, company, sid):
        if not CALL_SID.fullmatch(sid or ""):
            return self.browse()
        return self.search(
            [("browser_sid", "=", sid), ("company_id", "=", company.id)], limit=1
        )

    @api.model
    def _for_session(self, company, session_id):
        return self.search(
            [("id", "=", session_id), ("company_id", "=", company.id)], limit=1
        )

    def _control_parent(self, company, user, call_sid, sdk):
        """Validate a new inbound browser leg and return its parent SID."""
        remote = sdk.calls.get(call_sid)
        parent = remote.parent_call_sid or ""
        identity = user._voiceml_phone_identity(company)
        extension = user._voiceml_extension(company)
        uri = extension._voiceml_sip_uri(company) if extension else False
        destinations = {f"client:{identity}"}
        if uri:
            destinations.add(uri)
        if (
            remote.account_sid != company.sudo().voiceml_account_sid
            or remote.to not in destinations
            or remote.status != "in-progress"
            or not CALL_SID.fullmatch(parent)
        ):
            _logger.warning("Browser leg %s refused for call control", call_sid)
            raise UserError(self.env._("This call cannot be controlled from here."))
        return parent

    def _lock_queue_control(self, entry, user, parent, item=None):
        """Lock and revalidate a queue row after all provider HTTP is done."""
        # wait a little for a webhook or a control that holds it, as queue
        # webhooks do: an error answer to the provider would drop the caller
        entry._wait_for_lock()
        entry.invalidate_recordset()
        if (
            entry.call_sid != parent
            or entry.agent_id != user
            or entry.state not in ("ringing", "active")
            or (item is not None and item.queue_entry_id != entry)
        ):
            raise UserError(self.env._("This call is no longer waiting."))
        return entry

    def _queue_control_entry(self, company, user, parent, expected):
        """Find the queue row for a leg, preserving fallback-user controls."""
        if expected is not None:
            return expected
        entry = (
            self.env["voiceml.queue.call"]
            .sudo()
            .search(
                [("call_sid", "=", parent), ("company_id", "=", company.id)],
                limit=1,
            )
        )
        # A fallback document intentionally rings its user on the original
        # leg after the queue entry is terminal. That user gets a normal,
        # unlinked control row; a late queue-agent callback does not.
        if (
            entry
            and entry.state in TERMINAL_QUEUE_STATES
            and entry.queue_id.fallback_user_id == user
        ):
            return None
        return entry

    def _existing_control(self, item, company, user, sdk, queue_entry):
        """Return an existing row; only an answered callback links it here."""
        if item.state == "done" or (queue_entry is None and item.state != "active"):
            raise UserError(self.env._("This call has ended."))
        if queue_entry is None and item.conference_id:
            raise UserError(
                self.env._("This call is in a conference; use its conference controls.")
            )
        if not item.other_sid:
            item._find_other(sdk)
        if queue_entry is not None:
            entry = self._lock_queue_control(queue_entry, user, item.other_sid)
            if item.queue_entry_id and item.queue_entry_id != entry:
                raise UserError(self.env._("This call is no longer waiting."))
            if not item.queue_entry_id:
                item.queue_entry_id = entry.id
            entry._agent_joined(item, item.browser_sid)
        return item

    @api.model
    def _for_control(self, company, user, call_sid, sdk, queue_entry=None):
        """The live call of ``user`` whose browser leg is ``call_sid``.

        An outbound call is known from its ticket. An inbound call is checked
        with the provider the first time: the leg must ring this user's
        identity, be live, and be the child of the caller's leg. Queue rows are
        locked only after that provider read, never while it is in flight.
        """
        if not isinstance(call_sid, str) or not CALL_SID.fullmatch(call_sid):
            raise UserError(self.env._("The call is not connected yet."))
        item = self.search(
            [
                ("browser_sid", "=", call_sid),
                ("company_id", "=", company.id),
                ("user_id", "=", user.id),
            ],
            limit=1,
        )
        if item:
            return self._existing_control(item, company, user, sdk, queue_entry)
        parent = self._control_parent(company, user, call_sid, sdk)
        log = self.env["voiceml.call"].search(
            [("sid", "=", parent), ("company_id", "=", company.id)], limit=1
        )
        entry = self._queue_control_entry(company, user, parent, queue_entry)
        if queue_entry is not None:
            if entry:
                entry = self._lock_queue_control(entry, user, parent)
        elif entry and (
            entry.state not in ("ringing", "active") or entry.agent_id != user
        ):
            # Ordinary control may use a live agent leg, but never a terminal
            # queue-agent leg. The fallback-user exception returned no entry.
            raise UserError(self.env._("This call is no longer waiting."))
        values = {
            "company_id": company.id,
            "user_id": user.id,
            "direction": "inbound",
            "state": "active",
            "browser_sid": call_sid,
            "other_sid": parent,
            "remote": log.from_number or "",
        }
        if queue_entry is not None and entry:
            values["queue_entry_id"] = entry.id
        try:
            with self.env.cr.savepoint():
                item = self.create(values)
                if queue_entry is not None and entry:
                    entry = self._lock_queue_control(entry, user, parent, item)
                    entry._agent_joined(item, call_sid)
                return item
        except UniqueViolation as exc:
            raise UserError(
                self.env._("This call cannot be controlled from here.")
            ) from exc

    def _link_queue_after_control(self, item):
        """Link an ordinary control row after its last provider request."""
        item.ensure_one()
        if not item.other_sid:
            return
        entry = (
            self.env["voiceml.queue.call"]
            .sudo()
            .search(
                [
                    ("call_sid", "=", item.other_sid),
                    ("company_id", "=", item.company_id.id),
                    ("agent_id", "=", item.user_id.id),
                    ("state", "in", ("ringing", "active")),
                ],
                limit=1,
            )
        )
        if not entry:
            return
        entry.lock_for_update()
        entry.invalidate_recordset()
        if (
            entry.call_sid != item.other_sid
            or entry.agent_id != item.user_id
            or entry.state not in ("ringing", "active")
        ):
            return
        if item.queue_entry_id and item.queue_entry_id != entry:
            raise UserError(self.env._("This call is no longer waiting."))
        item.queue_entry_id = entry.id
        if item.state == "done":
            # Transfer and hangup end the row before their provider redirect.
            # Finish the queue only now, after that redirect has returned.
            entry.write({"agent_id": item.user_id.id, "agent_call_id": item.id})
            entry.call_id.user_id = item.user_id.id
            entry._finish("done", "completed")
        else:
            entry._agent_joined(item, item.browser_sid)

    def _find_other(self, sdk):
        """The dialed leg, should its first event not have arrived yet."""
        legs = [
            leg
            for leg in sdk.calls.list(
                parent_call_sid=self.parent_sid, status="in-progress"
            ).calls
            if CALL_SID.fullmatch(leg.sid or "")
        ]
        if len(legs) != 1:
            raise UserError(self.env._("The call is not connected yet."))
        self.other_sid = legs[0].sid

    @api.model
    def _held(self, user, session_id):
        item = self.search(
            [
                ("id", "=", session_id if isinstance(session_id, int) else 0),
                ("user_id", "=", user.id),
                ("company_id", "=", self.env.company.id),
                ("state", "=", "held"),
            ],
            limit=1,
        )
        if not item or not item._holding():
            raise UserError(self.env._("This call is no longer on hold."))
        return item

    def _holding(self):
        self.ensure_one()
        return bool(
            self.state == "held"
            and self.held_since
            and self.held_since >= fields.Datetime.now() - MAX_HOLD
        )

    @api.model
    def _held_for(self, user, company):
        item = self.search(
            [
                ("user_id", "=", user.id),
                ("company_id", "=", company.id),
                ("state", "=", "held"),
            ],
            limit=1,
        )
        if not item or not item._holding():
            return False
        return {"id": item.id, "remote": item.remote or ""}

    @api.model
    def _conference_invite_for(self, user, company):
        """A pending browser invitation for this user, if it is still fresh."""
        call = self.search(
            [
                ("company_id", "=", company.id),
                ("user_id", "=", user.id),
                ("conference_invite", "=", True),
                ("state", "=", "ticket"),
            ],
            limit=1,
        )
        if call and call._fresh() and call.conference_id.state == "active":
            return {
                "id": call.conference_id.id,
                "host": call.conference_id.user_id.name,
            }
        if call:
            conference = call.conference_id
            call._end()
            conference.participant_ids.filtered(
                lambda participant: participant.phone_call_id == call
            ).write({"status": "completed"})
            conference._notify()
        return False

    # call control

    def _wait_for_lock(self):
        """Lock this row, waiting up to LOCK_WAIT for whoever holds it.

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
            raise LockError("The browser call is busy; retry the request.") from exc
        return self

    def _redirect(self, sdk, body):
        """Give the other party's leg new instructions."""
        self.ensure_one()
        sdk.calls.update(self.other_sid, body)

    def _transfer_token(self, target):
        """Odoo's own mark on a transfer target of this row (``user=…``/``number=…``).

        The provider signs whatever URL it fetches; this binds the target to
        the transfer Odoo made, whatever other documents the call runs.
        """
        self.ensure_one()
        key = self.company_id.sudo().voiceml_api_key
        if not key:
            return ""
        payload = f"transfer:{self.company_id.id}:{self.id}:{target}"
        return hmac.new(key.encode(), payload.encode(), "sha256").hexdigest()

    def _lock_for_control(self):
        """Hold these rows until the control commits.

        The provider acts on a redirect before the control commits (VoiceTel
        even fetches the new document inside the request). A dial action it
        sets off then finds the row busy and is asked to retry, rather than
        ending the call under the control.

        A queue call's entry is locked first, as the queue's webhooks lock it
        before the row: the other order deadlocks with ``_agent_left``.
        """
        for entry in self.queue_entry_id:
            entry._wait_for_lock()
        if self.try_lock_for_update() != self:
            # the user's own action, not a webhook the provider sends again
            raise UserError(self.env._("Your calls are busy. Try again in a moment."))

    def _hold(self, sdk):
        self.ensure_one()
        # One call on hold per user. Two of their live calls put on hold at
        # once, from two tabs, would each find none: every live call of the
        # user is locked first. The second request then fails here, or meets
        # the first one's change and starts again, and finds the call on hold.
        live = self | self.search(
            [
                ("user_id", "=", self.user_id.id),
                ("company_id", "=", self.company_id.id),
                ("state", "=", "active"),
            ]
        )
        if live.try_lock_for_update() != live:
            # the user's own action, not a webhook the provider sends again:
            # an error the panel shows as it is
            raise UserError(self.env._("Your calls are busy. Try again in a moment."))
        if self._held_for(self.user_id, self.company_id):
            raise UserError(self.env._("You already have a call on hold."))
        signed = self.company_id._voiceml_signed_url
        wait = signed(f"/voiceml/webhook/phone/hold/{self.id}")
        left = signed(f"/voiceml/webhook/phone/held/{self.id}")
        if not (wait and left):
            raise UserError(self.env._("Odoo's base URL must use https."))
        # the state first: the provider may ask about the hold before this commits
        self.write({"state": "held", "held_since": fields.Datetime.now()})
        self._redirect(
            sdk,
            UpdateCallRequest(
                Twiml=_twiml(
                    E(
                        "Enqueue",
                        self.user_id._voiceml_phone_identity(self.company_id),
                        waitUrl=wait,
                        action=left,
                    )
                )
            ),
        )
        return {"id": self.id, "remote": self.remote or ""}

    def _transfer(self, sdk, destination=False, colleague=None):
        """Send the other party to a colleague or to ``destination``.

        The provider fetches the instructions from Odoo, which rings the
        colleague like any call to them, or dials the number with a message
        when nobody answers, and keeps recording a call that was recorded.
        """
        self.ensure_one()
        # The target travels in the URL: the provider fetches it before this
        # transaction commits, when the row still names no target. Digits only,
        # so no provider has to agree with Odoo on how to encode a "+".
        target = (
            f"user={colleague.id}"
            if colleague
            else f"number={(destination or '').removeprefix('+')}"
        )
        token = self._transfer_token(target)
        url = token and self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/transfer/{self.id}", f"{target}&t={token}"
        )
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https."))
        self._lock_for_control()
        self.write(
            {
                "transfer_user_id": colleague.id if colleague else False,
                "transfer_number": False if colleague else destination,
            }
        )
        self._end(defer_queue=True)
        self._log_transfer()
        # everything, the call log too: a conflict must fail before the provider
        # moves the party, or the request would run again and move it twice
        self.env.flush_all()
        self._redirect(sdk, UpdateCallRequest(Url=url, Method="POST"))

    # parking

    def _park_queue(self, slot):
        """The company's queue for parking slot ``slot``."""
        namespace = self.env["res.users"]._voiceml_phone_namespace(self.company_id)
        return f"{namespace}_park_{slot}"

    def _parking(self):
        """Whether the party is still parked: nobody has let it go yet."""
        self.ensure_one()
        return bool(
            self.state == "parked"
            and self.held_since
            and self.held_since >= fields.Datetime.now() - MAX_PARK
        )

    @api.model
    def _parked_in(self, company):
        """The parties parked in ``company``, by slot; the stale ones are gone."""
        rows = self.search([("company_id", "=", company.id), ("state", "=", "parked")])
        # a party nobody let go (a request that never came): its slot is free
        stale = rows.filtered(
            lambda row: not row.held_since
            or row.held_since < fields.Datetime.now() - MAX_PARK - TICKET_TTL
        )
        stale.write({"state": "done", "ticket": False})
        return {row.park_slot: row for row in rows - stale}

    @api.model
    def _slots(self, company, user):
        """What the panel shows of each slot: free, or the party parked there."""
        parked = self._parked_in(company)
        slots = []
        for slot in range(1, company.sudo().voiceml_park_slots + 1):
            row = parked.get(slot)
            if not row:
                slots.append({"slot": slot, "remote": False})
                continue
            partner = row._call_log().partner_id
            slots.append(
                {
                    "slot": slot,
                    "remote": row.remote or "",
                    # a contact's name for those who may read it
                    "name": partner.display_name
                    if partner and partner.with_user(user).has_access("read")
                    else "",
                    "since": fields.Datetime.to_string(row.held_since),
                    "parked_by": row.parked_by_id.name,
                    "mine": row.parked_by_id == user,
                }
            )
        return slots

    def _park(self, sdk, slot):
        """Put the other party in parking slot ``slot``, for anyone to pick up."""
        self.ensure_one()
        company = self.company_id
        if not (
            isinstance(slot, int)
            and not isinstance(slot, bool)
            and 1 <= slot <= company.sudo().voiceml_park_slots
        ):
            raise UserError(self.env._("There is no such parking slot."))
        signed = company._voiceml_signed_url
        wait = signed(f"/voiceml/webhook/phone/park/{self.id}")
        left = signed(f"/voiceml/webhook/phone/unparked/{self.id}")
        if not (wait and left):
            raise UserError(self.env._("Odoo's base URL must use https."))
        if slot in self._parked_in(company):
            raise UserError(self.env._("Slot %s is taken.", slot))
        try:
            # the state first: the provider may ask about it before this commits
            with self.env.cr.savepoint():
                self.write(
                    {
                        "state": "parked",
                        "park_slot": slot,
                        "parked_by_id": self.user_id.id,
                        "held_since": fields.Datetime.now(),
                    }
                )
                self.flush_recordset()
        except UniqueViolation as exc:  # parked there by someone else just now
            raise UserError(self.env._("Slot %s is taken.", slot)) from exc
        self._redirect(
            sdk,
            UpdateCallRequest(
                Twiml=_twiml(
                    E("Enqueue", self._park_queue(slot), waitUrl=wait, action=left)
                )
            ),
        )
        self._log_park()
        self._notify_parked()
        return {"slot": slot, "remote": self.remote or ""}

    @api.model
    def _pick_up(self, company, user, slot):
        """A ticket that brings the party parked in ``slot`` to ``user``'s browser.

        The first to ask wins: the row is locked, and a ticket another user
        was given, and may still use, keeps the call theirs.
        """
        row = self._parked_in(company).get(slot) if isinstance(slot, int) else None
        if not row or not row._parking():
            raise UserError(self.env._("Nobody is parked in this slot."))
        locked = row.try_lock_for_update()
        if not locked:
            # asked from the panel, not by the provider: a plain refusal, for
            # the web client shows a lock error as a server error
            raise UserError(self.env._("Someone else is picking up this call."))
        if locked.ticket and locked._fresh() and locked.user_id != user:
            raise UserError(self.env._("Someone else is picking up this call."))
        locked.user_id = user
        return {"ticket": locked._reissue(), "remote": locked.remote or ""}

    def _release_pick_up(self, company, user, slot, ticket):
        """Free ``slot`` for colleagues when ``user``'s pickup did not connect.

        Only the user's own ticket, unused: a colleague's, or one the provider
        already redeemed, is left alone.
        """
        row = self._parked_in(company).get(slot) if isinstance(slot, int) else None
        if (
            not row
            or not row._parking()
            or not ticket
            or row.ticket != ticket
            or row.user_id != user
        ):
            return False
        locked = row.try_lock_for_update()
        if locked:
            locked.invalidate_recordset()
        if not locked or locked.ticket != ticket or not locked._parking():
            return False
        locked.write({"ticket": False, "ticket_date": False})
        return True

    def _log_park(self):
        self.ensure_one()
        call = self._call_log()
        if call.partner_id:
            call.partner_id._message_log(
                body=self.env._(
                    "Call parked by %(user)s in slot %(slot)s.",
                    user=self.user_id.name,
                    slot=self.park_slot,
                )
            )

    def _log_pickup(self):
        """Whoever picks up a parked call handles it from now on."""
        self.ensure_one()
        call = self._call_log()
        if not call:
            return
        call.user_id = self.user_id
        if call.partner_id and self.user_id != self.parked_by_id:
            call.partner_id._message_log(
                body=self.env._(
                    "Parked call picked up by %(user)s.", user=self.user_id.name
                )
            )

    def _notify_parked(self):
        """Tell every browser phone of the company that a slot changed."""
        for company in self.company_id:
            users = (
                self.env["res.users"]
                .sudo()
                .search(
                    [
                        ("share", "=", False),
                        ("company_ids", "in", company.id),
                        # an administrator has the group by implication
                        (
                            "all_group_ids",
                            "in",
                            self.env.ref("voiceml_connector.group_voiceml_user").id,
                        ),
                    ]
                )
            )
            for partner in users.partner_id:
                self.env["bus.bus"].sudo()._sendone(partner, "voiceml_phone/parked", {})

    def _join(self, sdk, consult):
        """Transfer this call's other party to ``consult``'s; the browser leaves both.

        The two are moved into a room of their own, which ends when either
        hangs up. The consulted party goes first: should that fail, nothing
        changed. Should the caller then not follow, the consulted party is
        told, and the caller stays on hold with the user. True when the two
        were joined.
        """
        self.ensure_one()
        consult.ensure_one()
        # as a blind transfer's: what the company records goes on in the room
        recorded = self._recorded() or self._recording_policy() == "always"
        callback = self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/joined/{self.id}"
        )
        if not callback:
            raise UserError(self.env._("Odoo's base URL must use https."))
        room = _twiml(
            E(
                "Dial",
                E(
                    "Conference",
                    f"odoo-{secrets.token_hex(16)}",
                    beep=False,
                    # silence, for the moment one waits for the other
                    waitUrl="",
                    startConferenceOnEnter=True,
                    endConferenceOnExit=True,
                    maxParticipants=2,
                    # recorded as the part after a blind transfer is
                    record="record-from-start" if recorded else None,
                    recordingStatusCallback=callback if recorded else None,
                ),
            )
        )
        # a colleague takes the call: the one consulted, or the one who called
        colleague = consult._colleague()
        (self | consult)._lock_for_control()
        # written first, as for a transfer: the dials that end wait for it
        with self.env.cr.savepoint():
            consult._end(defer_queue=True)
            self.env.flush_all()  # as for a transfer: fail before the provider acts
            consult._redirect(sdk, UpdateCallRequest(Twiml=room))
        try:
            with self.env.cr.savepoint():
                self.write(
                    {
                        "transfer_user_id": colleague.id,
                        "transfer_number": False
                        if colleague
                        else consult.destination or consult.remote,
                    }
                )
                self._end(defer_queue=True)
                self._log_transfer()
                self.env.flush_all()
                self._redirect(sdk, UpdateCallRequest(Twiml=room))
        except voiceml.VoiceMLError:
            _logger.warning(
                "The caller of browser call %s was not transferred", self.id
            )
            spoken = self.company_id._voiceml_spoken()
            sorry = _twiml(
                say(spoken, spoken._("The transfer could not be completed.")),
                E("Hangup"),
            )
            try:
                consult._redirect(sdk, UpdateCallRequest(Twiml=sorry))
            except voiceml.VoiceMLError:
                _logger.warning("Browser call %s could not be told", consult.id)
            return False
        if colleague:
            self._hand_over(consult, colleague)
        return True

    def _colleague(self):
        """The colleague at the other end: called, or calling from their browser."""
        self.ensure_one()
        if self.direction == "internal":
            return self.colleague_id
        call = self._call_log() if self.direction == "inbound" else None
        if call and call.direction == "internal":
            return call.user_id
        return self.env["res.users"]

    # messages during a call between two colleagues' browsers

    def _open_messages(self, sdk):
        """Have the provider send Odoo what this browser leg's SDK sends.

        Each browser has its own leg to report. Only another browser can show a
        message: a colleague who answered on their phone cannot.
        """
        self.ensure_one()
        create = getattr(sdk.calls, "create_user_defined_message_subscription", None)
        callback = self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/message/{self.id}"
        )
        if not (create and callback):
            raise UserError(self.env._("Messages during a call are not available."))
        if self.state != "active" or self.conference_id or not self._colleague():
            raise UserError(
                self.env._("Messages during a call are between two colleagues.")
            )
        if self.messages_sid == self.browser_sid:
            return
        other = sdk.calls.get(self.other_sid) if self.other_sid else None
        # a leg from a browser names it as the caller, one to a browser as the called
        ends = (other.from_, other.to) if other else ()
        if not any((end or "").startswith("client:") for end in ends):
            raise UserError(
                self.env._("Your colleague is on their phone: it shows no messages.")
            )
        try:
            create(self.browser_sid, callback=callback, method="POST")
        except voiceml.BadRequestError as exc:
            # one per leg: the panel was reloaded, or asked twice at once
            if "already exist" not in str(exc):
                raise
        self.messages_sid = self.browser_sid

    def _relay_message(self, params):
        """Pass a message of this browser on to the other one, or say it failed.

        Nothing is stored: the messages are the call's, and go with it.
        """
        self.ensure_one()
        try:
            content = json.loads(params.get("Content") or "")
        except ValueError:
            return
        if not isinstance(content, dict):
            return
        text, uid = content.get("text"), content.get("id")
        if not (
            isinstance(text, str)
            and 0 < len(text) <= MAX_CALL_MESSAGE
            and isinstance(uid, str)
            and CALL_MESSAGE_ID.fullmatch(uid)
        ):
            return
        with client.client(self.company_id) as sdk:
            send = sdk.calls.send_user_defined_message
            try:
                send(self.other_sid, content=json.dumps({"id": uid, "text": text}))
            except voiceml.VoiceMLError as exc:
                _logger.info("Call message of %s not passed on: %s", self.id, exc)
                try:
                    send(self.browser_sid, content=json.dumps({"failed": uid}))
                except voiceml.VoiceMLError:
                    _logger.info("Browser leg of %s is gone", self.id)

    def _hand_over(self, consult, colleague):
        """The colleague on the call on screen now has the caller.

        Their hold and transfer move the caller, no longer the user who
        consulted them. A leg to the colleague's own phone is never
        presented by a browser, so its row is never used.
        """
        leg = consult.other_sid
        if not CALL_SID.fullmatch(leg or ""):
            return
        values = {"other_sid": self.other_sid, "remote": self.remote or ""}
        row = self.search(
            [("browser_sid", "=", leg), ("company_id", "=", self.company_id.id)],
            limit=1,
        )
        if row:
            if row.user_id == colleague and row.state == "active":
                row.write(values)
            return
        self.create(
            {
                "company_id": self.company_id.id,
                "user_id": colleague.id,
                "direction": "inbound",
                "state": "active",
                "browser_sid": leg,
                **values,
            }
        )

    def _call_log(self):
        """The call log entry of the other party's leg."""
        self.ensure_one()
        calls = self.env["voiceml.call"]
        if self.direction == "internal":
            # an internal call is logged under the caller's browser leg
            return calls.search(
                [
                    ("sid", "=", self.parent_sid or ""),
                    ("company_id", "=", self.company_id.id),
                ],
                limit=1,
            )
        if not CALL_SID.fullmatch(self.other_sid or ""):
            return calls
        call = calls.search(
            [("sid", "=", self.other_sid), ("company_id", "=", self.company_id.id)],
            limit=1,
        )
        if not call and self.direction == "outbound":
            # its first event has not arrived yet
            call = self._log(
                self.env,
                self.other_sid,
                {"From": self.caller_id, "To": self.destination},
            )
        return call

    def _log_transfer(self):
        """Who transferred the call, and to whom, on the call and the contact."""
        self.ensure_one()
        call = self._call_log()
        if not call:
            return
        call.write(
            {
                # who handled it: a ring group's call becomes theirs, and so
                # does a voicemail left when the transfer is not answered
                "user_id": call.user_id.id or self.user_id.id,
                "transferred_by_id": self.user_id.id,
                "handoff_target_id": self.transfer_user_id.id
                or call.handoff_target_id.id,
                "transfer_number": self.transfer_number,
            }
        )
        if call.partner_id:
            call.partner_id._message_log(
                body=self.env._(
                    "Call transferred by %(user)s to %(target)s.",
                    user=self.user_id.name,
                    target=self.transfer_user_id.name or self.transfer_number,
                )
            )

    def _recorded(self):
        """Whether the call was being recorded: then so is the transferred part.

        Odoo records the calls to a number routed to a user with Record User
        Calls on, and only those.
        """
        self.ensure_one()
        call = self._call_log()
        if self.direction != "inbound" or not call.to_number:
            return False
        return bool(
            self.env["voiceml.number"].search_count(
                [
                    ("phone", "=", call.to_number),
                    ("company_id", "=", self.company_id.id),
                    ("user_id", "!=", False),
                    ("record_calls", "=", True),
                ],
                limit=1,
            )
        )

    def _hangup(self, sdk):
        self.ensure_one()
        self._end(defer_queue=True)
        self._redirect(sdk, UpdateCallRequest(Status="completed"))

    def _end(self, defer_queue=False):
        """The call is over for the browser phone.

        Redirecting control operations defer the queue write until their
        provider request has returned. Webhook-driven endings finalize at once.
        """
        queued = [(item, item.state) for item in self if item.queue_entry_id]
        held = self.filtered(lambda item: item.state == "held")
        parked = self.filtered(lambda item: item.state == "parked")
        self.write({"state": "done", "ticket": False})
        held._notify()
        parked._notify_parked()
        if not defer_queue:
            for item, previous_state in queued:
                item.queue_entry_id._agent_row_ended(item, previous_state)

    def _notify(self):
        """Tell the user's tabs that the call on hold changed."""
        for item in self:
            self.env["bus.bus"].sudo()._sendone(
                item.user_id.partner_id, "voiceml_phone/held", {}
            )

    def _log(self, env, sid, params):
        """The call log entry of the dialed leg ``sid``, made the first time."""
        self.ensure_one()
        calls = env["voiceml.call"]
        call = calls.search([("sid", "=", sid)], limit=1)
        if call:
            return call
        values = {"parent_sid": self.parent_sid, "user_id": self.user_id.id}
        if self.record_model_id:
            values.update(
                record_model_id=self.record_model_id.id,
                record_res_id=self.record_res_id,
            )
        values = calls._voiceml_contact_origin(values)
        try:
            with env.cr.savepoint():
                return calls._voiceml_log(
                    self.company_id,
                    sid,
                    "outbound",
                    params.get("From"),
                    params.get("To"),
                    **values,
                )
        except UniqueViolation:  # two events named the leg at once
            return calls.search([("sid", "=", sid)], limit=1)

    @api.model
    def _other_ended(self, company, sid):
        """The other party hung up: its calls are over, held or not."""
        if not CALL_SID.fullmatch(sid or ""):
            return
        rows = self.search(
            [
                ("other_sid", "=", sid),
                ("company_id", "=", company.id),
                ("state", "!=", "done"),
            ]
        )
        for item in rows:
            if item.conference_id and not item.conference_invite:
                # The host stays in the room when the original party leaves.
                conference = item.conference_id
                conference.participant_ids.filtered(
                    lambda participant: participant.call_sid == sid
                ).write({"status": "completed"})
                conference._notify()
            else:
                item._end()
