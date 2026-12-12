import hashlib
import logging
from datetime import timedelta

import voiceml
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import client
from .voiceml_call import STATUS_RANK

_logger = logging.getLogger(__name__)
RETRY_AFTER = timedelta(minutes=2)
RETRY_WINDOW = timedelta(days=2)


class VoiceMLBrowserCall(models.Model):
    """Pending outbound calls. Only confirmed provider calls enter the call log."""

    _name = "voiceml.browser.call"
    _description = "Pending Browser Call"

    sid = fields.Char(required=True, index=True)
    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    address = fields.Char(required=True)
    destination = fields.Char(required=True)
    lead_id = fields.Integer()
    next_check = fields.Datetime(required=True, default=fields.Datetime.now, index=True)

    _sid_uniq = models.Constraint("UNIQUE (sid)", "A browser call is tracked once.")

    @api.model
    def _cron_reconcile(self, limit=50):
        now = fields.Datetime.now()
        candidates = self.sudo().search(
            [("next_check", "<=", now)], order="next_check, id", limit=limit
        )
        for item in candidates.try_lock_for_update():
            if item.create_date < now - RETRY_WINDOW:
                item.unlink()
                continue
            item.next_check = now + RETRY_AFTER
            try:
                with client.client(item.company_id) as sdk:
                    remote = sdk.calls.get(item.sid)
            except UserError as exc:
                if not isinstance(exc.__cause__, voiceml.NotFoundError):
                    _logger.warning("Browser call %s lookup failed: %s", item.sid, exc)
                continue
            item._reconcile(remote)

    def _reconcile(self, remote):
        self.ensure_one()
        if (
            remote.sid != self.sid
            or remote.account_sid != self.company_id.voiceml_account_sid
            or remote.direction != "outbound-dial"
            or (remote.from_ or "").removeprefix("sip:") != self.address
            or remote.to != self.destination
        ):
            _logger.warning(
                "Browser call %s did not match its provider record", self.sid
            )
            self.unlink()
            return
        if STATUS_RANK.get(remote.status) != 4:
            return
        calls = self.env["voiceml.call"].with_company(self.company_id)
        record = calls._voiceml_browser_origin(
            self.destination, self.lead_id, user=self.user_id
        )
        values = {"user_id": self.user_id.id}
        if record:
            values.update(
                record_model_id=self.env["ir.model"]._get_id(record._name),
                record_res_id=record.id,
            )
        call = calls._voiceml_log(
            self.company_id,
            self.sid,
            "outbound",
            remote.from_,
            remote.to,
            **values,
        )
        call._voiceml_status(
            {"CallStatus": remote.status, "CallDuration": str(remote.duration or 0)}
        )
        self.unlink()

    @api.model
    def _enqueue(self, company, user, call_id, address, destination, lead_id):
        sid = (
            "CA"
            + hashlib.sha256(f"opensips-call-record:{call_id}".encode()).hexdigest()[
                :32
            ]
        )
        if self.search_count([("sid", "=", sid)], limit=1):
            return
        try:
            with self.env.cr.savepoint():
                self.create(
                    {
                        "sid": sid,
                        "company_id": company.id,
                        "user_id": user.id,
                        "address": address,
                        "destination": destination,
                        "lead_id": lead_id,
                    }
                )
        except UniqueViolation:
            return
        self.env.ref("voiceml_connector.cron_reconcile_browser_calls")._trigger()
