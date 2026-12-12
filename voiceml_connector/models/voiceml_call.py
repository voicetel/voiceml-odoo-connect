import base64
import logging
import re
from datetime import timedelta

import voiceml
from voiceml.models import CreateCallRequest, UpdateCallRequest

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from ..tools import client
from ..tools.markup import E, response
from .voiceml_number import E164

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
    "error",
)
MACHINE_ANSWERS = ("machine", "fax")  # Twilio AnsweredBy values that are not a person
MAX_RECORDING_BYTES = 50 * 1024 * 1024


class VoiceMLCall(models.Model):
    _name = "voiceml.call"
    _description = "VoiceML Call"
    _order = "id desc"
    _rec_name = "sid"

    sid = fields.Char("Call SID", required=True, readonly=True, index=True)
    parent_sid = fields.Char("Parent SID", readonly=True, index="btree_not_null")
    company_id = fields.Many2one("res.company", required=True, readonly=True)
    direction = fields.Selection(
        [("inbound", "Inbound"), ("outbound", "Outbound")], required=True, readonly=True
    )
    from_number = fields.Char("From", readonly=True)
    to_number = fields.Char("To", readonly=True)
    partner_id = fields.Many2one("res.partner", readonly=True, index="btree_not_null")
    user_id = fields.Many2one("res.users", readonly=True, index="btree_not_null")
    status = fields.Selection(STATUSES, default="queued", required=True, readonly=True)
    date_end = fields.Datetime("Ended", readonly=True)
    duration = fields.Integer(readonly=True, help="Seconds.")
    price = fields.Float(readonly=True, digits=(12, 5))
    price_unit = fields.Char(readonly=True)
    price_done = fields.Boolean(readonly=True)
    recording_sid = fields.Char(readonly=True)
    recording_id = fields.Many2one("ir.attachment", readonly=True)
    voicemail_sid = fields.Char(readonly=True)
    voicemail_id = fields.Many2one("ir.attachment", readonly=True)
    audio_skipped = fields.Boolean(readonly=True, help="Download failed or too large.")
    audio_tries = fields.Integer(readonly=True)
    agent_id = fields.Many2one("voiceml.agent", readonly=True, index="btree_not_null")
    handoff_target_id = fields.Many2one("res.users", readonly=True)
    agent_outcome = fields.Selection([(o, o) for o in OUTCOMES], readonly=True)
    transcript = fields.Text(readonly=True)
    summary = fields.Text(readonly=True)
    record_model_id = fields.Many2one("ir.model", "Record Type", readonly=True)
    record_res_id = fields.Integer("Record ID", readonly=True)
    voicemail_transcript = fields.Text(readonly=True)

    _sid_uniq = models.Constraint("UNIQUE (sid)", "A call is logged once.")

    @api.model
    def _voiceml_partner(self, number):
        if not number or not E164.match(number):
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
        if self.record_model_id:
            return self.env[number.target_model_id.model]
        partner = self.partner_id
        if not partner and self.from_number:  # an unknown caller becomes a contact
            partner = (
                self.env["res.partner"]
                .sudo()
                .create({"name": self.from_number, "phone": self.from_number})
            )
            self.sudo().partner_id = partner
        who = (partner.name or self.from_number or self.to_number or "?").strip()
        if sudo:
            record = number._voiceml_make_record(
                self.company_id, partner, self.env._("Call from %s", who)
            )
        else:
            model, values = number._voiceml_record_values(
                self.company_id, partner, self.env._("Call from %s", who)
            )
            record = model.create(values)
        self.sudo().write(
            {"record_model_id": number.target_model_id.id, "record_res_id": record.id}
        )
        return record

    @api.model
    def _voiceml_log(
        self, company, sid, direction, from_number, to_number, *, call=None, **values
    ):
        """Create the call once; ``call`` is a lookup the caller already made."""
        if not CALL_SID.match(sid or ""):
            return self.browse()
        if call is None:
            call = self.search([("sid", "=", sid)], limit=1)
        if call:
            return call
        other = from_number if direction == "inbound" else to_number
        return self.create(
            {
                "sid": sid,
                "company_id": company.id,
                "direction": direction,
                "from_number": from_number if E164.match(from_number or "") else False,
                "to_number": to_number if E164.match(to_number or "") else False,
                "partner_id": self._voiceml_partner(other).id,
                **values,
            }
        )

    def _voiceml_status(self, params):
        self.ensure_one()
        status = params.get("CallStatus")
        if self.agent_id and params.get("AnsweredBy", "").startswith(MACHINE_ANSWERS):
            self._voiceml_machine_answer()
        if STATUS_RANK.get(status, -1) <= STATUS_RANK[self.status]:
            return
        values = {"status": status}
        if STATUS_RANK[status] == 4:
            duration = params.get("CallDuration", "")
            values.update(
                date_end=fields.Datetime.now(),
                duration=int(duration)
                if duration.isdigit() and len(duration) < 7
                else 0,
            )
        self.write(values)
        if STATUS_RANK[status] == 4:
            self._voiceml_post_summary()

    def _voiceml_machine_answer(self):
        if self.agent_outcome:
            return
        self.agent_outcome = "machine"
        _logger.info("Machine answered agent call %s; hanging up", self.sid)
        try:
            with client.client(self.company_id) as sdk:
                sdk.calls.update(self.sid, UpdateCallRequest(status="completed"))
        except UserError as exc:
            _logger.error("Could not hang up %s: %s", self.sid, exc)

    def _voiceml_post_summary(self):
        if not self.partner_id:
            return
        # the webhook user may not write partners; this posts a plain log note
        self.partner_id.sudo()._message_log(body=self._voiceml_summary_body())

    def _voiceml_summary_body(self):
        return self.env._(
            "%(direction)s call %(status)s, %(duration)s s%(user)s.",
            direction=dict(self._fields["direction"].selection)[self.direction],
            status=dict(STATUSES)[self.status].lower(),
            duration=self.duration,
            user=f" ({self.user_id.name})" if self.user_id else "",
        )

    def _voiceml_notify_missed(self, user):
        """Tell the user they missed this call; the webhook user may not notify."""
        if not user:
            return
        caller = self.partner_id.name or self.from_number or "?"
        self.env["mail.thread"].sudo().message_notify(
            partner_ids=user.sudo().partner_id.ids,
            subject=self.env._("Missed call"),
            body=self.env._("Missed call from %s.", caller),
        )

    def _voiceml_transcribe(self, text):
        """Store a completed voicemail transcription; the first one wins."""
        self.ensure_one()
        if not self.voicemail_transcript:
            self.write({"voicemail_transcript": text[:200000]})

    def _voiceml_store_audio(self, kind, recording_sid):
        if not RECORDING_SID.match(recording_sid or "") or self[f"{kind}_sid"]:
            return
        self.write({f"{kind}_sid": recording_sid})
        self.env.ref("voiceml_connector.cron_fetch_audio").sudo()._trigger()
        targets = (
            self._voiceml_voicemail_targets()
            if kind == "voicemail"
            else self.env["res.users"]
        )
        if targets:
            # the webhook user may not notify; this tells the user and nothing else
            self.env["mail.thread"].sudo().message_notify(
                partner_ids=targets.sudo().mapped("partner_id").ids,
                subject=self.env._("New voicemail"),
                body=self.env._(
                    "New voicemail from %s.",
                    self.partner_id.name or self.from_number or "?",
                ),
            )

    def _voiceml_voicemail_targets(self):
        """Who to tell about a voicemail: the call's user, or a ring group."""
        self.ensure_one()
        if self.user_id or self.handoff_target_id:
            return self.user_id or self.handoff_target_id
        number = self._voiceml_number()
        return number.sudo().ring_user_ids if number else self.env["res.users"]

    @api.model
    def _cron_fetch_audio(self, limit=20):
        calls = self.search(
            [
                ("audio_skipped", "=", False),
                "|",
                "&",
                ("recording_sid", "!=", False),
                ("recording_id", "=", False),
                "&",
                ("voicemail_sid", "!=", False),
                ("voicemail_id", "=", False),
            ],
            order="audio_tries, id desc",
            limit=limit,
        )
        maximum = int(
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("voiceml_connector.max_recording_bytes", MAX_RECORDING_BYTES)
        )
        for company, company_calls in calls.grouped("company_id").items():
            try:
                with client.client(company) as sdk:
                    for call in company_calls:
                        call._voiceml_fetch(sdk, maximum)
            except UserError as exc:  # one company's settings must not stop the rest
                _logger.warning("Audio of %s not fetched: %s", company.name, exc)

    def _voiceml_fetch(self, sdk, maximum):
        for kind in ("recording", "voicemail"):
            sid = self[f"{kind}_sid"]
            if not sid or self[f"{kind}_id"]:
                continue
            try:
                audio = sdk.recordings.get_audio(sid)
            except voiceml.VoiceMLError as exc:
                _logger.warning(
                    "Recording %s of %s not downloaded: %s", sid, self.sid, exc
                )
                gone = isinstance(exc, (voiceml.GoneError, voiceml.NotFoundError))
                self.audio_tries += 1
                self.audio_skipped = gone or self.audio_tries >= 5
                continue
            if len(audio.content) > maximum:
                _logger.warning(
                    "Recording %s of %s skipped: %d bytes",
                    sid,
                    self.sid,
                    len(audio.content),
                )
                self.audio_skipped = True
                continue
            self[f"{kind}_id"] = self.env["ir.attachment"].create(
                {
                    "name": f"{kind}-{self.sid}.wav",
                    "datas": base64.b64encode(audio.content),
                    "mimetype": "audio/wav",
                    "res_model": self._name,
                    "res_id": self.id,
                }
            )

    def action_listen(self):
        self.ensure_one()
        kind = (
            "recording" if self.recording_sid and not self.recording_id else "voicemail"
        )
        return {"type": "ir.actions.act_url", "url": f"/voiceml/audio/{self.id}/{kind}"}

    def action_create_record(self):
        """Create a record of the call's number target and link it to the call."""
        self.ensure_one()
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
        self.env[model].browse(self.record_res_id).check_access("read")
        return {
            "type": "ir.actions.act_window",
            "res_model": model,
            "res_id": self.record_res_id,
            "view_mode": "form",
        }

    @api.model
    def _cron_fetch_prices(self, batch=50):
        since = fields.Datetime.now() - timedelta(days=7)
        for company in self.env["res.company"].search(
            [("voiceml_fetch_prices", "=", True)]
        ):
            calls = self.search(
                [
                    ("company_id", "=", company.id),
                    ("price_done", "=", False),
                    ("date_end", ">=", since),
                    ("status", "=", "completed"),
                ],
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

    def _voiceml_price(self, sdk):
        try:
            remote = sdk.calls.get(self.sid)
            amount = abs(float(remote.price))
        except voiceml.NotFoundError:
            self.price_done = True  # the provider no longer has the call
            return
        except (voiceml.VoiceMLError, TypeError, ValueError):
            return  # not priced yet, or a failure the next run retries
        unit = (remote.price_unit or "")[:3]
        self.write({"price": amount, "price_unit": unit, "price_done": True})

    @api.model
    def action_click_to_call(self, number):
        return self._voiceml_click_to_call(number)

    @api.model
    def _voiceml_browser_origin(self, number, lead_id, user):
        """Optional business record related to an outgoing browser call."""
        return None

    @api.model
    def action_track_browser_call(self, call_id, number, lead_id=False):
        company = self.env.company
        user = self.env.user
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users can track browser calls."))
        if (
            company.sudo().voiceml_provider != "voiceml"
            or not isinstance(call_id, str)
            or not re.fullmatch(r"[!-~]{1,255}", call_id)
            or not isinstance(number, str)
            or not E164.fullmatch(number)
        ):
            return False
        config = self.env["res.users"].voiceml_webphone()
        if not config:
            return False
        record = self._voiceml_browser_origin(number, lead_id, user)
        self.env["voiceml.browser.call"].sudo()._enqueue(
            company,
            user,
            call_id,
            f"{config['username']}@{config['domain']}",
            number,
            record.id if record else False,
        )
        return True

    @api.model
    def _voiceml_click_to_call(self, number, record=None):
        user = self.env.user
        company = self.env.company
        if not user.has_group("voiceml_connector.group_voiceml_user"):
            raise AccessError(self.env._("Only VoiceML users can place calls."))
        destination = number and self._phone_format(number=number)
        if not destination or not E164.match(destination):
            raise UserError(self.env._("%s is not a valid phone number.", number))
        if not user.voiceml_phone:
            raise UserError(
                self.env._("Set your VoiceML phone in your preferences first.")
            )
        caller_id = user.voiceml_caller_id_id or self.env["voiceml.caller.id"].search(
            [("company_id", "=", company.id), ("is_default", "=", True)], limit=1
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
            twiml = response(
                E(
                    "Gather",
                    E("Say", self.env._("Press 1 to place your call.")),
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
