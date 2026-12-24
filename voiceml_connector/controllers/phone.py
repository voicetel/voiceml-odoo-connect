import hmac
import logging
import re

from psycopg2.errors import LockNotAvailable

from odoo import http
from odoo.http import request
from odoo.tools import SQL

from ..models.voiceml_call import CALL_SID, STATUS_RANK
from ..models.voiceml_number import E164
from ..models.voiceml_queue_call import LOCK_WAIT
from ..tools import client
from ..tools.markup import E, response
from ..tools.spoken import say
from .main import VoiceMLWebhooks, hangup, recording_callback, webhook

# the mark on a transfer target (``voiceml.phone.call._transfer_token``)
TOKEN = re.compile(r"^[0-9a-f]{64}$")

_logger = logging.getLogger(__name__)

# why a party left a queue: Odoo moved it on itself, with a call update
MOVED_ON = ("redirected", "redirected-from-bridged")


def _waited_less(waited, seconds):
    """Whether the queue's ``QueueTime`` (seconds, as sent) is under ``seconds``."""
    return waited.isascii() and waited.isdigit() and int(waited) < seconds


def _taken_back(item, params):
    """Whether the party waiting in a queue was just resumed or picked up.

    Its ticket was redeemed moments ago (still within its life), on a new
    browser leg (a first call's leg is its parent), for the party that is
    asking: that leg is about to take it from the queue.
    """
    return bool(
        item
        and item.state == "active"
        and item.other_sid == params.get("CallSid")
        and item.browser_sid
        and item.browser_sid != item.parent_sid
        and item._fresh()
    )


def browser_app_response(env, company, params):
    """The TwiML answer for a browser call's Voice URL.

    Shared by this controller and the optional Twilio add-on's legacy route,
    so neither has to invoke the other controller with a foreign ``self``.

    Only the ticket is trusted. It names the user, the caller ID and the
    number, or the call on hold to bring back; the browser's own parameters,
    destination included, are not.
    """
    sid = params.get("CallSid", "")
    item = (
        env["voiceml.phone.call"].sudo()._for_ticket(company, params.get("Ticket", ""))
    )
    document = item and item._use(env, sid, params.get("From"))
    if not document:
        _logger.warning("Browser call %s refused", sid)
        return hangup(env)
    return document


class VoiceMLPhone(http.Controller):
    """The requests of browser calls: dialing, progress, and the hold queue."""

    @webhook("/voiceml/webhook/phone/app")
    def app(self, env, company, params):
        """The TwiML App's Voice URL: a browser leg asks what to do."""
        return browser_app_response(env, company, params)

    def _app(self, env, company, params):
        """Compatibility alias for callers of the former private method."""
        return browser_app_response(env, company, params)

    @webhook("/voiceml/webhook/phone/status")
    def status(self, env, company, params):
        """Call progress events of the leg an outbound browser call dialed."""
        item = (
            env["voiceml.phone.call"]
            .sudo()
            ._for_parent(company, params.get("ParentCallSid", ""))
        )
        sid, state = params.get("CallSid", ""), params.get("CallStatus")
        if not item or state not in STATUS_RANK or not CALL_SID.fullmatch(sid):
            return None
        if item.direction == "internal":
            # the leg that answered is the other party; the call is in progress.
            # The dial action ends it: a leg that lost the race says nothing.
            if state == "in-progress" and not item.other_sid:
                item.other_sid = sid
                item._call_log()._voiceml_status(params)
            return None
        if not item.other_sid:
            item.other_sid = sid
        elif item.other_sid != sid:
            return None
        # the leg is logged to its end, whether it was held or transferred
        if not item.logged:
            item._log(env, sid, params)._voiceml_status(params)
        if STATUS_RANK[state] == 4:
            item.logged = True
            if item.conference_id and not item.conference_invite:
                item.conference_id.participant_ids.filtered(
                    lambda participant: participant.call_sid == sid
                ).write({"status": "completed"})
                item.conference_id._notify()
            else:
                item._end()

    @webhook("/voiceml/webhook/phone/dial")
    def dial(self, env, company, params):
        """The <Dial> action of a browser leg: the browser leg ends here.

        The other party may have been put on hold or transferred, which also
        ends the dial; it is left alone.
        """
        item = (
            env["voiceml.phone.call"]
            .sudo()
            ._for_browser(company, params.get("CallSid", ""))
        )
        state = params.get("DialCallStatus")
        # A hold, a transfer or a join being made holds the row: then this is
        # its doing. Wait for it a little; once it committed, the row it
        # changed fails this transaction and Odoo runs the request again, which
        # finds the row done. This answer is run on the browser leg: an error
        # would be played to the user as an application error.
        if item and item.state == "active" and state in STATUS_RANK:
            if not self._wait_for_row(env, item):
                _logger.info("Browser call %s was busy at its dial action", item.id)
                return response()
            item.invalidate_recordset()
        if item and item.state == "active" and state in STATUS_RANK:
            if item.direction == "internal":
                if not item.logged:
                    call = item._call_log()
                    if call:
                        call._voiceml_status(
                            {
                                "CallStatus": state,
                                "CallDuration": params.get("DialCallDuration", ""),
                            }
                        )
                    item.logged = True
            # the provider's last word on the dialed leg, should an event have
            # gone missing; a leg that was brought back from hold is not it
            sid = item.other_sid or params.get("DialCallSid", "")
            if (
                item.direction != "internal"
                and item.parent_sid
                and item.browser_sid == item.parent_sid
                and not item.logged
                and CALL_SID.fullmatch(sid)
            ):
                item._log(
                    env, sid, {"From": item.caller_id, "To": item.destination}
                )._voiceml_status(
                    {
                        "CallStatus": state,
                        "CallDuration": params.get("DialCallDuration", ""),
                    }
                )
                item.logged = True
            if item.conference_id and not item.conference_invite:
                conference = item.conference_id
                host = conference.participant_ids.filtered("is_host")[:1]
                if host.joined:
                    # The host's endConferenceOnExit ends the room for everyone.
                    conference._finish()
                else:
                    # a host leg that never joined ends nothing at the provider:
                    # the others would stay in a room nobody ends
                    with client.client(company) as sdk:
                        conference._leave(sdk)
            else:
                item._end()
                if item.conference_id:
                    item.conference_id.participant_ids.filtered(
                        lambda participant: participant.phone_call_id == item
                    ).write({"status": "completed"})
                    item.conference_id._notify()
        return response()

    def _wait_for_row(self, env, item):
        """Lock ``item``, waiting up to LOCK_WAIT for whoever holds it."""
        cr = env.cr
        try:
            with cr.savepoint():
                cr.execute(SQL("SET LOCAL lock_timeout = %s", LOCK_WAIT))
                cr.execute(
                    SQL(
                        "SELECT id FROM %s WHERE id = %s FOR UPDATE",
                        SQL.identifier(item._table),
                        item.id,
                    )
                )
                cr.execute(SQL("SET LOCAL lock_timeout = DEFAULT"))
        except LockNotAvailable:
            return False
        return True

    @webhook("/voiceml/webhook/phone/message/<int:session_id>")
    def message(self, env, company, params, session_id):
        """A message a browser leg's SDK sent, for the colleague's browser."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        if (
            item
            and item.state == "active"
            and item.messages_sid
            and item.messages_sid == item.browser_sid == params.get("CallSid")
            and item._colleague()
        ):
            item._relay_message(params)

    @webhook("/voiceml/webhook/phone/hold/<int:session_id>")
    def hold(self, env, company, params, session_id):
        """The hold queue's wait URL, asked again and again while the party waits."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        waited = params.get("QueueTime", "")
        if _taken_back(item, params):
            # resumed: the party waits for the new browser leg, on its way
            return response(E("Pause", length=2))
        if (
            not item
            or item.other_sid != params.get("CallSid")
            or item.state == "done"
            or (item.state == "held" and not item._holding())
            # the hold is written just before the provider is asked to make
            # it, so its first request may come before the hold is committed
            or (item.state != "held" and not _waited_less(waited, 30))
        ):
            return response(E("Leave"))
        return response(say(env, env._("Please hold.")), E("Pause", length=20))

    @webhook("/voiceml/webhook/phone/held/<int:session_id>")
    def held(self, env, company, params, session_id):
        """The hold queue's action: the party left the queue."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        if not item or item.other_sid != params.get("CallSid"):
            return hangup(env)
        result = params.get("QueueResult")
        if result in MOVED_ON:
            # what moved the party has set the state: held again, parked, over
            return response()
        if result == "bridged":
            # The word on a hold that was resumed, which can come once the call
            # is held again. The browser leg's own <Dial> action ends the row.
            return hangup(env)
        if result == "leave" and _taken_back(item, params):
            # taken back meanwhile: the browser leg's own <Dial> action ends it
            return hangup(env)
        was_held = item.state == "held"
        item._end()
        if result == "leave" and was_held and item.direction == "inbound":
            # nobody came back: the caller may leave the user a message
            return VoiceMLWebhooks()._voicemail(env, company, item.user_id.sudo())
        if result == "leave" and was_held:
            return hangup(env, env._("The call has ended. Goodbye."))
        return hangup(env)

    @webhook("/voiceml/webhook/phone/park/<int:session_id>")
    def park(self, env, company, params, session_id):
        """A parking slot's wait URL, asked again and again while the party waits."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        waited = params.get("QueueTime", "")
        if _taken_back(item, params):
            # picked up: the party waits for the taker's browser leg
            return response(E("Pause", length=2))
        if (
            not item
            or item.other_sid != params.get("CallSid")
            or item.state == "done"
            or (item.state == "parked" and not item._parking())
            # the parking is written just before the provider is asked to make it
            or (item.state != "parked" and not _waited_less(waited, 30))
        ):
            return response(E("Leave"))
        return response(say(env, env._("Please hold.")), E("Pause", length=20))

    @webhook("/voiceml/webhook/phone/unparked/<int:session_id>")
    def unparked(self, env, company, params, session_id):
        """The parking slot's action: the party left it.

        Nobody picked it up in time: it rings the user who parked it, as any
        call to them, their voicemail included.
        """
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        if not item or item.other_sid != params.get("CallSid"):
            return hangup(env)
        if params.get("QueueResult") in MOVED_ON:
            return response()  # as for the hold queue: it may be parked again
        if params.get("QueueResult") == "bridged":
            return hangup(env)
        if params.get("QueueResult") == "leave" and _taken_back(item, params):
            # picked up meanwhile: the taker's browser leg ends the row
            return hangup(env)
        was_parked = item.state == "parked"
        parker = item.parked_by_id
        if was_parked:
            item._end()
        if params.get("QueueResult") == "leave" and was_parked and parker:
            return VoiceMLWebhooks()._dial_user(env, company, parker)
        return hangup(env)

    @webhook("/voiceml/webhook/queue/wait/<int:entry_id>")
    def queue_wait(self, env, company, params, entry_id):
        """The wait URL of one inbound queue entry."""
        entry = env["voiceml.queue.call"]._for_callback(company, entry_id)
        if not entry:
            return response(E("Leave"))
        return entry.queue_id._wait(env, company, params, entry.id)

    @webhook("/voiceml/webhook/queue/left/<int:entry_id>")
    def queue_left(self, env, company, params, entry_id):
        """The action URL when a caller leaves an inbound queue."""
        entry = env["voiceml.queue.call"]._for_callback(company, entry_id)
        if not entry:
            return hangup(env)
        return entry.queue_id._left(env, company, params, entry.id)

    @webhook("/voiceml/webhook/queue/agent/<int:entry_id>")
    def queue_agent(self, env, company, params, entry_id):
        """Ring the selected agent for this specific dequeued caller."""
        entry = env["voiceml.queue.call"]._for_callback(company, entry_id)
        if not entry or entry.call_sid != params.get("CallSid"):
            return hangup(env)
        return entry.queue_id._agent_document(env, company, entry)

    @webhook("/voiceml/webhook/queue/answered/<int:entry_id>")
    def queue_answered(self, env, company, params, entry_id):
        """The selected agent answered; link the call even with recording off."""
        return env["voiceml.queue"].sudo()._answered(env, company, params, entry_id)

    @webhook("/voiceml/webhook/queue/agent-left/<int:entry_id>")
    def queue_agent_left(self, env, company, params, entry_id):
        """The Dial action of the selected agent's Client leg."""
        return env["voiceml.queue"].sudo()._agent_left(env, company, params, entry_id)

    @webhook("/voiceml/webhook/queue/fallback/<int:entry_id>")
    def queue_fallback(self, env, company, params, entry_id):
        """The signed destination used by the timeout dequeue cron."""
        entry = env["voiceml.queue.call"].sudo()._for_update(company, entry_id)
        if not entry or entry.call_sid != params.get("CallSid"):
            return hangup(env)
        if entry.fallback_document:
            # A retry after a lost dequeue response must replay the exact
            # document even if another callback already made the entry terminal.
            return entry.fallback_document.encode()
        if entry.state != "timeout" and not entry._expired():
            return response()
        if entry.state in ("waiting", "ringing"):
            entry._finish("timeout", "timeout")
        return entry.queue_id._fallback(env, company, entry)

    @webhook("/voiceml/webhook/phone/conference/<int:conference_id>")
    def conference(self, env, company, params, conference_id):
        """Conference and participant events, signed like every other webhook."""
        conference = (
            env["voiceml.phone.conference"]
            .sudo()
            ._for_webhook(company, conference_id, params)
        )
        if not conference:
            return None
        conference._event(params)
        return response()

    @webhook("/voiceml/webhook/phone/conference-recording/<int:conference_id>")
    def conference_recording(self, env, company, params, conference_id):
        """Keep the room recording with the host call."""
        conference = (
            env["voiceml.phone.conference"]
            .sudo()
            .search(
                [("id", "=", conference_id), ("company_id", "=", company.id)], limit=1
            )
        )
        host = conference and conference._host_call()
        call = host and host._call_log()
        if call and params.get("RecordingStatus") == "completed":
            call._voiceml_store_audio(
                "conference_recording", params.get("RecordingSid")
            )
        return None

    @webhook("/voiceml/webhook/phone/transfer/<int:session_id>")
    def transfer(self, env, company, params, session_id):
        """What the transferred party does: ring a colleague, or dial a number."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        if not item or item.other_sid != params.get("CallSid"):
            return hangup(env)
        colleague, number = self._transfer_target(env, company, item)
        # a recorded call stays recorded, and so does every browser call under
        # Always: the <Dial> that ended with the redirect recorded it
        record = item._recorded() or item._recording_policy() == "always"
        if colleague:
            # like any call to them: phone and browser, screening, voicemail
            return VoiceMLWebhooks()._dial_user(
                env,
                company,
                colleague,
                record=record,
                recording="transfer_recording",
            )
        if not number:
            return hangup(env)
        dial = E(
            "Dial",
            E("Number", number),
            action=company._voiceml_signed_url(
                f"/voiceml/webhook/phone/transferred/{item.id}"
            ),
            # a leg Odoo dialed presents the caller ID it was dialed with; a
            # caller's own number passes through
            callerId=item.caller_id if item.direction == "outbound" else None,
            record="record-from-answer" if record else None,
            recordingStatusCallback=recording_callback(company, "transfer_recording")
            if record
            else None,
        )
        return response(dial)

    def _transfer_target(self, env, company, item):
        """The colleague or the number a transfer sends the party to.

        From the URL Odoo gave the provider, marked by ``t``: the provider asks
        for it before the transfer commits, when the row still names no target.
        A URL made before the target travelled in it falls back to the row.
        """
        args = request.httprequest.args
        users = env["res.users"].sudo()
        user_id, number = args.get("user"), args.get("number")
        if user_id is None and number is None:
            return item.transfer_user_id, item.transfer_number
        target = f"user={user_id}" if user_id is not None else f"number={number}"
        expected = item._transfer_token(target)
        token = args.get("t", "")
        if not (
            expected and TOKEN.fullmatch(token) and hmac.compare_digest(expected, token)
        ):
            return users, False
        if user_id is not None:
            user = users.browse(int(user_id)).exists()  # digits: Odoo marked it
            return (user if user and company in user.company_ids else users), False
        number = f"+{number}"
        return users, number if E164.fullmatch(number) else False

    @webhook("/voiceml/webhook/phone/transferred/<int:session_id>")
    def transferred(self, env, company, params, session_id):
        """The transfer to a number ended: say so when nobody took it."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        missed = params.get("DialCallStatus") in ("no-answer", "busy", "failed")
        if not item or item.other_sid != params.get("CallSid"):
            return hangup(env)
        if not (missed or params.get("DialBridged") == "false"):
            return hangup(env)
        unavailable = env._("The person you were transferred to is not available.")
        if item.direction == "inbound":
            # the caller called the user who transferred them: their voicemail
            greeting = item.user_id.sudo().voiceml_greeting or env._(
                "Please leave a message after the tone."
            )
            return VoiceMLWebhooks()._voicemail_document(
                env, company, f"{unavailable} {greeting}"
            )
        return hangup(env, f"{unavailable} {env._('Goodbye.')}")

    @webhook("/voiceml/webhook/phone/joined/<int:session_id>")
    def joined(self, env, company, params, session_id):
        """The recording of a call transferred after a consultation."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        call = item and item._call_log()
        if call and params.get("RecordingStatus") == "completed":
            call._voiceml_store_audio("transfer_recording", params.get("RecordingSid"))

    @webhook("/voiceml/webhook/phone/recording/<int:session_id>")
    def recording(self, env, company, params, session_id):
        """A browser call's recording: the user's, or the company's every call."""
        item = env["voiceml.phone.call"].sudo()._for_session(company, session_id)
        leg = params.get("CallSid", "")
        if not item or not CALL_SID.fullmatch(leg):
            return None
        recordings = env["voiceml.call.recording"].sudo()
        sid = params.get("RecordingSid", "")
        if leg not in (item.browser_sid, item.parent_sid):
            # Resume replaces the browser SID. An old leg may only finish a
            # recording already bound to this session, call and company.
            row = recordings.search(
                [
                    ("session_id", "=", item.id),
                    ("company_id", "=", company.id),
                    ("sid", "=", sid),
                    ("leg_sid", "=", leg),
                ],
                limit=1,
            )
            if row and row.call_id == item._call_log():
                row._voiceml_report(params)
            return None
        call = item._call_log()
        if not call:
            return None
        # a recording Odoo did not start itself is the company's, at the dial
        row = recordings._voiceml_note(call, sid, leg, automatic=True, session=item)
        if (
            row
            and row.call_id == call
            and row.leg_sid == leg
            and (not row.session_id or row.session_id == item)
        ):
            row._voiceml_report(params)
