import hashlib
import logging
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime

import voiceml
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..tools import client
from .voiceml_call import STATUS_RANK
from .voiceml_number import E164

_logger = logging.getLogger(__name__)
RETRY_AFTER = timedelta(minutes=2)
RETRY_MAXIMUM = timedelta(minutes=60)
RETRY_WINDOW = timedelta(days=2)
# how many calls one user may have waiting for the provider's confirmation
MAX_PENDING = 20
ORIGIN_TIME_TOLERANCE = timedelta(minutes=2)


class VoiceMLBrowserCall(models.Model):
    """Pending outbound calls. Only confirmed provider calls enter the call log."""

    _name = "voiceml.browser.call"
    _description = "Pending Browser Call"

    sid = fields.Char(required=True, index=True)
    company_id = fields.Many2one("res.company", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    address = fields.Char(required=True)
    presented_caller_id = fields.Char()
    destination = fields.Char(required=True)
    lead_id = fields.Integer()
    next_check = fields.Datetime(required=True, default=fields.Datetime.now, index=True)
    tries = fields.Integer(
        default=0, help="Lookups the provider answered with: not found."
    )

    _sid_uniq = models.Constraint("UNIQUE (sid)", "A browser call is tracked once.")

    @api.model
    def _cron_reconcile(self, limit=50):
        now = fields.Datetime.now()
        candidates = self.sudo().search(
            [("next_check", "<=", now)], order="next_check, id", limit=limit
        )
        locked = candidates.try_lock_for_update()
        expired = locked.filtered(lambda item: item.create_date < now - RETRY_WINDOW)
        expired.unlink()
        # one provider client per company and run
        for company, items in (locked - expired).grouped("company_id").items():
            try:
                with client.client(company) as sdk:
                    for item in items:
                        item._check(sdk, now)
            except UserError as exc:  # one company's settings must not stop the rest
                items.next_check = now + RETRY_AFTER
                _logger.warning(
                    "Browser calls of %s not checked: %s", company.name, exc
                )

    def _check(self, sdk, now):
        """Look the call up; an unknown one is asked for less and less often."""
        self.ensure_one()
        self.next_check = now + RETRY_AFTER
        try:
            remote = sdk.calls.get(self.sid)
        except voiceml.NotFoundError:
            # 2, 4, 8 ... minutes, an hour at most: a made-up call costs little
            wait = min(RETRY_AFTER * 2 ** min(self.tries, 10), RETRY_MAXIMUM)
            self.write({"tries": self.tries + 1, "next_check": now + wait})
            return
        except (voiceml.VoiceMLError, ValueError) as exc:
            _logger.warning("Browser call %s lookup failed: %s", self.sid, exc)
            return
        self._reconcile(remote)

    def _reconcile(self, remote):
        self.ensure_one()
        if (
            remote.sid != self.sid
            or remote.account_sid != self.company_id.voiceml_account_sid
            or remote.direction != "outbound-dial"
            or remote.to != self.destination
            or not self._matches_origin(remote)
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

    def _matches_origin(self, remote):
        origin = (remote.from_ or "").removeprefix("sip:")
        if origin == self.address:
            return True
        if not self.presented_caller_id or origin != self.presented_caller_id:
            return False
        # The provider records the credential list's caller ID for PSTN calls.
        # A number may be shared by extensions; accept it only on a fresh call
        # with the exact derived SID, account and destination checked above.
        try:
            started = parsedate_to_datetime(remote.date_created or "")
        except (ValueError, TypeError):
            return False
        if started.tzinfo is None:
            return False
        started_utc = started.astimezone(timezone.utc).replace(tzinfo=None)
        return abs(self.create_date - started_utc) <= ORIGIN_TIME_TOLERANCE

    @api.model
    def _enqueue(self, company, user, call_id, credential, destination, lead_id):
        sid = (
            "CA"
            + hashlib.sha256(f"opensips-call-record:{call_id}".encode()).hexdigest()[
                :32
            ]
        )
        if self.search_count([("sid", "=", sid)], limit=1):
            return
        pending = self.search_count([("user_id", "=", user.id)], limit=MAX_PENDING)
        if pending >= MAX_PENDING:
            raise UserError(
                self.env._(
                    "Too many of your browser calls are waiting to be confirmed. "
                    "Try again in a few minutes."
                )
            )
        address = f"{credential.username}@{credential.domain_id.domain_name}"
        caller_id = (credential.credential_list_id.friendly_name or "").strip()
        try:
            with self.env.cr.savepoint():
                self.create(
                    {
                        "sid": sid,
                        "company_id": company.id,
                        "user_id": user.id,
                        "address": address,
                        "presented_caller_id": caller_id
                        if E164.fullmatch(caller_id)
                        else False,
                        "destination": destination,
                        "lead_id": lead_id,
                    }
                )
        except UniqueViolation:
            return
        self.env.ref("voiceml_connector.cron_reconcile_browser_calls")._trigger()
