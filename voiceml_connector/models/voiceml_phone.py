"""The browser phone: access tokens, dial tickets and call control.

The browser runs the provider's own RTC SDK (the VoiceML RTC SDK, or Twilio's
Voice JavaScript SDK with the optional add-on). Odoo only signs a short-lived
access token, authorizes each call with a single-use ticket, and moves the
other party's leg with the REST API for hold and transfer. No SIP credential
and no call data ever reach the browser.
"""

import logging
import re
import secrets
from datetime import timedelta

import voiceml
from psycopg2.errors import UniqueViolation
from voiceml.models import (
    StartRecordingRequest,
    UpdateCallRequest,
    UpdateRecordingRequest,
)

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import profile
from ..tools.markup import E, response
from .voiceml_call import CALL_SID

_logger = logging.getLogger(__name__)

TICKET_TTL = timedelta(minutes=2)
KEEP = timedelta(days=1)
# how long a held party waits before it is let go
MAX_HOLD = timedelta(minutes=15)
TICKET = re.compile(r"^[A-Za-z0-9_-]{32}$")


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
    state = fields.Selection(
        [
            ("ticket", "Ticket Issued"),
            ("active", "Active"),
            ("held", "On Hold"),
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

    _ticket_uniq = models.Constraint("UNIQUE (ticket)", "A ticket is issued once.")
    _parent_uniq = models.Constraint(
        "UNIQUE (parent_sid)", "A browser leg dials one destination."
    )
    _browser_uniq = models.Constraint(
        "UNIQUE (browser_sid)", "A browser leg belongs to one call."
    )

    # tickets

    @api.model
    def _issue(self, company, user, destination, caller_id, record, colleague=None):
        # tickets that were never used, and rows of finished calls, go first
        self.search([("create_date", "<", fields.Datetime.now() - KEEP)]).unlink()
        ticket = secrets.token_urlsafe(24)
        self.create(
            {
                "company_id": company.id,
                "user_id": user.id,
                "direction": "internal" if colleague else "outbound",
                "colleague_id": colleague.id if colleague else False,
                "ticket": ticket,
                "ticket_date": fields.Datetime.now(),
                "destination": destination,
                "remote": colleague.name if colleague else destination,
                "caller_id": caller_id.phone,
                "record_model_id": self.env["ir.model"]._get_id(record._name)
                if record
                else False,
                "record_res_id": record.id if record else 0,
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
        self.ensure_one()
        identity = self.user_id._voiceml_phone_identity(self.company_id)
        allowed = bool(
            CALL_SID.fullmatch(sid)
            and self._fresh()
            and self.state in ("ticket", "held")
            and caller == f"client:{identity}"
        )
        if not allowed:
            return None
        resume = self.state == "held"
        values = {"ticket": False, "browser_sid": sid, "state": "active"}
        if resume:
            values["held_since"] = False
        else:
            values["parent_sid"] = sid
        try:
            with env.cr.savepoint():
                self.write(values)
        except UniqueViolation:  # the same leg reached Odoo twice
            return None
        signed = self.company_id._voiceml_signed_url
        dial = signed("/voiceml/webhook/phone/dial")
        if resume:
            self._notify()
            return response(
                E(
                    "Dial",
                    E("Queue", self.user_id._voiceml_phone_identity(self.company_id)),
                    action=dial,
                    # the call goes on as it was: recorded under Always
                    **self._always_recorded(),
                )
            )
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
        # colleague's leg needs no recording of its own
        at_the_dial = self.direction != "inbound" or (
            self._call_log().direction == "internal"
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
            "can_record": policy == "choice" and not automatic,
        }

    def _start_recording(self, sdk, leg, automatic=False):
        """Ask the provider to record the browser leg ``leg``."""
        self.ensure_one()
        policy = self._recording_policy()
        if policy == "off":
            raise UserError(self.env._("This company does not record browser calls."))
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

    @api.model
    def _for_control(self, company, user, call_sid, sdk):
        """The live call of ``user`` whose browser leg is ``call_sid``.

        An outbound call is known from its ticket. An inbound call is checked
        with the provider the first time: the leg must ring this user's
        identity, be live, and be the child of the caller's leg.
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
            if item.state != "active":
                raise UserError(self.env._("This call has ended."))
            if not item.other_sid:
                item._find_other(sdk)
            return item
        remote = sdk.calls.get(call_sid)
        identity = user._voiceml_phone_identity(company)
        parent = remote.parent_call_sid or ""
        if (
            remote.account_sid != company.sudo().voiceml_account_sid
            or remote.to != f"client:{identity}"
            or remote.status != "in-progress"
            or not CALL_SID.fullmatch(parent)
        ):
            _logger.warning("Browser leg %s refused for call control", call_sid)
            raise UserError(self.env._("This call cannot be controlled from here."))
        log = self.env["voiceml.call"].search(
            [("sid", "=", parent), ("company_id", "=", company.id)], limit=1
        )
        try:
            with self.env.cr.savepoint():
                return self.create(
                    {
                        "company_id": company.id,
                        "user_id": user.id,
                        "direction": "inbound",
                        "state": "active",
                        "browser_sid": call_sid,
                        "other_sid": parent,
                        "remote": log.from_number or "",
                    }
                )
        except UniqueViolation as exc:
            raise UserError(
                self.env._("This call cannot be controlled from here.")
            ) from exc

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

    # call control

    def _redirect(self, sdk, body):
        """Give the other party's leg new instructions."""
        self.ensure_one()
        sdk.calls.update(self.other_sid, body)

    def _hold(self, sdk):
        self.ensure_one()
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
        url = self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/transfer/{self.id}"
        )
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https."))
        self.write(
            {
                "transfer_user_id": colleague.id if colleague else False,
                "transfer_number": False if colleague else destination,
            }
        )
        self._end()
        self._log_transfer()
        self._redirect(sdk, UpdateCallRequest(Url=url, Method="POST"))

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
        recorded = self._recorded()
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
        # written first, as for a transfer: the dials that end wait for it
        with self.env.cr.savepoint():
            consult._end()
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
                self._end()
                self._log_transfer()
                self._redirect(sdk, UpdateCallRequest(Twiml=room))
        except voiceml.VoiceMLError:
            _logger.warning(
                "The caller of browser call %s was not transferred", self.id
            )
            sorry = _twiml(
                E("Say", self.env._("The transfer could not be completed.")),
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
        self._end()
        self._redirect(sdk, UpdateCallRequest(Status="completed"))

    def _end(self):
        """The call is over for the browser phone.

        Written before the provider is asked to move the other party, so the
        row stays locked until then: its webhooks wait, then see the result.
        """
        held = self.filtered(lambda item: item.state == "held")
        self.write({"state": "done", "ticket": False})
        held._notify()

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
        if CALL_SID.fullmatch(sid or ""):
            self.search(
                [
                    ("other_sid", "=", sid),
                    ("company_id", "=", company.id),
                    ("state", "!=", "done"),
                ]
            )._end()
