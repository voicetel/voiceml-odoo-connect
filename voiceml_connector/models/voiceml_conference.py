"""Controlled conferences for the browser phone.

The provider owns the room and its legs. Odoo keeps the host, the invite
tickets and the labels needed to present and control that room. Every
browser leg still arrives through the single-use ticket checked by
``voiceml.phone.call``.
"""

import logging
import secrets
from datetime import timedelta

import voiceml
from voiceml.models import CreateParticipantRequest, UpdateCallRequest

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..tools import client
from ..tools.markup import E, response
from .voiceml_call import CALL_SID

MAX_PARTICIPANTS = 10
CONFERENCE_EVENTS = "start end join leave mute hold"
CONFERENCE_JOIN_TTL = timedelta(minutes=5)
TERMINAL_PARTICIPANT_STATUSES = {
    "completed",
    "complete",
    "failed",
    "busy",
    "no-answer",
    "canceled",
    "cancelled",
}
_logger = logging.getLogger(__name__)


def _finished(status):
    return status in TERMINAL_PARTICIPANT_STATUSES


def _normalized_status(status):
    if status in ("completed", "complete", "canceled", "cancelled"):
        return "completed"
    if status in ("failed", "busy", "no-answer"):
        return "failed"
    return status


def _twiml(*verbs):
    return response(*verbs).decode()


class VoiceMLPhoneConference(models.Model):
    _name = "voiceml.phone.conference"
    _description = "Browser Phone Conference"
    _order = "id desc"

    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    name = fields.Char(required=True, readonly=True)
    sid = fields.Char(readonly=True)
    state = fields.Selection(
        [("active", "Active"), ("done", "Finished")],
        required=True,
        default="active",
        readonly=True,
    )
    phone_call_ids = fields.One2many("voiceml.phone.call", "conference_id")
    participant_ids = fields.One2many(
        "voiceml.phone.conference.participant", "conference_id"
    )

    _name_uniq = models.Constraint(
        "UNIQUE (company_id, name)", "A conference name is used once per company."
    )

    def write(self, vals):
        company_id = vals.get("company_id")
        if company_id and not self.env.su and company_id not in self.env.companies.ids:
            raise AccessError(self.env._("The conference company must be active."))
        return super().write(vals)

    @api.model
    def _for_user(self, company, user, conference_id, active=True):
        conference = self.search(
            [
                ("id", "=", conference_id if isinstance(conference_id, int) else 0),
                ("company_id", "=", company.id),
                ("user_id", "=", user.id),
            ],
            limit=1,
        )
        if not conference:
            raise UserError(self.env._("You cannot control this conference."))
        if active and conference.state != "active":
            raise UserError(self.env._("This conference has ended."))
        return conference

    @api.model
    def _for_webhook(self, company, conference_id, params):
        conference = self.search(
            [
                ("id", "=", conference_id),
                ("company_id", "=", company.id),
            ],
            limit=1,
        )
        if not conference:
            return self.browse()
        friendly = params.get("FriendlyName", "")
        sid = params.get("ConferenceSid", "")
        if friendly and friendly != conference.name:
            return self.browse()
        if sid and conference.sid and sid != conference.sid:
            return self.browse()
        return conference

    def _callback_url(self):
        self.ensure_one()
        url = self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/conference/{self.id}"
        )
        if not url:
            raise UserError(self.env._("Odoo's base URL must use https."))
        return url

    def _recording_url(self):
        self.ensure_one()
        return self.company_id._voiceml_signed_url(
            f"/voiceml/webhook/phone/conference-recording/{self.id}"
        )

    def _host_call(self):
        self.ensure_one()
        return self.phone_call_ids.filtered(
            lambda call: call.user_id == self.user_id and not call.conference_invite
        )[:1]

    def _recorded(self):
        host = self._host_call()
        return bool(host and (host._recorded() or host._recording_policy() == "always"))

    def _document(self, participant, end_on_exit=False):
        """The TwiML that brings one leg into this room."""
        self.ensure_one()
        recorded = self._recorded()
        return _twiml(
            E(
                "Dial",
                E(
                    "Conference",
                    self.name,
                    beep=False,
                    waitUrl="",
                    startConferenceOnEnter=True,
                    endConferenceOnExit=end_on_exit,
                    maxParticipants=MAX_PARTICIPANTS,
                    participantLabel=participant.marker,
                    statusCallback=self._callback_url(),
                    statusCallbackEvent=CONFERENCE_EVENTS,
                    statusCallbackMethod="POST",
                    record="record-from-start" if recorded else None,
                    recordingStatusCallback=self._recording_url() if recorded else None,
                ),
                action=self.company_id._voiceml_signed_url(
                    "/voiceml/webhook/phone/dial"
                ),
            )
        )

    def _participant_data(self):
        return [
            {
                "id": participant.id,
                "call_sid": participant.call_sid or "",
                "label": participant.label or participant.number or "",
                "number": participant.number or "",
                "user_id": participant.user_id.id or False,
                "status": participant.status,
                "muted": participant.muted,
                "hold": participant.hold,
                "is_host": participant.is_host,
            }
            for participant in self.participant_ids
            if not _finished(participant.status)
        ]

    def _data(self):
        self.ensure_one()
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "participants": self._participant_data() if self.state != "done" else [],
        }

    def _notify(self):
        """Tell the host and joined guests; pending invitees get only an invite."""
        for conference in self:
            state = {
                "id": conference.id,
                "kind": "state",
                "state": conference.state,
                "conference": conference._data(),
            }
            conference.env["bus.bus"].sudo()._sendone(
                conference.user_id.partner_id,
                "voiceml_phone/conference",
                state,
            )
            for call in conference.phone_call_ids.filtered(
                lambda call: call.conference_invite
            ):
                if call.state == "ticket":
                    conference.env["bus.bus"].sudo()._sendone(
                        call.user_id.partner_id,
                        "voiceml_phone/conference",
                        {
                            "id": conference.id,
                            "kind": "invite",
                            "host": conference.user_id.name,
                            # a tab in another company would not find it
                            "company_id": conference.company_id.id,
                        },
                    )
                    continue
                if call.browser_sid:
                    conference.env["bus.bus"].sudo()._sendone(
                        call.user_id.partner_id,
                        "voiceml_phone/conference",
                        state,
                    )
                if call.state == "done":
                    conference.env["bus.bus"].sudo()._sendone(
                        call.user_id.partner_id,
                        "voiceml_phone/conference",
                        {
                            "id": conference.id,
                            "kind": "invite-end",
                            "host": conference.user_id.name,
                        },
                    )

    def _new_participant(self, **values):
        self.ensure_one()
        values.setdefault("marker", f"p-{secrets.token_hex(12)}")
        return (
            self.env["voiceml.phone.conference.participant"]
            .sudo()
            .create({"conference_id": self.id, **values})
        )

    @api.model
    def _start(self, company, user, item, sdk):
        """Move the current other party into a room and issue a host ticket."""
        if item.conference_id:
            raise UserError(self.env._("This call is already in a conference."))
        with self.env.cr.savepoint():
            conference = self.sudo().create(
                {
                    "company_id": company.id,
                    "user_id": user.id,
                    "name": f"odoo-{secrets.token_hex(16)}",
                }
            )
            item.write({"conference_id": conference.id, "state": "conference"})
            ticket = item._reissue()
            conference._new_participant(
                phone_call_id=item.id,
                is_host=True,
                label=user.name,
                marker=f"host-{conference.id}",
                status="connecting",
            )
            party = conference._new_participant(
                call_sid=item.other_sid,
                label=item.remote or item.destination or "",
                number=item.remote or "",
                marker=f"party-{conference.id}",
                status="connecting",
            )
            # The old <Dial> ends when this leg leaves; its action sees the
            # conference state and leaves the row alone.
            item._redirect(sdk, UpdateCallRequest(Twiml=conference._document(party)))
        conference._notify()
        return {
            "ticket": ticket,
            "remote": item.remote or conference.name,
            "conference": conference._data(),
        }

    def _browser_joined(self, call, sid):
        """Name the new browser leg on its participant and log an invite."""
        self.ensure_one()
        participant = self.participant_ids.filtered(
            lambda participant: participant.phone_call_id == call
        )[:1]
        if participant:
            participant.write({"call_sid": sid, "status": "connecting"})
        if call.conference_invite:
            self.env["voiceml.call"]._voiceml_log(
                self.company_id,
                sid,
                "internal",
                False,
                False,
                user_id=call.user_id.id,
                peer_user_id=self.user_id.id,
            )
        self._notify()

    def _browser_document(self, call):
        self.ensure_one()
        participant = self.participant_ids.filtered(
            lambda participant: participant.phone_call_id == call
        )[:1]
        if not participant:
            raise UserError(
                self.env._("This conference invitation is no longer valid.")
            )
        return self._document(participant, end_on_exit=participant.is_host)

    def _provider_sid(self, sdk):
        """Resolve the provider's CF sid from our random friendly name."""
        self.ensure_one()
        if self.sid:
            return self.sid
        result = sdk.conferences.list(friendly_name=self.name, status="in-progress")
        matches = [
            conference
            for conference in result.conferences
            if conference.friendly_name == self.name
            and conference.status == "in-progress"
            and conference.sid
        ]
        if len(matches) != 1:
            raise UserError(self.env._("The conference is not connected yet."))
        self.sid = matches[0].sid
        return self.sid

    def _end_guest_row(self, participant):
        if participant.phone_call_id and not participant.is_host:
            participant.phone_call_id._end()

    def _mark_left(self, participant):
        participant.status = "completed"
        self._end_guest_row(participant)

    def _refresh(self, sdk):
        """Reconcile the local labels with the provider's live participants."""
        self.ensure_one()
        if self.state == "done":
            return self._data()
        try:
            sid = self._provider_sid(sdk)
            result = sdk.conferences.list_participants(sid)
        except voiceml.ApiError as exc:
            if exc.status_code == 404:
                return self._data()
            raise
        except UserError:
            # The first leg may not have materialised the room yet.
            return self._data()
        self.sid = sid
        seen = set()
        Participant = self.env["voiceml.phone.conference.participant"].sudo()
        for remote in result.participants:
            if not remote.call_sid:
                continue
            seen.add(remote.call_sid)
            participant = self.participant_ids.filtered(
                lambda participant, sid=remote.call_sid, label=remote.label: (
                    participant.call_sid == sid
                    or (label and participant.marker == label)
                )
            )[:1]
            status = _normalized_status(remote.status)
            values = {
                "call_sid": remote.call_sid,
                "status": status,
                "joined": remote.status in ("connected", "on-hold"),
                "muted": bool(remote.muted),
                "hold": bool(remote.hold),
            }
            if participant:
                participant.lock_for_update()
                if _finished(participant.status):
                    continue
                participant.write(values)
            else:
                participant = Participant.create(
                    {
                        "conference_id": self.id,
                        "marker": remote.label or f"provider-{remote.call_sid}",
                        "label": remote.label or remote.call_sid,
                        **values,
                    }
                )
            if _finished(status):
                self._end_guest_row(participant)
        deadline = fields.Datetime.now() - CONFERENCE_JOIN_TTL
        for participant in self.participant_ids:
            if not participant.call_sid or participant.call_sid in seen:
                continue
            ringing = participant.status in ("connecting", "ringing")
            if participant.status in ("connected", "on-hold") or (
                ringing and participant.create_date < deadline
            ):
                if ringing:
                    # VoiceTel lists joined members only: a leg still ringing,
                    # given up here, must not join the room untracked later
                    self._end_leg(sdk, participant.call_sid)
                self._mark_left(participant)
        host = self.participant_ids.filtered(lambda participant: participant.is_host)[
            :1
        ]
        if host and _finished(host.status):
            # End the provider room before forgetting it locally. In particular,
            # an unjoined host must not leave the original party connected.
            self._leave(sdk)
            return self._data()
        self._notify()
        return self._data()

    def _caller_id(self):
        host = self._host_call()
        if host and host.caller_id:
            return host.caller_id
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

    def _expire_invitations(self):
        """Release browser invitations whose short-lived ticket has expired."""
        self.ensure_one()
        changed = False
        for call in self.phone_call_ids.filtered(
            lambda call: call.conference_invite and call.state == "ticket"
        ):
            if call._fresh():
                continue
            self.participant_ids.filtered(
                lambda participant, call=call: participant.phone_call_id == call
            ).write({"status": "completed"})
            call._end()
            changed = True
        if changed:
            self._notify()

    def _check_capacity(self):
        self.ensure_one()
        # two tabs inviting at once count one after the other
        self.lock_for_update()
        self._expire_invitations()
        used = self.participant_ids.filtered(
            lambda participant: not _finished(participant.status)
        )
        if len(used) >= MAX_PARTICIPANTS:
            raise UserError(
                self.env._(
                    "A conference has at most %s participants.", MAX_PARTICIPANTS
                )
            )

    def _invite(self, sdk, number=False, colleague=None):
        """Invite a PSTN number, a colleague's phone, or their browser."""
        self.ensure_one()
        self._check_capacity()
        colleague = colleague or self.env["res.users"]
        caller_id = self._caller_id()
        if colleague and colleague._voiceml_browser_client(self.company_id):
            with self.env.cr.savepoint():
                call = (
                    self.env["voiceml.phone.call"]
                    .sudo()
                    .create(
                        {
                            "company_id": self.company_id.id,
                            "user_id": colleague.id,
                            "direction": "internal",
                            "colleague_id": self.user_id.id,
                            "conference_id": self.id,
                            "conference_invite": True,
                            "state": "ticket",
                            "ticket": secrets.token_urlsafe(24),
                            "ticket_date": fields.Datetime.now(),
                            "remote": self.user_id.name,
                            "caller_id": caller_id,
                        }
                    )
                )
                self._new_participant(
                    phone_call_id=call.id,
                    user_id=colleague.id,
                    label=colleague.name,
                    number=colleague.voiceml_phone or "",
                    status="invited",
                )
            self._notify()
            return self._data()
        destination = number or (colleague and colleague.voiceml_phone) or False
        if not destination:
            raise UserError(self.env._("This colleague cannot take a call right now."))
        with self.env.cr.savepoint():
            participant = self._new_participant(
                user_id=colleague.id,
                label=colleague.name if colleague else destination,
                number=destination,
                status="connecting",
            )
            # by the room's SID once known: by its name, a room that ended
            # unnoticed would be started anew (VoiceTel), untracked
            created = sdk.conferences.create_participant(
                self.sid or self.name,
                CreateParticipantRequest(
                    from_=caller_id,
                    to=destination,
                    label=participant.marker,
                    start_conference_on_enter=True,
                    end_conference_on_exit=False,
                    status_callback=self._callback_url(),
                    status_callback_method="POST",
                    status_callback_event=["initiated", "answered", "completed"],
                    conference_status_callback=self._callback_url(),
                    conference_status_callback_method="POST",
                    conference_status_callback_event=CONFERENCE_EVENTS,
                ),
            )
            if not CALL_SID.fullmatch(created.call_sid or ""):
                raise UserError(self.env._("The provider did not return a call SID."))
            participant.write({"call_sid": created.call_sid, "status": "ringing"})
            host = self._host_call()
            values = {"user_id": self.user_id.id}
            # the host's lead goes with the room; the host's contact is the
            # host's own other party, not this participant's
            if (
                host
                and host.record_model_id
                and host.record_model_id.model != ("res.partner")
            ):
                values.update(
                    record_model_id=host.record_model_id.id,
                    record_res_id=host.record_res_id,
                )
            self.env["voiceml.call"]._voiceml_log(
                self.company_id,
                created.call_sid,
                "outbound",
                caller_id,
                destination,
                **values,
            )
        self._notify()
        return self._data()

    def _remove(self, sdk, participant_id):
        self.ensure_one()
        participant = self.participant_ids.filtered(
            lambda participant: participant.id == participant_id
        )[:1]
        if not participant:
            raise UserError(self.env._("This participant is not in the conference."))
        if participant.is_host:
            raise UserError(self.env._("The host leaves the conference instead."))
        if participant.call_sid and not _finished(participant.status):
            try:
                sdk.conferences.kick_participant(
                    self._provider_sid(sdk), participant.call_sid
                )
            except voiceml.ApiError as exc:
                if exc.status_code != 404:
                    raise
                # not in the room yet: its leg must not join it later, unlisted
                self._end_leg(sdk, participant.call_sid)
        if participant.phone_call_id:
            participant.phone_call_id._end()
        participant.status = "completed"
        self._notify()
        return self._data()

    def _finish(self):
        """Forget the room and every browser row belonging to it."""
        for conference in self:
            if conference.state == "done":
                continue
            conference.state = "done"
            conference.participant_ids.filtered(
                lambda participant: not _finished(participant.status)
            ).write({"status": "completed"})
            conference.phone_call_ids._end()
            conference._notify()

    def _put_out(self, call_sid):
        """A removed participant joined after all: it does not stay to listen."""
        with client.client(self.company_id) as sdk:
            try:
                sdk.conferences.kick_participant(self._provider_sid(sdk), call_sid)
            except (voiceml.VoiceMLError, UserError):
                self._end_leg(sdk, call_sid)

    def _end_leg(self, sdk, call_sid):
        """End one leg at the provider; one already gone is no error."""
        try:
            sdk.calls.update(call_sid, UpdateCallRequest(Status="completed"))
        except voiceml.VoiceMLError as exc:
            _logger.info("Conference leg %s was already gone: %s", call_sid, exc)

    def _leave(self, sdk):
        """End the room for everyone, including legs not yet joined."""
        self.ensure_one()
        if self.state == "done":
            return
        try:
            sdk.conferences.end(self._provider_sid(sdk))
        except voiceml.ApiError as exc:
            if exc.status_code != 404:
                raise
        except UserError:
            # No room exists yet: end the legs Odoo knows about instead.
            for participant in self.participant_ids:
                if not participant.call_sid:
                    continue
                try:
                    sdk.calls.update(
                        participant.call_sid, UpdateCallRequest(Status="completed")
                    )
                except voiceml.VoiceMLError as exc:
                    _logger.info(
                        "Conference leg %s was already gone: %s",
                        participant.call_sid,
                        exc,
                    )
        self._finish()

    @api.model
    def _cron_conference_cleanup(self, limit=0):
        """Expire invites and clean legs which never confirmed their join.

        ``limit`` bounds rooms needing work, not the healthy rooms scanned first;
        zero, the default, visits every active room.
        """
        conferences = self.search([("state", "=", "active")], order="create_date, id")
        deadline = fields.Datetime.now() - CONFERENCE_JOIN_TTL
        processed = 0
        for conference in conferences:
            conference._expire_invitations()
            if conference.state != "active":
                continue
            unconfirmed = conference.participant_ids.filtered(
                lambda participant: not participant.joined
                and not _finished(participant.status)
            )
            if not unconfirmed:
                continue
            if limit and processed >= limit:
                break
            processed += 1
            try:
                with client.client(conference.company_id) as sdk:
                    conference._refresh(sdk)
                    if conference.state != "active":
                        continue
                    host = conference.participant_ids.filtered(
                        lambda participant: participant.is_host
                    )[:1]
                    if host and not host.joined and conference.create_date < deadline:
                        conference._leave(sdk)
                        continue
                    cleaned = False
                    for participant in conference.participant_ids:
                        if (
                            participant.is_host
                            or participant.joined
                            or not participant.call_sid
                            or participant.create_date >= deadline
                            or participant.status not in ("connecting", "ringing")
                        ):
                            continue
                        try:
                            sdk.calls.update(
                                participant.call_sid,
                                UpdateCallRequest(Status="completed"),
                            )
                        except voiceml.VoiceMLError as exc:
                            _logger.info(
                                "Conference leg %s was already gone: %s",
                                participant.call_sid,
                                exc,
                            )
                        conference._mark_left(participant)
                        cleaned = True
                    if cleaned:
                        conference._notify()
            except UserError as exc:
                # Keep the room for the next run: it may still be live.
                _logger.info(
                    "Conference %s cleanup could not reach the provider: %s",
                    conference.id,
                    exc,
                )

    def _event_participant(self, event, call_sid, marker):
        participant = self.participant_ids.filtered(
            lambda participant: (marker and participant.marker == marker)
            or (call_sid and participant.call_sid == call_sid)
        )[:1]
        if (
            not participant
            and event == "participant-join"
            and CALL_SID.fullmatch(call_sid or "")
        ):
            participant = self._new_participant(
                call_sid=call_sid,
                marker=marker or f"provider-{call_sid}",
                label=marker or call_sid,
                status="connected",
                joined=True,
            )
        return participant

    def _event_values(self, event, params):
        values = {}
        if event == "participant-join":
            values["status"] = "connected"
            values["joined"] = True
        elif event == "participant-leave":
            values["status"] = "completed"
        elif event == "participant-mute":
            values["muted"] = params.get("Muted") == "true"
        elif event == "participant-unmute":
            values["muted"] = False
        elif event == "participant-hold":
            values["hold"] = params.get("Hold") == "true"
            values["status"] = "on-hold" if values["hold"] else "connected"
        elif event == "participant-unhold":
            values["hold"] = False
            values["status"] = "connected"
        if params.get("CallStatus") and event != "participant-leave":
            status = params["CallStatus"]
            values["status"] = {
                "initiated": "ringing",
                "ringing": "ringing",
                "in-progress": "connected",
                "answered": "connected",
            }.get(status, _normalized_status(status))
        return values

    def _update_event_call(self, call_sid, params):
        call = self.env["voiceml.call"].search(
            [("sid", "=", call_sid), ("company_id", "=", self.company_id.id)],
            limit=1,
        )
        if call:
            call._voiceml_status(params)

    def _event(self, params):
        """Apply one signed conference or participant callback."""
        self.ensure_one()
        self.lock_for_update()
        event = params.get("StatusCallbackEvent", "")
        call_sid = params.get("CallSid", "")
        marker = params.get("ParticipantLabel", "")
        call_status = params.get("CallStatus")
        if self.state == "done":
            if _finished(call_status) and call_sid in self.participant_ids.mapped(
                "call_sid"
            ):
                self._update_event_call(call_sid, params)
            return
        if params.get("ConferenceSid"):
            self.sid = params["ConferenceSid"]
        if event in ("conference-end", "end"):
            self._finish()
            return
        if event in ("conference-start", "start"):
            self._notify()
            return
        participant = self._event_participant(event, call_sid, marker)
        if participant:
            participant.lock_for_update()
            if _finished(participant.status):
                if participant.call_sid == call_sid and _finished(call_status):
                    self._update_event_call(call_sid, params)
                if event == "participant-join" and call_sid and not participant.is_host:
                    self._put_out(call_sid)
                return
            values = self._event_values(event, params)
            if call_sid:
                values["call_sid"] = call_sid
            if values:
                participant.write(values)
            if call_status:
                self._update_event_call(call_sid, params)
            if _finished(participant.status):
                self._end_guest_row(participant)
                if participant.is_host:
                    if event == "participant-leave":
                        self._finish()
                    else:
                        # A terminal status without a leave event still needs
                        # provider cleanup, not just a local done row.
                        with client.client(self.company_id) as sdk:
                            self._leave(sdk)
                    return
        self._notify()
