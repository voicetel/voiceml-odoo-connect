import base64
import logging
import re
from datetime import timedelta

import voiceml
from psycopg2.errors import LockNotAvailable, UniqueViolation
from voiceml.models import CreateCallRequest, UpdateCallRequest

from odoo import api, fields, models
from odoo.exceptions import AccessError, ConcurrencyError, UserError
from odoo.tools import SQL, mute_logger

from ..tools import audio as audio_tools
from ..tools import client
from ..tools.markup import E, response
from ..tools.spoken import say
from .voiceml_number import E164
from .voiceml_recording_analysis import ANALYSIS_MIXIN
from .voiceml_sip_credential import _iso_moment, _moment

_logger = logging.getLogger(__name__)
CALL_SID = re.compile(r"^CA[0-9A-Za-z]{32}$")
RECORDING_SID = re.compile(r"^RE[0-9A-Za-z]{32}$")
# Twilio CallStatus values in lifecycle order; terminal ones share the last rank
STATUS_RANK = {
    "queued": 0,
    "initiated": 1,
    "ringing": 2,
    "in-progress": 3,
    "completed": 4,
    "busy": 4,
    "failed": 4,
    "no-answer": 4,
    "canceled": 4,
}
STATUSES = [(s, s.replace("-", " ").title()) for s in STATUS_RANK]
# How an agent call ended: set by the relay, the machine detector or the done webhook
OUTCOMES = (
    "completed",
    "hangup",
    "transfer",
    "machine",
    "max_duration",
    "max_turns",
    "idle",
    "disconnected",
    "error",
)
# the one outcome that is not final: the relay lost the session's socket, and the
# call may go on with another session, a machine answer or the provider's verdict
DISCONNECTED = "disconnected"
MACHINE_ANSWERS = ("machine", "fax")  # Twilio AnsweredBy values that are not a person
MAX_RECORDING_BYTES = 50 * 1024 * 1024
MAX_AUDIO_TRIES = 5
# a price that has not arrived after this many polls is given up on
MAX_PRICE_TRIES = 12
# a call with no final status this long after it was logged is read from the
# provider (a final status callback that came before the call was logged, or
# that never came), again at most every STALE_RECHECK, for up to a day
STALE_CALL = timedelta(minutes=15)
STALE_RECHECK = timedelta(minutes=30)
STALE_FOR = timedelta(days=1)
# how long the missed-call notice waits for a call row another request holds
MISSED_LOCK_WAIT = "5s"
DURATION = re.compile(r"[0-9]{1,6}")
# per kind of audio: the fields that say it was given up on, and how often it failed
AUDIO_STATE = {
    "recording": ("audio_skipped", "audio_tries"),
    "voicemail": ("voicemail_skipped", "voicemail_tries"),
    # what was recorded after a browser phone user transferred the call
    "transfer_recording": (
        "transfer_recording_skipped",
        "transfer_recording_tries",
    ),
    # the recording of a browser phone conference room
    "conference_recording": (
        "conference_recording_skipped",
        "conference_recording_tries",
    ),
}


# what became of a call to the public network the user placed
OUTBOUND_OUTCOMES = {
    "completed": "answered",
    "no-answer": "no_answer",
    "busy": "busy",
    "canceled": "cancelled",
    "failed": "failed",
}


def _validated_in(caller_id, company):
    """A caller ID only this company may present."""
    return caller_id.state == "validated" and caller_id.company_id == company


class VoiceMLCall(models.Model):
    _name = "voiceml.call"
    _inherit = [ANALYSIS_MIXIN]
    _description = "VoiceML Call"
    _order = "id desc"
    _rec_name = "sid"

    sid = fields.Char("Call SID", required=True, readonly=True, index=True)
    parent_sid = fields.Char("Parent SID", readonly=True, index="btree_not_null")
    company_id = fields.Many2one("res.company", required=True, readonly=True)
    direction = fields.Selection(
        [("inbound", "Inbound"), ("outbound", "Outbound"), ("internal", "Internal")],
        required=True,
        readonly=True,
    )
    from_number = fields.Char("From", readonly=True)
    to_number = fields.Char("To", readonly=True)
    partner_id = fields.Many2one("res.partner", readonly=True, index="btree_not_null")
    user_id = fields.Many2one("res.users", readonly=True, index="btree_not_null")
    # an internal call: the colleague the user called, who may see the call
    peer_user_id = fields.Many2one(
        "res.users", "Colleague", readonly=True, index="btree_not_null"
    )
    ring_user_ids = fields.Many2many(
        "res.users",
        "voiceml_call_ring_user_rel",
        "call_id",
        "user_id",
        "Ring Group",
        readonly=True,
        help="The ring group members this call rang; each of them may see it.",
    )
    status = fields.Selection(STATUSES, default="queued", required=True, readonly=True)
    date_end = fields.Datetime("Ended", readonly=True)
    duration = fields.Integer(readonly=True, help="Seconds.")
    price = fields.Float(readonly=True, digits=(12, 5))
    price_unit = fields.Char(readonly=True)
    price_done = fields.Boolean(readonly=True)
    price_tries = fields.Integer(readonly=True, default=0)
    status_checked_at = fields.Datetime(
        "Status Read",
        readonly=True,
        copy=False,
        help="When the job last read the status.",
    )
    recording_sid = fields.Char(readonly=True)
    recording_id = fields.Many2one("ir.attachment", readonly=True)
    voicemail_sid = fields.Char(readonly=True)
    voicemail_id = fields.Many2one("ir.attachment", readonly=True)
    audio_skipped = fields.Boolean(
        "Recording Skipped", readonly=True, help="Download failed or too large."
    )
    audio_tries = fields.Integer("Recording Tries", readonly=True, default=0)
    voicemail_skipped = fields.Boolean(
        readonly=True, help="Download failed or too large."
    )
    voicemail_tries = fields.Integer(readonly=True, default=0)
    transfer_recording_sid = fields.Char(readonly=True)
    transfer_recording_id = fields.Many2one(
        "ir.attachment", "Recording After Transfer", readonly=True
    )
    transfer_recording_skipped = fields.Boolean(
        readonly=True, help="Download failed or too large."
    )
    transfer_recording_tries = fields.Integer(readonly=True, default=0)
    conference_recording_sid = fields.Char(readonly=True)
    conference_recording_id = fields.Many2one("ir.attachment", readonly=True)
    conference_recording_skipped = fields.Boolean(
        readonly=True, help="Download failed or too large."
    )
    conference_recording_tries = fields.Integer(readonly=True, default=0)
    # what the browser phone recorded: the user's button, or every call
    recording_ids = fields.One2many(
        "voiceml.call.recording", "call_id", "Browser Recordings", readonly=True
    )
    agent_id = fields.Many2one("voiceml.agent", readonly=True, index="btree_not_null")
    # the user an agent or a browser phone user handed the call to: they may
    # see it, and its voicemail is theirs
    handoff_target_id = fields.Many2one("res.users", "Transferred To", readonly=True)
    transferred_by_id = fields.Many2one("res.users", readonly=True)
    transfer_number = fields.Char("Transferred To Number", readonly=True)
    # nobody took the call where it rang: a user, a ring group or a transfer
    missed = fields.Boolean(readonly=True)
    agent_outcome = fields.Selection([(o, o) for o in OUTCOMES], readonly=True)
    transcript = fields.Text(readonly=True)
    summary = fields.Text(readonly=True)
    record_model_id = fields.Many2one("ir.model", "Record Type", readonly=True)
    record_res_id = fields.Integer("Record ID", readonly=True)
    voicemail_transcript = fields.Text(readonly=True)

    _sid_uniq = models.Constraint("UNIQUE (sid)", "A call is logged once.")
    _record_analysis_idx = models.Index(
        "(record_model_id, record_res_id, analysis_state, date_end)"
    )

    @api.model
    def _voiceml_partner(self, number):
        if not number or not E164.fullmatch(number):
            return self.env["res.partner"]
        company = ("company_id", "in", [False, self.env.company.id])
        return self.env["res.partner"].search(
            [("phone_sanitized", "=", number), company], order="id", limit=1
        )

    def _voiceml_number(self):
        """The company number this call ran on, from the leg it owns."""
        self.ensure_one()
        line = self.from_number if self.direction == "outbound" else self.to_number
        return self.env["voiceml.number"].search(
            [("phone", "=", line), ("company_id", "=", self.company_id.id)], limit=1
        )

    def _voiceml_link_record(self, number, sudo=False):
        """Create the number's target record for this call and link it."""
        self.ensure_one()
        if self.record_model_id:  # linked once: the record it already has
            model = self.record_model_id.sudo().model
            return self.env[model].browse(self.record_res_id)
        outbound = self.direction == "outbound"
        other = self.to_number if outbound else self.from_number
        partner = self.partner_id
        if not partner and other:  # an unknown other party becomes a contact
            if not sudo:  # a person needs the right to create contacts
                self.env["res.partner"].check_access("create")
            partner = (
                self.env["res.partner"].sudo().create({"name": other, "phone": other})
            )
            self.sudo().partner_id = partner
        who = (partner.name or other or "?").strip()
        name = (
            self.env._("Call to %s", who)
            if outbound
            else self.env._("Call from %s", who)
        )
        if sudo:
            record = number._voiceml_make_record(self.company_id, partner, name)
        else:
            model, values = number._voiceml_record_values(
                self.company_id, partner, name
            )
            record = model.create(values)
        self.sudo().write(
            {"record_model_id": number.target_model_id.id, "record_res_id": record.id}
        )
        return record

    @api.model
    def _voiceml_log(
        self,
        company,
        sid,
        direction,
        from_number,
        to_number,
        *,
        call=None,
        retry=False,
        **values,
    ):
        """Create the call once; ``call`` is a lookup the caller already made.

        ``retry``: the request has done nothing outside Odoo yet, so it may run
        again from the start (see the end of this method).
        """
        if not CALL_SID.fullmatch(sid or ""):
            return self.browse()
        if call is None:
            call = self.search_fetch(
                [("sid", "=", sid)], ["agent_id", "user_id", "partner_id"], limit=1
            )
        if call:
            return call._voiceml_fill(values)
        other = from_number if direction == "inbound" else to_number
        new = {
            "sid": sid,
            "company_id": company.id,
            "direction": direction,
            "from_number": from_number if E164.fullmatch(from_number or "") else False,
            "to_number": to_number if E164.fullmatch(to_number or "") else False,
            "partner_id": self._voiceml_partner(other).id,
            **values,
        }
        try:
            # a provider retry or a racing status callback may log the SID first
            with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                return self.create(new)
        except UniqueViolation:
            logged = self.search([("sid", "=", sid)], limit=1)
        if not logged:
            # A concurrent request logged the SID and committed after this
            # transaction began: its snapshot (REPEATABLE READ) cannot see that
            # row, and only a fresh transaction can. A status dropped here would
            # leave the call in progress for good.
            if retry:
                raise ConcurrencyError(f"Call {sid} was logged by a concurrent request")
            _logger.warning(
                "Call %s was logged by a concurrent request; not updated", sid
            )
        return logged._voiceml_fill(values)

    @api.model
    def _voiceml_contact_origin(self, values):
        """A call placed from a contact is that contact's call, not a linked record.

        For the leg dialed from the contact only: a conference participant or any
        other leg has its own other party.
        """
        if not values.get("record_model_id"):
            return values
        if values["record_model_id"] != self.env["ir.model"]._get_id("res.partner"):
            return values
        values = dict(values)
        values.pop("record_model_id")
        values["partner_id"] = values.pop("record_res_id", False) or False
        return values

    def _voiceml_fill(self, values):
        """Keep what a later request knows and the logged call still lacks."""
        # relay_binding too: a status callback may log an outbound agent call
        # before Odoo has, and the call must not start without its secret
        missing = {
            name: values[name]
            for name in ("agent_id", "user_id", "partner_id", "relay_binding")
            if self and values.get(name) and not self.sudo()[name]
        }
        if missing:
            self.write(missing)
        return self

    def _voiceml_status(self, params, ended=None):
        """Apply a status the provider reported; ``ended``: its own end time."""
        self.ensure_one()
        status = params.get("CallStatus")
        rank = STATUS_RANK.get(status, -1)
        if rank < 0:
            return
        self.flush_recordset(["status"])
        # Lock the call row and read its committed status in one query. A
        # concurrent callback that waited on the lock sees the status that
        # writer committed, so only one terminal update writes and posts notes.
        self.env.cr.execute(
            f'SELECT status, agent_id FROM "{self._table}" WHERE id = %s FOR UPDATE',
            (self.id,),
        )
        row = self.env.cr.fetchone()
        if not row or rank <= STATUS_RANK[row[0]]:
            return
        if row[1] and params.get("AnsweredBy", "").startswith(MACHINE_ANSWERS):
            self._voiceml_machine_answer()
        values = {"status": status}
        if rank == 4:
            duration = params.get("CallDuration", "")
            values.update(
                date_end=ended or fields.Datetime.now(),
                duration=int(duration) if DURATION.fullmatch(duration) else 0,
            )
        self.write(values)
        if rank == 4:
            # an ended call is not reconnected: its conversation checkpoint goes
            self.sudo().filtered("relay_state").write({"relay_state": False})
            self._voiceml_post_summary()

    def _voiceml_agent_settled(self):
        """Whether the agent call has an outcome that nothing later replaces."""
        return self.agent_outcome not in (False, DISCONNECTED)

    def _voiceml_machine_answer(self):
        if self._voiceml_agent_settled():
            return
        self.agent_outcome = "machine"
        _logger.info("Machine answered agent call %s; hanging up", self.sid)
        try:
            with client.client(self.company_id) as sdk:
                sdk.calls.update(self.sid, UpdateCallRequest(status="completed"))
        except (UserError, ValueError) as exc:
            # a provider failure, a timeout or an unreadable answer: the webhook
            # that reported the machine must still be acknowledged
            _logger.error("Could not hang up %s: %s", self.sid, exc)

    def _voiceml_post_summary(self):
        if not self.partner_id:
            return
        partner = self.partner_id.sudo()
        # the webhook speaks to callers; the contact's record keeps its language
        env = self._voiceml_lang_env(partner.lang)
        # the webhook user may not write partners; this posts a plain log note
        partner.with_env(env)._message_log(
            body=self.with_env(env)._voiceml_summary_body()
        )

    def _voiceml_summary_body(self):
        return self.env._(
            "%(direction)s call %(status)s, %(duration)s s%(user)s.",
            direction=dict(self._fields["direction"].selection)[self.direction],
            status=dict(STATUSES)[self.status].lower(),
            duration=self.duration,
            user=f" ({self.user_id.name})" if self.user_id else "",
        )

    def _voiceml_recent_line(self, viewer=None):
        """This call as a line of ``viewer``'s recent calls, seen from their side.

        An internal call is one they placed when they are its user, and one
        they received when they are the colleague it rang.
        """
        self.ensure_one()
        internal = self.direction == "internal"
        received = internal and viewer and self.peer_user_id == viewer
        inbound = self.direction == "inbound" or received
        if internal:
            colleague = self.user_id if received else self.peer_user_id
        if inbound:
            if self.voicemail_sid:
                outcome = "voicemail"
            elif self.missed or self.status in (
                "busy",
                "failed",
                "no-answer",
                "canceled",
            ):
                outcome = "missed"
            else:
                outcome = "answered" if self.status == "completed" else "in_progress"
        else:
            outcome = OUTBOUND_OUTCOMES.get(self.status, "in_progress")
        if internal:
            return {
                "id": self.id,
                "direction": "inbound" if received else "outbound",
                "number": "",
                "name": colleague.sudo().name or "",
                "partner_id": False,
                "colleague_id": colleague.id or False,
                "outcome": outcome,
                "duration": self.duration,
                "date": fields.Datetime.to_string(self.create_date),
            }
        return {
            "id": self.id,
            "direction": self.direction,
            "number": (self.from_number if inbound else self.to_number) or "",
            "name": self.partner_id.display_name or "",
            "partner_id": self.partner_id.id or False,
            "colleague_id": False,
            "outcome": outcome,
            "duration": self.duration,
            "date": fields.Datetime.to_string(self.create_date),
        }

    def _voiceml_caller_label(self):
        """Who called, for prompts and notices: the colleague of an internal call."""
        if self.direction == "internal":
            return self.user_id.sudo().name or ""
        return self.partner_id.name or self.from_number or ""

    def _voiceml_routed_to(self, user):
        """Whether this call belongs to ``user`` for a missed dial callback."""
        self.ensure_one()
        return bool(
            user
            and (
                self.user_id == user
                or self.peer_user_id == user
                or self.handoff_target_id == user
            )
        )

    def _voiceml_notify_missed(self, user):
        """Tell the routed user once they missed this call, if it is theirs."""
        if not self or not user:
            return
        self.ensure_one()
        # Wait for a request that holds the row (the status callback of the same
        # call): skipping it lost the notice. Under REPEATABLE READ a row that
        # request changed raises a serialization failure, and Odoo runs this
        # one again.
        self.flush_recordset(["missed"])
        cr = self.env.cr
        try:
            # no longer than the queue's webhooks wait: a scheduled job may hold
            # the row across a provider request
            with cr.savepoint():
                cr.execute(SQL("SET LOCAL lock_timeout = %s", MISSED_LOCK_WAIT))
                cr.execute(
                    SQL(
                        "SELECT missed FROM %s WHERE id = %s FOR UPDATE",
                        SQL.identifier(self._table),
                        self.id,
                    )
                )
                row = cr.fetchone()
                cr.execute(SQL("SET LOCAL lock_timeout = DEFAULT"))
        except LockNotAvailable:
            # this answer is the caller's voicemail: never an error for it
            _logger.info(
                "Call %s was busy; its missed-call notice is skipped", self.sid
            )
            return
        self.invalidate_recordset(["missed"])
        if not row or row[0] or not self._voiceml_routed_to(user):
            return
        self.missed = True
        self.flush_recordset(["missed"])
        caller = self._voiceml_caller_label() or "?"
        user = user.sudo()
        # the webhook speaks to callers; the notice follows the recipient
        env = self._voiceml_lang_env(user.lang)
        env["mail.thread"].sudo().message_notify(
            partner_ids=user.partner_id.ids,
            subject=env._("Missed call"),
            body=env._("Missed call from %s.", caller),
        )

    def _voiceml_transcribe(self, text):
        """Store a completed voicemail transcription; the first one wins."""
        self.ensure_one()
        if not self.voicemail_transcript:
            self.write({"voicemail_transcript": text[:200000]})

    def _voiceml_store_audio(self, kind, recording_sid):
        if not RECORDING_SID.fullmatch(recording_sid or "") or self[f"{kind}_sid"]:
            return
        self.write({f"{kind}_sid": recording_sid})
        self.env.ref("voiceml_connector.cron_fetch_audio").sudo()._trigger()
        if kind != "voicemail":
            return
        targets = self._voiceml_voicemail_targets()
        if targets:
            caller = self._voiceml_caller_label() or "?"
            # each member is told in their own language
            grouped = targets.sudo().grouped(lambda user: user.lang or "en_US")
            for lang, users in grouped.items():
                env = self._voiceml_lang_env(lang)
                # the webhook user may not notify; this tells the user and nothing else
                env["mail.thread"].sudo().message_notify(
                    partner_ids=users.mapped("partner_id").ids,
                    subject=env._("New voicemail"),
                    body=env._("New voicemail from %s.", caller),
                )

    def _voiceml_lang_env(self, lang):
        """This environment in ``lang`` for a note or notice, not the spoken one.

        A language deactivated since it was set would make ``env._`` fail: English.
        """
        active = lang and self.env["res.lang"]._get_data(code=lang).code
        return self.env(context=dict(self.env.context, lang=active or "en_US"))

    def _voiceml_voicemail_targets(self):
        """Who to tell about a voicemail: the call's user, or its ring group."""
        self.ensure_one()
        # a transferred call's voicemail is left for the user it went to, and
        # an internal call's for the colleague who was called
        if self.user_id or self.handoff_target_id or self.peer_user_id:
            return self.handoff_target_id or self.peer_user_id or self.user_id
        return self.sudo().ring_user_ids

    @api.model
    def _voiceml_max_recording_bytes(self):
        """The size limit of one audio file; a bad setting falls back, loudly."""
        raw = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("voiceml_connector.max_recording_bytes")
        )
        if not raw:
            return MAX_RECORDING_BYTES
        try:
            maximum = int(raw)
        except ValueError:
            maximum = 0
        if maximum <= 0:
            _logger.warning(
                "voiceml_connector.max_recording_bytes is not a positive number; "
                "using %d",
                MAX_RECORDING_BYTES,
            )
            return MAX_RECORDING_BYTES
        return maximum

    @api.model
    def _cron_fetch_audio(self, limit=20):
        audio = [
            [
                "&",
                "&",
                (f"{kind}_sid", "!=", False),
                (f"{kind}_id", "=", False),
                (skipped, "=", False),
            ]
            for kind, (skipped, _tries) in AUDIO_STATE.items()
        ]
        domain = ["|"] * (len(audio) - 1)
        for branch in audio:
            domain += branch
        order = ", ".join(
            f"{tries} NULLS FIRST" for _skipped, tries in AUDIO_STATE.values()
        )
        calls = self.search(
            domain,
            order=f"{order}, id desc",
            limit=limit,
        )
        maximum = self._voiceml_max_recording_bytes()
        stored = 0
        for company, company_calls in calls.grouped("company_id").items():
            try:
                with client.client(company) as sdk:
                    for call in company_calls:
                        stored += call._voiceml_fetch_safely(sdk, maximum)
            except UserError as exc:  # one company's settings must not stop the rest
                _logger.warning("Audio of %s not fetched: %s", company.name, exc)
        # the browser phone's recordings, after the calls' own audio
        stored += self.env["voiceml.call.recording"]._cron_fetch(limit)
        if stored and len(calls) == limit:
            # more may wait: go on in a new transaction, so that a stopped
            # worker loses one batch at most
            self.env.ref("voiceml_connector.cron_fetch_audio").sudo()._trigger()

    def _voiceml_fetch_safely(self, sdk, maximum):
        """Fetch one call's audio; its failure never undoes another call's."""
        try:
            with self.env.cr.savepoint():
                return self._voiceml_fetch(sdk, maximum)
        except Exception:
            _logger.exception("Audio of call %s not stored", self.sid)
            for kind in self._voiceml_audio_wanted():
                self._voiceml_audio_failed(kind)
            return 0

    def _voiceml_audio_wanted(self):
        return [
            kind
            for kind, (skipped, _tries) in AUDIO_STATE.items()
            if self[f"{kind}_sid"] and not self[f"{kind}_id"] and not self[skipped]
        ]

    def _voiceml_audio_failed(self, kind, give_up=False):
        skipped, tries = AUDIO_STATE[kind]
        count = self[tries] + 1
        self.write({tries: count, skipped: give_up or count >= MAX_AUDIO_TRIES})

    def _voiceml_fetch(self, sdk, maximum):
        stored = 0
        for kind in self._voiceml_audio_wanted():
            sid = self[f"{kind}_sid"]
            try:
                content = audio_tools.fetch(sdk, sid, maximum)
            except voiceml.VoiceMLError as exc:
                _logger.warning(
                    "Recording %s of %s not downloaded: %s", sid, self.sid, exc
                )
                gone = isinstance(exc, (voiceml.GoneError, voiceml.NotFoundError))
                self._voiceml_audio_failed(kind, give_up=gone)
                continue
            if content is None:
                _logger.warning(
                    "Recording %s of %s skipped: exceeds %d bytes",
                    sid,
                    self.sid,
                    maximum,
                )
                self[AUDIO_STATE[kind][0]] = True
                continue
            self[f"{kind}_id"] = self.env["ir.attachment"].create(
                {
                    "name": f"{kind}-{self.sid}.wav",
                    "datas": base64.b64encode(content),
                    "mimetype": "audio/wav",
                    "res_model": self._name,
                    "res_id": self.id,
                }
            )
            stored += 1
        return stored

    def action_listen(self):
        """Play what was not downloaded, straight from the provider."""
        self.ensure_one()
        missing = [
            kind
            for kind in AUDIO_STATE
            if self[f"{kind}_sid"] and not self[f"{kind}_id"]
        ]
        if not missing:
            raise UserError(self.env._("This call has no audio to listen to."))
        return {
            "type": "ir.actions.act_url",
            "url": f"/voiceml/audio/{self.id}/{missing[0]}",
        }

    def action_create_record(self):
        """Create a record of the call's number target and link it to the call."""
        self.ensure_one()
        if self.record_model_id and self.record_res_id:
            return self.action_open_record()  # linked once; never a blank form
        number = self._voiceml_number()
        if not number or not number.target_model_id:
            raise UserError(self.env._("This call's number has no record target."))
        record = self._voiceml_link_record(number)
        return {
            "type": "ir.actions.act_window",
            "res_model": record._name,
            "res_id": record.id,
            "view_mode": "form",
        }

    def action_open_record(self):
        self.ensure_one()
        self.check_access("read")
        if not (self.record_model_id and self.record_res_id):
            return self.action_create_record()
        model = self.record_model_id.sudo().model
        target = (
            self.env[model].browse(self.record_res_id).exists()
            if model in self.env
            else None
        )
        if not target:
            raise UserError(
                self.env._("The record linked to this call no longer exists.")
            )
        target.check_access("read")
        return {
            "type": "ir.actions.act_window",
            "res_model": model,
            "res_id": target.id,
            "view_mode": "form",
        }

    @api.model
    def _cron_fetch_prices(self, batch=50):
        since = fields.Datetime.now() - timedelta(days=7)
        for company in self.env["res.company"].search(
            [("voiceml_fetch_prices", "=", True)]
        ):
            unpriced = [
                ("company_id", "=", company.id),
                ("price_done", "=", False),
                ("status", "=", "completed"),
            ]
            # a price that did not arrive within a week never will
            self.search([*unpriced, ("date_end", "<", since)]).price_done = True
            # fewest polls first, then oldest: no call waits behind a hopeless one
            calls = self.search(
                [*unpriced, ("date_end", ">=", since)],
                order="price_tries NULLS FIRST, id",
                limit=batch,
            )
            if not calls:
                continue
            try:
                with client.client(company) as sdk:
                    for call in calls:
                        call._voiceml_price(sdk)
            except UserError as exc:  # one company's settings must not stop the rest
                _logger.warning("Prices of %s not read: %s", company.name, exc)

    @api.model
    def _cron_reconcile_status(self, batch=50):
        """Read the status of calls whose final status callback never landed."""
        now = fields.Datetime.now()
        final = [status for status, rank in STATUS_RANK.items() if rank == 4]
        unfinished = [
            ("status", "not in", final),
            ("create_date", "<", now - STALE_CALL),
            ("create_date", ">=", now - STALE_FOR),
            "|",
            ("status_checked_at", "=", False),
            ("status_checked_at", "<", now - STALE_RECHECK),
        ]
        for company in self.env["res.company"].search(
            [("voiceml_account_sid", "!=", False)]
        ):
            calls = self.search(
                [("company_id", "=", company.id), *unfinished],
                order="status_checked_at NULLS FIRST, id",
                limit=batch,
            )
            if not calls:
                continue
            try:
                with client.client(company) as sdk:
                    for call in calls:
                        call._voiceml_reconcile(sdk)
            except UserError as exc:  # one company's settings must not stop the rest
                # an unreachable provider too: the rest waits for the next run
                _logger.warning("Statuses of %s not read: %s", company.name, exc)
            if self.env.context.get("cron_id"):
                # keep this company's results and release its calls before the
                # next company's provider is asked
                self.env["ir.cron"]._commit_progress(len(calls))

    def _voiceml_reconcile(self, sdk):
        self.ensure_one()
        self.status_checked_at = fields.Datetime.now()
        try:
            remote = sdk.calls.get(self.sid)
        except voiceml.APIConnectionError:
            raise  # not answering: asking about the next call would only wait again
        except voiceml.VoiceMLError:  # gone, or a failure: a later run retries
            return
        status = str(remote.status or "")
        if STATUS_RANK.get(status, -1) <= STATUS_RANK[self.status]:
            return
        _logger.info("Call %s: status %s read from the provider", self.sid, status)
        self._voiceml_status(
            {"CallStatus": status, "CallDuration": str(remote.duration or "")},
            # the provider's end time (RFC 2822 on both, ISO 8601 tolerated)
            ended=_moment(remote.end_time) or _iso_moment(remote.end_time) or None,
        )

    def _voiceml_price(self, sdk):
        try:
            remote = sdk.calls.get(self.sid)
            amount = abs(float(remote.price))
        except voiceml.NotFoundError:
            self.price_done = True  # the provider no longer has the call
            return
        except (voiceml.VoiceMLError, TypeError, ValueError):
            # not priced yet, or a failure: a later run retries, a few times
            tries = self.price_tries + 1
            self.write({"price_tries": tries, "price_done": tries >= MAX_PRICE_TRIES})
            return
        unit = (remote.price_unit or "")[:3]
        self.write({"price": amount, "price_unit": unit, "price_done": True})

    @api.model
    def action_click_to_call(self, number, lead_id=False):
        """Ring the user's phone, then ``number``; from a record, that record's call.

        ``lead_id`` names the record the call is placed from: ``[model, id]``, or a
        lead's id (see :meth:`_voiceml_origin_record`).
        """
        origin = self._voiceml_origin_record(lead_id, self.env.user)
        destination = isinstance(number, str) and self._voiceml_origin_format(
            number, origin
        )
        record = None
        if destination and E164.fullmatch(destination):
            record = self._voiceml_browser_origin(destination, lead_id, self.env.user)
        return self._voiceml_click_to_call(number, record=record, origin=origin)

    # the record a call is placed from

    @api.model
    def _voiceml_origin_models(self):
        """The models whose records a call can be placed from, and linked to."""
        return ("res.partner", "crm.lead")

    @api.model
    def _voiceml_origin_record(self, origin, user):
        """The record ``origin`` names, if ``user`` may read it in this company.

        ``origin`` is ``[model, id]`` from a form's Call button, or a lead's id,
        as pages sent before contacts could be named. Anything else is None.
        """
        if isinstance(origin, int) and not isinstance(origin, bool):
            origin = ["crm.lead", origin]
        if not (
            isinstance(origin, (list, tuple))
            and len(origin) == 2
            and origin[0] in self._voiceml_origin_models()
            and origin[0] in self.env
            and isinstance(origin[1], int)
            and not isinstance(origin[1], bool)
            and origin[1] > 0
        ):
            return None
        model, res_id = origin
        company = self.env.company
        records = (
            self.env[model]
            .with_user(user)
            .with_context(allowed_company_ids=[company.id])
        )
        if company not in user.sudo().company_ids or not records.has_access("read"):
            return None
        domain = [("id", "=", res_id)]
        if "company_id" in records._fields:
            domain.append(("company_id", "in", [False, company.id]))
        return records.search(domain, limit=1) or None

    @api.model
    def _voiceml_origin_format(self, number, origin):
        """``number`` in E.164 form, read in the country of ``origin`` if it has one.

        A number on a record is written as its country writes it: a Belgian
        lead's 0470 12 34 56 is +32470123456 for a French company too.
        """
        number = number.strip()[:64] if isinstance(number, str) else ""
        if not number:
            return False
        country = origin and origin.sudo()._phone_get_country().get(origin.id)
        return self._phone_format(number=number, country=country or False)

    @api.model
    def _voiceml_browser_origin(self, number, lead_id, user):
        """The record the call to ``number`` is placed from, to link it to.

        Only a record ``user`` may read, of this company, whose number it is.
        """
        origin = self._voiceml_origin_record(lead_id, user)
        if origin and "phone_sanitized" in origin._fields:
            if origin.phone_sanitized == number:
                return origin
        return None

    @api.model
    def _voiceml_phone_user(self):
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users can place calls."))
        # Read here, as the user: Odoo refuses a company they do not belong to,
        # which it does not check in the sudo environments used from here on.
        self.env.company.ensure_one()
        return user

    @api.model
    def _voiceml_destination(self, number, origin=None):
        number = number.strip()[:64] if isinstance(number, str) else ""
        destination = number and self._voiceml_origin_format(number, origin)
        if not destination or not E164.fullmatch(destination):
            raise UserError(self.env._("%s is not a valid phone number.", number))
        return destination

    @api.model
    def action_browser_call(
        self, number, lead_id=False, user_id=False, video=False, extension_id=False
    ):
        """Authorize one browser call. The browser gets a ticket, nothing else.

        To a phone ``number``, a colleague (``user_id``), or an extension
        (``extension_id``). The provider sends the ticket back when the browser
        calls, so the destination is read from Odoo, never from the browser's
        request. A ``video`` call rings a colleague's browser only.
        """
        user = self._voiceml_phone_user()
        company = self.env.company
        if not company._voiceml_phone_ready():
            return False
        colleague = self.env["res.users"]
        extension = self.env["voiceml.sip.credential"]
        destination = False
        if extension_id:
            if user_id or number:
                raise UserError(self.env._("Choose one destination."))
            if video:
                raise UserError(self.env._("An extension call is audio only."))
            extension = (
                extension.sudo()
                .browse(extension_id if isinstance(extension_id, int) else 0)
                .exists()
            )
            if not extension or not extension._voiceml_call_allowed(company, user):
                raise UserError(
                    self.env._("This extension cannot take a call right now.")
                )
        elif user_id:
            colleague = user._voiceml_transfer_target(user_id, company)
        else:
            destination = self._voiceml_destination(
                number, self._voiceml_origin_record(lead_id, user)
            )
        if video and not (
            colleague
            and company._voiceml_phone_video()
            and colleague._voiceml_browser_client(company)
        ):
            raise UserError(self.env._("This colleague cannot take a video call."))
        caller_id = user.sudo().voiceml_caller_id_id
        if not _validated_in(caller_id, company):
            # the preference is the user's own to write, so it is not trusted
            caller_id = (
                self.env["voiceml.caller.id"]
                .sudo()
                .search(
                    [("company_id", "=", company.id), ("is_default", "=", True)],
                    limit=1,
                )
            )
        if not _validated_in(caller_id, company):
            raise UserError(
                self.env._(
                    "Sync a number, choose a caller ID and use an https base URL first."
                )
            )
        record = (
            self._voiceml_browser_origin(destination, lead_id, user)
            if destination
            else None
        )
        ticket = (
            self.env["voiceml.phone.call"]
            .sudo()
            ._issue(
                company,
                user,
                destination,
                caller_id,
                record,
                colleague,
                video=bool(video),
                extension=extension,
            )
        )
        if extension:
            return {
                "ticket": ticket,
                "to": extension.username,
                "extension_id": extension.id,
            }
        if colleague:
            return {
                "ticket": ticket,
                "to": colleague.name,
                "colleague_id": colleague.id,
                "video": bool(video),
            }
        return {"ticket": ticket, "to": destination}

    @api.model
    def action_browser_recording(self, call_sid):
        """Whether the browser leg ``call_sid`` is recorded, and may be."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(self.env.company) as sdk:
            item = Phone._for_control(self.env.company, user, call_sid, sdk)
            state = item._recording_state()
            if (
                state["policy"] == "always"
                and item.direction == "inbound"
                and not state["recording"]
                and not item._is_video()
            ):
                # every call answered in the browser is recorded, from now
                item._start_recording(sdk, call_sid, automatic=True)
                state = item._recording_state()
            Phone._link_queue_after_control(item)
            return state

    @api.model
    def action_browser_record(self, call_sid, start=True):
        """Start a recording of the browser leg ``call_sid``, or stop it."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(self.env.company) as sdk:
            item = Phone._for_control(self.env.company, user, call_sid, sdk)
            if start:
                item._start_recording(sdk, call_sid)
            else:
                item._stop_recording(sdk, call_sid)
            Phone._link_queue_after_control(item)
            return item._recording_state()

    @api.model
    def action_browser_hold(self, call_sid):
        """Put the other party of the browser leg ``call_sid`` on hold."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(self.env.company) as sdk:
            item = Phone._for_control(self.env.company, user, call_sid, sdk)
            result = item._hold(sdk)
            Phone._link_queue_after_control(item)
            return result

    @api.model
    def action_browser_messages(self, call_sid):
        """Let the browser leg ``call_sid`` exchange messages with a colleague's."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(self.env.company) as sdk:
            item = Phone._for_control(self.env.company, user, call_sid, sdk)
            item._open_messages(sdk)
        return True

    @api.model
    def action_browser_resume(self, session_id):
        """A ticket that brings the held party back to this browser."""
        user = self._voiceml_phone_user()
        item = self.env["voiceml.phone.call"].sudo()._held(user, session_id)
        return {"ticket": item._reissue()}

    @api.model
    def action_browser_transfer(
        self, number, call_sid=False, session_id=False, user_id=False
    ):
        """Send the other party, live or on hold, on; the browser leaves.

        To a colleague (``user_id``), who is rung like any call to them, or
        to a phone ``number``.
        """
        user = self._voiceml_phone_user()
        company = self.env.company
        colleague = self.env["res.users"]
        destination = False
        if user_id:
            colleague = user._voiceml_transfer_target(user_id, company)
        else:
            destination = self._voiceml_destination(number)
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(company) as sdk:
            item = (
                Phone._held(user, session_id)
                if session_id
                else Phone._for_control(company, user, call_sid, sdk)
            )
            item._transfer(sdk, destination, colleague)
            Phone._link_queue_after_control(item)
        return True

    @api.model
    def action_browser_join(self, call_sid, other_sid=False, session_id=False):
        """Transfer the call on hold to the call on screen ``call_sid``.

        The call on hold is the browser's other line (``other_sid``), or the
        user's hold queue (``session_id``). The browser leaves both; False
        when the caller could not follow, and stays on hold.
        """
        user = self._voiceml_phone_user()
        company = self.env.company
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(company) as sdk:
            consult = Phone._for_control(company, user, call_sid, sdk)
            held = (
                Phone._held(user, session_id)
                if session_id
                else Phone._for_control(company, user, other_sid, sdk)
            )
            if held == consult:
                raise UserError(self.env._("Choose the call to transfer to."))
            result = held._join(sdk, consult)
            Phone._link_queue_after_control(held)
            Phone._link_queue_after_control(consult)
            return result

    @api.model
    def _browser_conference(self, conference_id, active=True):
        user = self._voiceml_phone_user()
        return (
            self.env["voiceml.phone.conference"]
            .sudo()
            ._for_user(self.env.company, user, conference_id, active=active)
        )

    @api.model
    def action_browser_conference(self, call_sid):
        """Move the current party into a room and return a host rejoin ticket."""
        user = self._voiceml_phone_user()
        company = self.env.company
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(company) as sdk:
            item = Phone._for_control(company, user, call_sid, sdk)
            result = (
                self.env["voiceml.phone.conference"]
                .sudo()
                ._start(company, user, item, sdk)
            )
            Phone._link_queue_after_control(item)
            return result

    @api.model
    def action_browser_conference_state(self, conference_id):
        conference = self._browser_conference(conference_id, active=False)
        if conference.state == "done":
            return conference._data()
        with client.client(self.env.company) as sdk:
            return conference._refresh(sdk)

    @api.model
    def action_browser_conference_invite(
        self, conference_id, number=False, user_id=False
    ):
        user = self._voiceml_phone_user()
        conference = self._browser_conference(conference_id)
        colleague = self.env["res.users"]
        destination = False
        if user_id:
            colleague = user._voiceml_transfer_target(user_id, self.env.company)
        else:
            destination = self._voiceml_destination(number)
        with client.client(self.env.company) as sdk:
            return conference._invite(sdk, destination, colleague)

    @api.model
    def action_browser_conference_remove(self, conference_id, participant_id):
        conference = self._browser_conference(conference_id)
        if not isinstance(participant_id, int) or isinstance(participant_id, bool):
            raise UserError(self.env._("This participant is not in the conference."))
        with client.client(self.env.company) as sdk:
            return conference._remove(sdk, participant_id)

    @api.model
    def action_browser_conference_leave(self, conference_id):
        conference = self._browser_conference(conference_id)
        with client.client(self.env.company) as sdk:
            conference._leave(sdk)
        return True

    @api.model
    def _browser_conference_invitation(self, conference_id):
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        call = Phone.search(
            [
                (
                    "conference_id",
                    "=",
                    conference_id if isinstance(conference_id, int) else 0,
                ),
                ("company_id", "=", self.env.company.id),
                ("user_id", "=", user.id),
                ("conference_invite", "=", True),
                ("state", "=", "ticket"),
            ],
            limit=1,
        )
        if not call or not call._fresh() or call.conference_id.state != "active":
            if call:
                call._end()
                call.conference_id.participant_ids.filtered(
                    lambda participant: participant.phone_call_id == call
                ).write({"status": "completed"})
                call.conference_id._notify()
            raise UserError(self.env._("This conference invitation has expired."))
        return call

    @api.model
    def action_browser_conference_accept(self, conference_id):
        call = self._browser_conference_invitation(conference_id)
        return {
            "ticket": call.ticket,
            "remote": call.conference_id.user_id.name,
            "conference": call.conference_id._data(),
        }

    @api.model
    def action_browser_conference_decline(self, conference_id):
        call = self._browser_conference_invitation(conference_id)
        conference = call.conference_id
        call._end()
        conference.participant_ids.filtered(
            lambda participant: participant.phone_call_id == call
        ).write({"status": "completed"})
        conference._notify()
        return True

    @api.model
    def action_browser_queue_pick_up(self, entry_id):
        """Claim a waiting queue call for the current agent."""
        user = self._voiceml_phone_user()
        company = self.env.company
        if not company._voiceml_phone_ready():
            raise UserError(self.env._("The browser phone is not set up."))
        entry = self.env["voiceml.queue.call"].sudo()._for_update(company, entry_id)
        if not entry:
            raise UserError(self.env._("This call is no longer waiting."))
        return entry.queue_id._pickup(entry, user)

    @api.model
    def action_browser_queue_dequeue(self, entry_id):
        """Perform the provider dequeue after the pickup claim has committed."""
        user = self._voiceml_phone_user()
        company = self.env.company
        if not company._voiceml_phone_ready():
            raise UserError(self.env._("The browser phone is not set up."))
        entry = (
            self.env["voiceml.queue.call"]
            .sudo()
            .search(
                [
                    ("id", "=", entry_id if isinstance(entry_id, int) else 0),
                    ("company_id", "=", company.id),
                ],
                limit=1,
            )
        )
        if not entry:
            raise UserError(self.env._("This call is no longer waiting."))
        return entry.queue_id._dequeue(entry, user)

    @api.model
    def action_browser_park(self, call_sid, slot):
        """Park the other party of the browser leg ``call_sid`` in ``slot``."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        with client.client(self.env.company) as sdk:
            item = Phone._for_control(self.env.company, user, call_sid, sdk)
            result = item._park(sdk, slot)
            Phone._link_queue_after_control(item)
            return result

    @api.model
    def action_browser_pick_up(self, slot):
        """A ticket that brings the call parked in ``slot`` to this browser."""
        user = self._voiceml_phone_user()
        company = self.env.company
        if not company._voiceml_phone_ready():
            raise UserError(self.env._("The browser phone is not set up."))
        return self.env["voiceml.phone.call"].sudo()._pick_up(company, user, slot)

    @api.model
    def action_browser_pick_up_release(self, slot, ticket):
        """Give up this user's pickup of ``slot``: the browser call did not start."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        return Phone._release_pick_up(self.env.company, user, slot, ticket)

    @api.model
    def action_browser_hangup_held(self, session_id):
        """End the call on hold."""
        user = self._voiceml_phone_user()
        Phone = self.env["voiceml.phone.call"].sudo()
        item = Phone._held(user, session_id)
        with client.client(self.env.company) as sdk:
            item._hangup(sdk)
            Phone._link_queue_after_control(item)
        return True

    @api.model
    def _voiceml_click_to_call(self, number, record=None, origin=None):
        user = self.env.user
        company = self.env.company
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users can place calls."))
        destination = number and self._voiceml_origin_format(number, origin or record)
        if not destination or not E164.fullmatch(destination):
            raise UserError(self.env._("%s is not a valid phone number.", number))
        if not user.voiceml_phone:
            raise UserError(
                self.env._("Set your VoiceML phone in your preferences first.")
            )
        # the user's own caller ID counts only while validated and of this company
        caller_id = user.voiceml_caller_id_id.filtered(
            lambda item: item.state == "validated" and item.company_id == company
        ) or self.env["voiceml.caller.id"].search(
            [
                ("company_id", "=", company.id),
                ("state", "=", "validated"),
                ("is_default", "=", True),
            ],
            limit=1,
        )
        line = self.env["voiceml.number"].search(
            [("company_id", "=", company.id), ("ignored", "=", False)], limit=1
        )
        status_url = company._voiceml_signed_url("/voiceml/webhook/call-status")
        if not (caller_id and line and status_url):
            raise UserError(
                self.env._(
                    "Sync a number, choose a caller ID and use an https base URL first."
                )
            )
        if user.voiceml_screen:
            screen = company._voiceml_signed_url(f"/voiceml/webhook/screen/{user.id}")
            spoken = company._voiceml_spoken()
            twiml = response(
                E(
                    "Gather",
                    say(spoken, spoken._("Press 1 to place your call.")),
                    numDigits=1,
                    timeout=10,
                    action=screen,
                ),
                E("Hangup"),
            )
        else:
            twiml = self._voiceml_dial_twiml(caller_id.phone, destination)
        with client.client(company) as sdk:
            call = sdk.calls.create(
                CreateCallRequest(
                    To=user.voiceml_phone,
                    From=line.phone,
                    Twiml=twiml.decode(),
                    StatusCallback=status_url,
                    StatusCallbackMethod="POST",
                )
            )
        values = {"user_id": user.id}
        if record:
            values.update(
                record_model_id=self.env["ir.model"]._get_id(record._name),
                record_res_id=record.id,
            )
        values = self._voiceml_contact_origin(values)
        self.sudo()._voiceml_log(
            company, call.sid, "outbound", caller_id.phone, destination, **values
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": self.env._("Calling you on %s.", user.voiceml_phone),
                "type": "info",
            },
        }

    @api.model
    def _voiceml_dial_twiml(self, caller_id, destination):
        return response(E("Dial", E("Number", destination), callerId=caller_id))
