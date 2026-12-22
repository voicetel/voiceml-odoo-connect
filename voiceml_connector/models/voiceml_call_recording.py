"""Recordings made from the browser phone: one row per start and stop."""

import base64
import logging
import re

import voiceml
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import mute_logger

from ..tools import audio as audio_tools
from ..tools import client
from .voiceml_call import MAX_AUDIO_TRIES

_logger = logging.getLogger(__name__)
RECORDING = re.compile(r"^RE[0-9A-Za-z]{32}$")
DURATION = re.compile(r"[0-9]{1,6}")
STATUSES = [
    ("in-progress", "Recording"),
    ("stopped", "Stopped"),
    ("completed", "Completed"),
    ("absent", "Absent"),
    ("failed", "Failed"),
]


class VoiceMLCallRecording(models.Model):
    """A recording of a call made from the browser phone.

    The user's button starts one and stops it, and a company that records
    every browser call starts one when the call is answered; a call keeps
    every one, each downloaded into its own attachment.
    """

    _name = "voiceml.call.recording"
    _description = "Call Recording"
    _order = "id"

    call_id = fields.Many2one(
        "voiceml.call", required=True, ondelete="cascade", index=True, readonly=True
    )
    company_id = fields.Many2one(related="call_id.company_id", store=True)
    sid = fields.Char("SID", required=True, readonly=True)
    # the leg the provider records: the user's browser leg
    leg_sid = fields.Char("Recorded Leg", readonly=True)
    session_id = fields.Many2one(
        "voiceml.phone.call", readonly=True, ondelete="set null"
    )
    user_id = fields.Many2one("res.users", "Started By", readonly=True)
    automatic = fields.Boolean(
        readonly=True, help="Started by the company's policy, not by the user."
    )
    status = fields.Selection(STATUSES, default="in-progress", readonly=True)
    duration = fields.Integer(readonly=True)
    attachment_id = fields.Many2one("ir.attachment", "Audio", readonly=True)
    skipped = fields.Boolean(readonly=True, help="Download failed or too large.")
    tries = fields.Integer(readonly=True, default=0)

    _sid_uniq = models.Constraint("UNIQUE (sid)", "A recording is stored once.")

    @api.model
    def _voiceml_note(self, call, sid, leg, user=None, automatic=False, session=None):
        """The row of recording ``sid`` of ``call``, made the first time."""
        found = self.search([("sid", "=", sid)], limit=1)
        if found or not RECORDING.fullmatch(sid or ""):
            return found
        if session is None:
            session = self.env["voiceml.phone.call"]._for_browser(call.company_id, leg)
        try:
            with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                return self.create(
                    {
                        "call_id": call.id,
                        "sid": sid,
                        "leg_sid": leg,
                        "session_id": session.id,
                        "user_id": user.id if user else False,
                        "automatic": automatic,
                    }
                )
        except UniqueViolation:  # the provider's callback came first
            return self.search([("sid", "=", sid)], limit=1)

    def _voiceml_report(self, params):
        """The provider's word on the recording: its status and duration."""
        self.ensure_one()
        status = params.get("RecordingStatus")
        if status not in dict(STATUSES):
            return
        self.lock_for_update()
        self.invalidate_recordset(["status", "duration"])
        duration = params.get("RecordingDuration", "")
        if self.status in ("completed", "absent", "failed"):
            if (
                status == self.status == "completed"
                and not self.duration
                and DURATION.fullmatch(duration)
            ):
                self.duration = int(duration)
            return
        if self.status == "stopped" and status == "in-progress":
            return
        values = {"status": status}
        if DURATION.fullmatch(duration):
            values["duration"] = int(duration)
        self.write(values)
        if status == "completed":
            self.env.ref("voiceml_connector.cron_fetch_audio").sudo()._trigger()

    @api.model
    def _cron_fetch(self, limit=20):
        """Download the completed recordings not stored yet. Returns how many."""
        items = self.search(
            [
                ("status", "=", "completed"),
                ("attachment_id", "=", False),
                ("skipped", "=", False),
            ],
            order="tries, id",
            limit=limit,
        )
        maximum = self.env["voiceml.call"]._voiceml_max_recording_bytes()
        stored = 0
        for company, company_items in items.grouped("company_id").items():
            try:
                with client.client(company) as sdk:
                    for item in company_items:
                        stored += item._voiceml_fetch_safely(sdk, maximum)
            except UserError as exc:  # one company's settings must not stop the rest
                _logger.warning("Recordings of %s not fetched: %s", company.name, exc)
        return stored

    def _voiceml_fetch_safely(self, sdk, maximum):
        try:
            with self.env.cr.savepoint():
                return self._voiceml_fetch(sdk, maximum)
        except Exception:
            _logger.exception("Recording %s not stored", self.sid)
            self._voiceml_failed()
            return 0

    def _voiceml_failed(self, give_up=False):
        tries = self.tries + 1
        self.write({"tries": tries, "skipped": give_up or tries >= MAX_AUDIO_TRIES})

    def _voiceml_fetch(self, sdk, maximum):
        self.ensure_one()
        try:
            content = audio_tools.fetch(sdk, self.sid, maximum)
        except voiceml.VoiceMLError as exc:
            _logger.warning("Recording %s not downloaded: %s", self.sid, exc)
            self._voiceml_failed(
                give_up=isinstance(exc, (voiceml.GoneError, voiceml.NotFoundError))
            )
            return 0
        if content is None:
            _logger.warning("Recording %s skipped: exceeds %d bytes", self.sid, maximum)
            self.skipped = True
            return 0
        self.attachment_id = self.env["ir.attachment"].create(
            {
                "name": f"recording-{self.call_id.sid}-{self.sid}.wav",
                "datas": base64.b64encode(content),
                "mimetype": "audio/wav",
                "res_model": "voiceml.call",
                "res_id": self.call_id.id,
            }
        )
        return 1
