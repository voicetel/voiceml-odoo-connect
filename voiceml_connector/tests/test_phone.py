import base64
import hmac
import json
from datetime import timedelta
from unittest.mock import patch
from xml.etree import ElementTree as ET

import httpx

from odoo import fields
from odoo.exceptions import AccessError, LockError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from ..models.voiceml_conference import _finished
from .common import (
    ACCOUNT_SID,
    BASE_URL,
    PROVIDER,
    VoiceMLCase,
    VoiceMLHttpCase,
    json_response,
    sid,
)

# the platform's dedicated test numbers
DESTINATION = "+16313530000"
OTHER_NUMBER = "+12165280911"
CALLER = "+18029886911"
AGENT_PHONE = "+12165285911"
LINE = "+15005550006"
APP = "/voiceml/webhook/phone/app"
STATUS = "/voiceml/webhook/phone/status"
ACTION = "/voiceml/webhook/phone/dial"
BROWSER, LEG, RESUMED = sid("CA", 41), sid("CA", 42), sid("CA", 43)
# a second browser call, and the leg it dialed: the consultation
CONSULT, CONSULTED = sid("CA", 131), sid("CA", 132)
PHONE = "odoo.addons.voiceml_connector.models.voiceml_phone"
CONTROLLER = "odoo.addons.voiceml_connector.controllers.phone"
SETTINGS = {
    "voiceml_phone_enabled": True,
    "voiceml_signing_key_sid": "SK" + "2" * 32,
    "voiceml_signing_key_secret": "test-signing-secret",
    "voiceml_phone_app_sid": "AP" + "3" * 32,
}


def decode(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def tags(response):
    return [verb.tag for verb in ET.fromstring(response.text)]


def form(request):
    return dict(httpx.QueryParams(request.content.decode())) if request.content else {}


@tagged("post_install", "-at_install")
class TestPhoneRegistration(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(SETTINGS)
        cls.phone_user = new_test_user(
            cls.env,
            "phone_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )

    def registration(self, company=None):
        users = self.env["res.users"].with_user(self.phone_user)
        return users.with_company(company or self.company).voiceml_phone_registration()

    def test_token_uses_current_user_and_company(self):
        result = self.registration()
        self.assertEqual(
            set(result),
            {
                "sdk",
                "token",
                "held",
                "recording",
                "video",
                "park_slots",
                "own_phone",
                "practice",
                "conference_invite",
                "queues",
            },
        )
        self.assertEqual(result["queues"], [])
        self.assertFalse(result["conference_invite"])
        self.assertFalse(result["own_phone"])
        self.phone_user.voiceml_phone = "+12165285911"
        self.assertTrue(self.registration()["own_phone"])
        self.assertEqual(result["recording"], "off")
        self.assertEqual((result["sdk"], result["held"]), (PROVIDER, False))
        header, payload, signature = result["token"].split(".")
        self.assertEqual(
            json.loads(decode(header)),
            {"alg": "HS256", "typ": "JWT", "cty": "twilio-fpa;v=1"},
        )
        claims = json.loads(decode(payload))
        self.assertEqual(
            (claims["iss"], claims["sub"]),
            (SETTINGS["voiceml_signing_key_sid"], ACCOUNT_SID),
        )
        self.assertEqual(claims["exp"] - claims["iat"], 3600)
        self.assertTrue(claims["jti"].startswith(SETTINGS["voiceml_signing_key_sid"]))
        voice = claims["grants"]["voice"]
        self.assertEqual(
            voice,
            {
                "incoming": {"allow": True},
                "outgoing": {"application_sid": SETTINGS["voiceml_phone_app_sid"]},
            },
        )
        identity = claims["grants"]["identity"]
        self.assertRegex(identity, r"^odoo_[0-9a-f]{16}_\d+_\d+$")
        self.assertTrue(identity.endswith(f"_{self.company.id}_{self.phone_user.id}"))
        self.assertEqual(
            decode(signature),
            hmac.digest(
                b"test-signing-secret", f"{header}.{payload}".encode(), "sha256"
            ),
        )
        with self.assertRaises(AccessError):
            self.company.with_user(self.phone_user).read(["voiceml_signing_key_secret"])

    def test_no_token_for_unauthorized_or_unconfigured_company(self):
        outsider = new_test_user(self.env, "no_phone_user", groups="base.group_user")
        self.assertEqual(outsider.with_user(outsider).voiceml_phone_registration(), {})
        other = self.env["res.company"].create(
            {"name": "Other", "voiceml_provider": "twilio"}
        )
        self.phone_user.company_ids += other
        own = {"practice": True, "own_phone": bool(self.phone_user.voiceml_phone)}
        self.assertEqual(self.registration(other), {"sdk": "twilio", **own})
        self.company.voiceml_phone_enabled = False
        self.assertEqual(self.registration(), {"sdk": PROVIDER, **own})
        self.company.write(
            {"voiceml_phone_enabled": True, "voiceml_phone_app_sid": False}
        )
        self.assertEqual(self.registration(), {"sdk": PROVIDER, **own})

    def test_sid_validation(self):
        for values in (
            {"voiceml_signing_key_sid": "BAD"},
            {"voiceml_signing_key_sid": "SK" + "z" * 32},
            {"voiceml_phone_app_sid": "BAD"},
        ):
            with self.assertRaises(ValidationError):
                self.company.write(values)


@tagged("post_install", "-at_install")
class TestPhoneCalls(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(SETTINGS)
        groups = "base.group_user,voiceml_connector.group_voiceml_user"
        if "crm.lead" in cls.env:
            groups += ",sales_team.group_sale_salesman"
        cls.user = new_test_user(
            cls.env, "vml_phone_agent", groups=groups, voiceml_phone=AGENT_PHONE
        )
        cls.caller_id = cls.env["voiceml.caller.id"].create(
            {"phone": CALLER, "kind": "external"}
        )
        cls.caller_id.write({"state": "validated", "is_default": True})
        cls.Phone = cls.env["voiceml.phone.call"].sudo()
        cls.Call = cls.env["voiceml.call"]

    def identity(self, user=None):
        return (user or self.user)._voiceml_phone_identity(self.company)

    def _ticket(self, number=DESTINATION, lead_id=False):
        return self.Call.with_user(self.user).action_browser_call(number, lead_id)

    def _browser(self, number=DESTINATION, lead_id=False, browser=BROWSER, **overrides):
        """What the browser leg sends to the TwiML App."""
        params = {
            "CallSid": browser,
            "From": f"client:{self.identity()}",
            # whatever the browser sends as the destination is not what is dialed
            "To": AGENT_PHONE,
            "Ticket": self._ticket(number, lead_id)["ticket"],
        }
        return {**params, **overrides}

    def _event(self, state, call=LEG, browser=BROWSER, **overrides):
        """A call progress event of the leg to the destination."""
        params = {
            "CallSid": call,
            "ParentCallSid": browser,
            "CallStatus": state,
            "From": CALLER,
            "To": DESTINATION,
            "CallbackSource": "call-progress-events",
            **overrides,
        }
        return self.post(STATUS, params)

    def _action(self, browser=BROWSER, **overrides):
        params = {
            "CallSid": browser,
            "DialCallSid": LEG,
            "DialCallStatus": "no-answer",
            "DialBridged": "false",
            **overrides,
        }
        return self.post(ACTION, params)

    def _connected(self):
        """An outbound browser call the destination answered."""
        self.post(APP, self._browser())
        self._event("initiated")
        self._event("in-progress")
        return self.Phone.search([("parent_sid", "=", BROWSER)])

    def _api(self, calls=None, refused=()):
        """The provider: GET a call from ``calls``, POST a change to any.

        A change to a call in ``refused`` fails, as for a call that ended.
        """
        updates = []

        def handler(request):
            path = request.url.path.rsplit("/", 1)[-1].removesuffix(".json")
            if request.method == "POST" and path in refused:
                updates.append((path, "refused"))
                return json_response(
                    {"message": "Call is not in-progress", "code": 21220}, 400
                )
            if request.method == "POST":
                updates.append((path, form(request)))
                return json_response({"sid": path, "status": "in-progress"})
            if path in (calls or {}):
                return json_response({"sid": path, **calls[path]})
            return json_response({"message": "not found", "code": 20404}, 404)

        return self.mock_api(handler), updates

    # tickets

    def test_panel_upload_checks_aggregate_while_decoding(self):
        user = new_test_user(
            self.env,
            "vml_panel_upload",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        data = base64.b64encode(b"1234").decode()
        payload = [
            {"name": "a.jpg", "mimetype": "image/jpeg", "data": data},
            {"name": "b.jpg", "mimetype": "image/jpeg", "data": data},
        ]
        before = self.env["ir.attachment"].search_count([])
        with patch("odoo.addons.voiceml_connector.tools.media.MAX_MEDIA_BYTES", 5):
            with self.assertRaisesRegex(UserError, "5 MB"):
                self.env["res.users"].with_user(user)._voiceml_panel_media(
                    payload, user, self.company
                )
        self.assertEqual(self.env["ir.attachment"].search_count([]), before)

    def test_pick_up_of_a_locked_parked_call_is_refused_plainly(self):
        row = self._connected()
        row.write(
            {"state": "parked", "park_slot": 1, "held_since": fields.Datetime.now()}
        )
        with patch.object(
            type(self.Phone), "try_lock_for_update", return_value=self.Phone.browse()
        ):
            with self.assertRaises(UserError) as refused:
                self.Phone._pick_up(self.company, self.user, 1)
        self.assertIs(type(refused.exception), UserError, "not a lock error")
        self.assertEqual(row.state, "parked")

    def test_cleanup_spares_calls_in_progress(self):
        def row(state, **values):
            return self.Phone.create(
                {
                    "company_id": self.company.id,
                    "user_id": self.user.id,
                    "direction": "outbound",
                    "state": state,
                    **values,
                }
            )

        def issue():
            return self.Phone._issue(
                self.company, self.user, DESTINATION, self.caller_id, None
            )

        live = self.Phone.browse()
        for state in ("active", "held", "parked", "conference"):
            live |= row(state, park_slot=1)
        finished, unused = row("done"), row("ticket", ticket="t" * 32)
        issue()
        self.assertEqual((finished | unused).exists(), finished | unused, "kept a day")
        # create_date cannot be written: every row is older than this
        with patch(f"{PHONE}.KEEP", timedelta(minutes=-1)):
            ticket = issue()
            self.assertFalse((finished | unused).exists())
            self.assertEqual(live.exists(), live)
            finished = row("done")
            self.Phone._issue_check(self.company, self.user)
            self.assertFalse(finished.exists())
            self.assertFalse(self.Phone._for_ticket(self.company, ticket), "never used")
            self.assertEqual(live.exists(), live)
            self.assertEqual(
                live.mapped("state"), ["active", "held", "parked", "conference"]
            )
            # no call lasts as long as this: its last event never came
            with patch(f"{PHONE}.KEEP_LIVE", timedelta(minutes=-1)):
                issue()
                self.assertFalse(live.exists())
                stuck = row("active") | row("conference")
                self.Phone._issue_check(self.company, self.user)
                self.assertFalse(stuck.exists())

    def test_ticket_authorizes_one_destination(self):
        ticket = self._ticket("+1 631-353-0000")
        self.assertEqual(ticket["to"], DESTINATION)
        self.assertEqual(len(ticket["ticket"]), 32)
        self.assertEqual(
            set(ticket), {"ticket", "to"}, "nothing about the caller ID travels"
        )
        row = self.Phone.search([])
        self.assertEqual(
            (row.destination, row.caller_id, row.user_id, row.company_id, row.state),
            (DESTINATION, CALLER, self.user, self.company, "ticket"),
        )
        self.assertFalse(row.parent_sid or row.other_sid or row.record_model_id)
        # tickets hold who is about to call whom: system administrators only
        with self.assertRaises(AccessError):
            self.Phone.with_user(self.user).check_access("read")
        boss = new_test_user(self.env, "vml_phone_boss", groups="base.group_system")
        self.assertEqual(self.Phone.with_user(boss).search_count([]), 1)
        with self.assertRaisesRegex(UserError, "valid phone"):
            self._ticket("abc")
        outsider = new_test_user(
            self.env, "vml_phone_outsider", groups="base.group_user"
        )
        with self.assertRaises(AccessError):
            self.Call.with_user(outsider).action_browser_call(DESTINATION)

    def test_ticket_needs_the_phone_and_a_caller_id(self):
        # The preference is the user's own field, so it is not trusted when the
        # call is placed, whether or not the connector would refuse the choice.
        own = self.env["voiceml.caller.id"].create(
            {"phone": OTHER_NUMBER, "kind": "external"}
        )
        own.write({"state": "validated"})
        self.user.sudo().voiceml_caller_id_id = own
        own.write({"state": "new"})  # no longer validated once it was chosen
        self._ticket()
        self.assertEqual(
            self.Phone.search([]).caller_id,
            CALLER,
            "a caller ID that is no longer validated gives way to the default",
        )
        self.caller_id.write({"state": "new", "is_default": False})
        with self.assertRaisesRegex(UserError, "choose a caller ID"):
            self._ticket()
        self.company.voiceml_phone_enabled = False
        self.assertFalse(self._ticket())
        self.company.write(
            {"voiceml_phone_enabled": True, "voiceml_phone_app_sid": False}
        )
        self.assertFalse(self._ticket())

    def test_app_request_dials_the_ticket(self):
        response = self.post(APP, self._browser())
        self.assertEqual(response.status_code, 200)
        (dial,) = ET.fromstring(response.text)
        self.assertEqual(dial.tag, "Dial")
        self.assertEqual(
            {key: dial.get(key) for key in ("callerId", "answerOnBridge", "action")},
            {
                "callerId": CALLER,
                "answerOnBridge": "true",
                "action": f"{BASE_URL}{ACTION}",
            },
        )
        (number,) = dial
        self.assertEqual(
            (number.tag, number.text),
            ("Number", DESTINATION),
            "the ticket's number is dialed, not the browser's",
        )
        self.assertEqual(number.get("statusCallback"), f"{BASE_URL}{STATUS}")
        self.assertEqual(number.get("statusCallbackEvent"), "initiated completed")
        row = self.Phone.search([])
        self.assertEqual(
            (row.parent_sid, row.browser_sid, row.state, row.ticket),
            (BROWSER, BROWSER, "active", False),
        )
        self.assertFalse(
            self.Call.search([]), "nothing is logged before the provider dials"
        )

    def test_app_request_refuses_what_it_should(self):
        refusals = (
            {"Ticket": "x" * 32},
            {"Ticket": "short"},
            {"From": "client:someone_else"},
            {"From": self.identity()},
            {"CallSid": "not-a-sid"},
        )
        with self.assertLogs(CONTROLLER, "WARNING") as logs:
            for overrides in refusals:
                response = self.post(APP, self._browser(**overrides))
                self.assertEqual(
                    (response.status_code, tags(response)), (200, ["Hangup"]), overrides
                )
        self.assertEqual(len(logs.output), len(refusals))
        self.assertFalse(self.Phone.search([("parent_sid", "!=", False)]))
        self.assertEqual(
            self.post(
                APP,
                {"CallSid": BROWSER, "From": "client:x", "Ticket": "x" * 32},
                signature="",
            ).status_code,
            403,
        )

    # the call check

    def _check(self, user=None):
        user = user or self.user
        users = self.env["res.users"].with_user(user).with_company(self.company)
        return users.voiceml_phone_check()

    def test_call_check_answers_its_own_ticket_and_logs_nothing(self):
        token = self._check()["token"]
        claims = json.loads(decode(token.split(".")[1]))
        identity = f"{self.identity()}_check"
        self.assertEqual(claims["grants"]["identity"], identity)
        self.assertEqual(claims["exp"] - claims["iat"], 300)
        outgoing = claims["grants"]["voice"]["outgoing"]
        self.assertEqual(outgoing["application_sid"], SETTINGS["voiceml_phone_app_sid"])
        ticket = outgoing["params"]["Ticket"]
        params = {"CallSid": BROWSER, "From": f"client:{identity}", "Ticket": ticket}
        # the user's phone may not redeem it, nor a call without the ticket
        for wrong in (
            {"From": f"client:{self.identity()}"},
            {"From": "+12165280911"},
            {"Ticket": "x" * 32},
        ):
            with self.assertLogs(CONTROLLER, "WARNING"):
                response = self.post(APP, {**params, **wrong})
            self.assertNotIn("Pause", tags(response))
        response = self.post(APP, params)
        self.assertEqual(tags(response), ["Pause", "Say", "Pause", "Hangup"])
        row = self.Phone.search([("browser_sid", "=", BROWSER)])
        self.assertEqual((row.state, row.is_check, row.ticket), ("done", True, False))
        self.assertFalse(self.Call.sudo().search([("sid", "=", BROWSER)]))
        # once
        with self.assertLogs(CONTROLLER, "WARNING"):
            response = self.post(APP, {**params, "CallSid": RESUMED})
        self.assertNotIn("Say", tags(response))

    def test_call_check_needs_the_phone(self):
        outsider = new_test_user(self.env, "vml_check_out", groups="base.group_user")
        with self.assertRaises(AccessError):
            self._check(outsider)
        # its identity cannot use the ticket of a real call
        with self.assertLogs(CONTROLLER, "WARNING"):
            response = self.post(
                APP, self._browser(From=f"client:{self.identity()}_check")
            )
        self.assertNotIn("Dial", tags(response))
        self.company.voiceml_phone_enabled = False
        self.assertFalse(self._check())

    def test_ticket_is_used_once_and_expires(self):
        params = self._browser()
        self.assertEqual(tags(self.post(APP, params)), ["Dial"])
        with self.assertLogs(CONTROLLER, "WARNING") as logs:
            self.assertEqual(tags(self.post(APP, params)), ["Hangup"])
            self.assertEqual(
                tags(self.post(APP, {**params, "CallSid": sid("CA", 49)})), ["Hangup"]
            )
        self.assertEqual(len(logs.output), 2)
        # a ticket that sat unused is refused after two minutes
        params = self._browser(browser=sid("CA", 50))
        with (
            self.assertLogs(CONTROLLER, "WARNING") as logs,
            patch(f"{PHONE}.TICKET_TTL", timedelta(seconds=-1)),
        ):
            self.assertEqual(tags(self.post(APP, params)), ["Hangup"])
        self.assertEqual(len(logs.output), 1)

    def test_legacy_app_address_needs_the_twilio_add_on(self):
        response = self.post("/voiceml/webhook/twilio/app", self._browser())
        installed = self.env["ir.module.module"].search_count(
            [("name", "=", "voiceml_twilio_phone"), ("state", "=", "installed")]
        )
        self.assertEqual(response.status_code, 200 if installed else 404)
        if installed:
            self.assertEqual(tags(response), ["Dial"])

    # the call log

    def test_leg_events_log_the_call_once(self):
        self.post(APP, self._browser())
        self.assertEqual(self._event("initiated").status_code, 204)
        call = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(
            (
                call.direction,
                call.from_number,
                call.to_number,
                call.parent_sid,
                call.user_id,
                call.status,
            ),
            ("outbound", CALLER, DESTINATION, BROWSER, self.user, "initiated"),
        )
        row = self.Phone.search([])
        self.assertEqual((row.other_sid, row.state), (LEG, "active"))
        self._event("ringing")
        self._event("in-progress")
        self.assertEqual(call.status, "in-progress")
        self.assertEqual(self._event("completed", CallDuration="42").status_code, 204)
        self.assertEqual((call.status, call.duration), ("completed", 42))
        self.assertEqual((row.state, row.logged), ("done", True))
        # a repeated or late event changes nothing and logs nothing more
        self._event("completed", CallDuration="99")
        self._event("initiated")
        self.assertEqual((call.status, call.duration), ("completed", 42))
        self.assertEqual(self.Call.search_count([]), 1)
        # another leg under the same browser leg is not this call
        self._event("ringing", call=sid("CA", 44))
        self.assertEqual(self.Call.search_count([]), 1)

    def test_events_of_an_unknown_leg_are_ignored(self):
        self._event("initiated")
        self._event("ringing", browser="not-a-sid")
        self._event("later")
        self.assertFalse(self.Call.search([]))
        self.assertEqual(
            self.post(STATUS, {"ParentCallSid": BROWSER}, signature="").status_code,
            403,
        )

    def test_action_finishes_the_leg(self):
        # nothing arrived from the provider but the action: it still logs the call
        self.post(APP, self._browser())
        response = self._action()
        self.assertEqual((response.status_code, tags(response)), (200, []))
        self.assertEqual(self.Call.search([("sid", "=", LEG)]).status, "no-answer")
        self.assertEqual(self.Phone.search([]).state, "done")
        # the last event went missing: the action completes the call
        browser, call = sid("CA", 51), sid("CA", 52)
        self.post(APP, self._browser(browser=browser))
        self._event("in-progress", call=call, browser=browser)
        self._action(
            browser=browser,
            DialCallSid=call,
            DialCallStatus="completed",
            DialCallDuration="7",
        )
        logged = self.Call.search([("sid", "=", call)])
        self.assertEqual((logged.status, logged.duration), ("completed", 7))
        # the action after the final event does not tell the story twice
        browser, call = sid("CA", 61), sid("CA", 62)
        self.post(APP, self._browser(browser=browser))
        self._event("completed", call=call, browser=browser, CallDuration="5")
        self._action(browser=browser, DialCallSid=call, DialCallStatus="completed")
        logged = self.Call.search([("sid", "=", call)])
        self.assertEqual((logged.status, logged.duration), ("completed", 5))
        self.assertEqual(self.Call.search_count([]), 3)

    def test_lead_is_logged_once(self):
        if "crm.lead" not in self.env:
            self.skipTest("voiceml_crm is not installed")
        lead = self.env["crm.lead"].create(
            {
                "name": "Deal",
                "phone": DESTINATION,
                "company_id": self.company.id,
                "user_id": self.user.id,
            }
        )
        self.post(APP, self._browser(lead_id=lead.id))
        self._event("in-progress")
        call = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(
            (call.record_model_id.model, call.record_res_id), ("crm.lead", lead.id)
        )
        self._event("completed", CallDuration="42")
        self._event("completed", CallDuration="42")
        notes = lead.message_ids.filtered(lambda m: "A call was logged" in m.body)
        self.assertEqual(len(notes), 1)
        self.assertNotIn("42 s", notes.body, "the details stay on the call")
        # a lead whose number was not dialed is not the record of the call
        browser, call = sid("CA", 71), sid("CA", 72)
        self.post(APP, self._browser(OTHER_NUMBER, lead.id, browser=browser))
        self._event("completed", call=call, browser=browser, To=OTHER_NUMBER)
        self.assertFalse(self.Call.search([("sid", "=", call)]).record_model_id)

    # hold, resume and transfer

    def test_hold_and_resume_an_outbound_call(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        api, updates = self._api()
        with api:
            held = calls.action_browser_hold(BROWSER)
        self.assertEqual(held, {"id": row.id, "remote": DESTINATION})
        ((leg, body),) = updates
        self.assertEqual(leg, LEG, "the other party is moved, not the browser")
        (enqueue,) = ET.fromstring(body["Twiml"])
        self.assertEqual((enqueue.tag, enqueue.text), ("Enqueue", self.identity()))
        hold = f"/voiceml/webhook/phone/hold/{row.id}"
        self.assertEqual(enqueue.get("waitUrl"), BASE_URL + hold)
        self.assertEqual(
            enqueue.get("action"), f"{BASE_URL}/voiceml/webhook/phone/held/{row.id}"
        )
        self.assertEqual(row.state, "held")
        # the browser's dial ends with the other party gone: it is left alone
        self.assertEqual(
            tags(self._action(DialCallStatus="completed", DialBridged="true")), []
        )
        self.assertEqual(self.Call.search([("sid", "=", LEG)]).status, "in-progress")
        self.assertEqual(row.state, "held")
        self.assertEqual(
            tags(self.post(hold, {"CallSid": LEG, "QueueTime": "40"})), ["Say", "Pause"]
        )
        self.assertEqual(tags(self.post(hold, {"CallSid": sid("CA", 9)})), ["Leave"])
        self.assertEqual(
            self.env["res.users"].with_user(self.user).voiceml_phone_held(), held
        )
        with self.assertRaisesRegex(UserError, "ended"):
            calls.action_browser_hold(BROWSER)
        # brought back on a new browser leg, which the user's queue answers
        ticket = calls.action_browser_resume(row.id)["ticket"]
        response = self.post(
            APP,
            {"CallSid": RESUMED, "From": f"client:{self.identity()}", "Ticket": ticket},
        )
        (dial,) = ET.fromstring(response.text)
        self.assertEqual(
            (dial.tag, dial[0].tag, dial[0].text), ("Dial", "Queue", self.identity())
        )
        self.assertEqual(dial.get("action"), f"{BASE_URL}{ACTION}")
        self.assertEqual(
            (row.state, row.browser_sid, row.other_sid, row.parent_sid),
            ("active", RESUMED, LEG, BROWSER),
        )
        self.assertFalse(
            self.env["res.users"].with_user(self.user).voiceml_phone_held()
        )
        with self.assertRaisesRegex(UserError, "no longer on hold"):
            calls.action_browser_resume(row.id)
        # on hold again from the new leg
        api, updates = self._api()
        with api:
            calls.action_browser_hold(RESUMED)
        self.assertEqual([leg for leg, _body in updates], [LEG])
        # the provider's events go on logging the dialed leg
        self._event("completed", CallDuration="300")
        self.assertEqual(self.Call.search([("sid", "=", LEG)]).duration, 300)
        self.assertEqual(row.state, "done")

    def test_a_late_queue_result_does_not_end_a_call_held_again(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        held = f"/voiceml/webhook/phone/held/{row.id}"
        unparked = f"/voiceml/webhook/phone/unparked/{row.id}"
        api, _updates = self._api()
        with api:
            calls.action_browser_hold(BROWSER)
            ticket = calls.action_browser_resume(row.id)["ticket"]
            self.post(
                APP,
                {
                    "CallSid": RESUMED,
                    "From": f"client:{self.identity()}",
                    "Ticket": ticket,
                },
            )
            calls.action_browser_hold(RESUMED)
            # the first queue reports that the update took the party out of it
            # (VoiceML and Twilio name it differently)
            for result in ("bridged", "redirected-from-bridged", "redirected"):
                left = self.post(held, {"CallSid": LEG, "QueueResult": result})
                self.assertEqual(tags(left), ["Hangup"] if result == "bridged" else [])
                self.assertEqual(row.state, "held", result)
            self.assertTrue(calls.action_browser_resume(row.id)["ticket"])
            row.write({"state": "parked", "ticket": False})
            for url in (held, unparked):
                for result in ("bridged", "redirected"):
                    self.post(url, {"CallSid": LEG, "QueueResult": result})
                    self.assertEqual(row.state, "parked", (url, result))
        # a party that hung up is gone
        self.post(held, {"CallSid": LEG, "QueueResult": "hangup"})
        self.assertEqual(row.state, "done")

    def test_hold_locks_every_live_call_of_the_user(self):
        row = self._connected()
        values = {
            "company_id": self.company.id,
            "direction": "inbound",
            "state": "active",
        }
        second = self.Phone.create(
            {
                **values,
                "user_id": self.user.id,
                "browser_sid": CONSULT,
                "other_sid": CONSULTED,
            }
        )
        colleague = self._colleague("vml_hold_other")
        self.Phone.create({**values, "user_id": colleague.id})
        calls = self.Call.with_user(self.user)
        locked = []

        def busy(records, **_kwargs):
            locked.append(records)
            return records.browse()

        api, updates = self._api()
        # the other tab is putting the second call on hold right now
        with (
            api,
            patch.object(
                type(self.Phone), "try_lock_for_update", autospec=True, side_effect=busy
            ),
            self.assertRaisesRegex(UserError, "calls are busy") as refused,
        ):
            calls.action_browser_hold(BROWSER)
        # the panel's own request: the web client shows a UserError as it is
        self.assertIs(type(refused.exception), UserError)
        self.assertEqual(locked, [row | second], "the user's live calls, no other")
        self.assertFalse(updates, "the provider is not asked")
        self.assertEqual((row.state, second.state), ("active", "active"))
        api, updates = self._api()
        with api:
            calls.action_browser_hold(BROWSER)
            with self.assertRaisesRegex(UserError, "already have a call on hold"):
                calls.action_browser_hold(CONSULT)
        self.assertEqual([leg for leg, _body in updates], [LEG])
        self.assertEqual((row.state, second.state), ("held", "active"))

    def test_no_control_of_a_held_call_in_a_company_the_user_left(self):
        other = self.env["res.company"].create({"name": "Left"})
        row = self.Phone.create(
            {
                "company_id": other.id,
                "user_id": self.user.id,
                "direction": "inbound",
                "state": "held",
                "held_since": fields.Datetime.now(),
            }
        )
        calls = self.Call.with_user(self.user).with_context(
            allowed_company_ids=other.ids
        )
        with self.assertRaises(AccessError):
            calls.action_browser_resume(row.id)
        self.assertFalse(row.ticket)
        self.user.company_ids += other
        self.assertTrue(calls.action_browser_resume(row.id)["ticket"])

    def test_no_browser_phone_without_the_provider_sdk(self):
        self.user.with_company(self.company).voiceml_ring_browser = True
        self.assertTrue(self.company._voiceml_phone_ready())
        self.assertTrue(self.user._voiceml_browser_client(self.company))
        with patch.object(
            type(self.company), "_voiceml_phone_sdks", return_value=set()
        ):
            self.assertFalse(self.company._voiceml_phone_ready())
            self.assertFalse(self.user._voiceml_browser_client(self.company))

    def test_a_hold_that_lasts_too_long_lets_the_party_go(self):
        row = self._connected()
        api, _updates = self._api()
        with api:
            self.Call.with_user(self.user).action_browser_hold(BROWSER)
        hold = f"/voiceml/webhook/phone/hold/{row.id}"
        with patch(f"{PHONE}.MAX_HOLD", timedelta(seconds=-1)):
            self.assertEqual(tags(self.post(hold, {"CallSid": LEG})), ["Leave"])
            self.assertFalse(
                self.env["res.users"].with_user(self.user).voiceml_phone_held()
            )
        left = self.post(
            f"/voiceml/webhook/phone/held/{row.id}",
            {"CallSid": LEG, "QueueResult": "leave"},
        )
        self.assertEqual(tags(left), ["Say", "Hangup"])
        self.assertEqual(row.state, "done")

    def test_the_first_hold_request_may_come_before_the_hold_commits(self):
        row = self._connected()
        hold = f"/voiceml/webhook/phone/hold/{row.id}"
        self.assertEqual(
            tags(self.post(hold, {"CallSid": LEG, "QueueTime": "0"})), ["Say", "Pause"]
        )
        for waited in ("31", "", "x"):
            self.assertEqual(
                tags(self.post(hold, {"CallSid": LEG, "QueueTime": waited})),
                ["Leave"],
                waited,
            )

    def test_a_transfer_saves_everything_before_the_provider_moves_the_party(self):
        """A conflict on any row, the call log too, fails before the redirect.

        Saved only at commit, the call log could conflict after the provider
        moved the party; Odoo would run the request again and move it twice.
        """
        self._connected()
        calls = self.Call.with_user(self.user)
        api, _updates = self._api()
        original = type(self.Phone)._redirect
        seen = []

        def spy(row, sdk, body):
            row.env.cr.execute(
                "SELECT transferred_by_id FROM voiceml_call WHERE sid = %s", [LEG]
            )
            seen.append(row.env.cr.fetchone())
            return original(row, sdk, body)

        with api, patch.object(type(self.Phone), "_redirect", spy):
            calls.action_browser_transfer(OTHER_NUMBER, BROWSER)
        self.assertEqual(seen, [(self.user.id,)])

    def test_a_transfer_holds_its_row_until_it_commits(self):
        """A busy row is refused before anything is asked of the provider."""
        self._connected()
        calls = self.Call.with_user(self.user)
        api, updates = self._api()
        with (
            api,
            patch.object(
                type(self.Phone),
                "try_lock_for_update",
                return_value=self.Phone.browse(),
            ),
        ):
            with self.assertRaises(UserError) as refused:
                calls.action_browser_transfer(OTHER_NUMBER, BROWSER)
        self.assertEqual(
            str(refused.exception), "Your calls are busy. Try again in a moment."
        )
        self.assertFalse(updates)

    def test_a_transfer_target_is_an_internal_user_of_the_company(self):
        """Even a target Odoo marked rings nobody who could not take the call."""
        row = self._connected()
        transfer = f"/voiceml/webhook/phone/transfer/{row.id}"
        far = self.env["res.company"].create({"name": "Far"})
        portal = new_test_user(
            self.env, "vml_transfer_portal", groups="base.group_portal"
        )
        stranger = self._colleague(
            "vml_transfer_far", company_id=far.id, company_ids=[(6, 0, far.ids)]
        )
        archived = self._colleague("vml_transfer_archived")
        archived.active = False
        for user in (portal, stranger, archived):
            target = f"user={user.id}"
            query = f"{target}&t={row._transfer_token(target)}"
            answer = tags(self.post(transfer, {"CallSid": LEG}, query=query))
            self.assertNotIn("Dial", answer, user.login)
            self.assertIn("Hangup", answer, user.login)

    def test_transfer_a_live_or_held_call(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        api, updates = self._api()
        with api:
            self.assertTrue(calls.action_browser_transfer("+1 216-528-0911", BROWSER))
        ((leg, body),) = updates
        self.assertEqual(leg, LEG)
        transfer = f"/voiceml/webhook/phone/transfer/{row.id}"
        target = f"number=12165280911&t={row._transfer_token('number=12165280911')}"
        self.assertEqual(
            body, {"Url": f"{BASE_URL}{transfer}?{target}", "Method": "POST"}
        )
        # the provider asks Odoo what the transferred party does; VoiceTel asks
        # before the transfer commits, when the row names no target yet: the
        # signed URL carries it
        stored = (row.transfer_user_id, row.transfer_number)
        row.write({"transfer_user_id": False, "transfer_number": False})
        (dial,) = ET.fromstring(
            self.post(transfer, {"CallSid": LEG}, query=target).text
        )
        self.assertEqual(
            (dial.tag, dial.get("callerId"), dial[0].tag, dial[0].text),
            ("Dial", CALLER, "Number", OTHER_NUMBER),
        )
        for forged in (
            "number=12165280912&" + target.split("&")[1],  # another number
            "number=12165280911",  # no mark
            "number=12165280911&t=" + "0" * 64,
            "number=12165280911&t=%C3%A9",
            "user=abc",  # a malformed target is not the row's
        ):
            self.assertEqual(
                tags(self.post(transfer, {"CallSid": LEG}, query=forged)),
                ["Hangup"],
                forged,
            )
        row.write(
            dict(zip(("transfer_user_id", "transfer_number"), stored, strict=False))
        )
        # a URL from before the target travelled in it: the row decides
        (dial,) = ET.fromstring(self.post(transfer, {"CallSid": LEG}).text)
        self.assertEqual(dial[0].text, OTHER_NUMBER)
        self.assertIsNone(dial.get("record"), "an outbound call was not recorded")
        transferred = f"/voiceml/webhook/phone/transferred/{row.id}"
        self.assertEqual(dial.get("action"), BASE_URL + transferred)
        self.assertEqual(
            [
                el.tag
                for el in ET.fromstring(self.post(transfer, {"CallSid": BROWSER}).text)
            ],
            ["Hangup"],
            "only the transferred party is answered",
        )
        missed = ET.fromstring(
            self.post(transferred, {"CallSid": LEG, "DialCallStatus": "busy"}).text
        )
        self.assertEqual(
            [(el.tag, el.text) for el in missed],
            [
                (
                    "Say",
                    "The person you were transferred to is not available. Goodbye.",
                ),
                ("Hangup", None),
            ],
        )
        answered = self.post(
            transferred,
            {"CallSid": LEG, "DialCallStatus": "completed", "DialBridged": "true"},
        )
        self.assertEqual(tags(answered), ["Hangup"])
        log = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(
            (log.transferred_by_id, log.transfer_number, log.handoff_target_id),
            (self.user, OTHER_NUMBER, self.env["res.users"]),
        )
        # a colleague screening a call Odoo placed hears who was called
        prompt = ET.fromstring(
            self.post(
                f"/voiceml/webhook/screen/{self.user.id}",
                {"CallSid": sid("CA", 59), "ParentCallSid": LEG},
            ).text
        )
        self.assertIn(DESTINATION, prompt.find("Gather/Say").text)
        self.assertEqual(row.state, "done")
        self.assertEqual(tags(self._action(DialCallStatus="completed")), [])
        self.assertEqual(self.Call.search([("sid", "=", LEG)]).status, "in-progress")
        with self.assertRaisesRegex(UserError, "ended"):
            calls.action_browser_transfer(OTHER_NUMBER, BROWSER)
        # a call on hold is sent on from the queue
        browser, leg = sid("CA", 81), sid("CA", 82)
        self.post(APP, self._browser(browser=browser))
        self._event("in-progress", call=leg, browser=browser)
        api, more = self._api()
        with api:
            held = calls.action_browser_hold(browser)
            calls.action_browser_transfer(OTHER_NUMBER, session_id=held["id"])
        self.assertEqual([leg_sid for leg_sid, _body in more], [leg, leg])
        self.assertEqual(self.Phone.browse(held["id"]).state, "done")
        with self.assertRaisesRegex(UserError, "valid phone"):
            calls.action_browser_transfer("abc", BROWSER)

    def _consulted(self, number=OTHER_NUMBER, browser=CONSULT, leg=CONSULTED):
        """A second browser call, to ``number``, that was answered."""
        self.post(APP, self._browser(number, browser=browser))
        self._event("in-progress", call=leg, browser=browser, To=number)
        return self.Phone.search([("parent_sid", "=", browser)])

    def _room(self, body):
        (dial,) = ET.fromstring(body["Twiml"])
        (room,) = dial
        self.assertEqual((dial.tag, room.tag), ("Dial", "Conference"))
        return room

    def test_attended_transfer_from_the_hold_queue(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        api, updates = self._api()
        with api:
            held = calls.action_browser_hold(BROWSER)
        self._action(DialCallStatus="completed", DialBridged="true")
        consult = self._consulted()
        api, updates = self._api()
        with api:
            self.assertTrue(calls.action_browser_join(CONSULT, session_id=held["id"]))
        # the consulted party first, then the caller, into the same room
        self.assertEqual([leg for leg, _body in updates], [CONSULTED, LEG])
        rooms = [self._room(body) for _leg, body in updates]
        self.assertEqual(rooms[0].text, rooms[1].text)
        self.assertRegex(rooms[0].text, r"^odoo-[0-9a-f]{32}$")
        self.assertEqual(
            {name: rooms[0].get(name) for name in rooms[0].keys()},
            {
                "beep": "false",
                "waitUrl": "",
                "startConferenceOnEnter": "true",
                "endConferenceOnExit": "true",
                "maxParticipants": "2",
            },
            "a room of two, which ends with either; an outbound call is not recorded",
        )
        self.assertEqual((row.state, consult.state), ("done", "done"))
        self.assertFalse(
            self.env["res.users"].with_user(self.user).voiceml_phone_held()
        )
        log = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(
            (log.transferred_by_id, log.transfer_number, log.handoff_target_id),
            (self.user, OTHER_NUMBER, self.env["res.users"]),
        )
        # the consultation's dial ends with its party gone: it is left alone
        self.assertEqual(
            tags(self._action(browser=CONSULT, DialCallStatus="completed")), []
        )
        # both calls ended for the browser
        with self.assertRaisesRegex(UserError, "ended"):
            calls.action_browser_join(CONSULT, session_id=held["id"])

    def test_attended_transfer_in_the_call_to_a_colleague(self):
        colleague = self._colleague(voiceml_phone=CALLER, voiceml_screen=False)
        colleague.voiceml_ring_browser = True
        self.env["voiceml.number"].create(
            {
                "phone": LINE,
                "sid": sid("PN", 69),
                "user_id": self.user.id,
                "record_calls": True,
            }
        )
        parent, child = sid("CA", 121), sid("CA", 122)
        self.post(
            "/voiceml/webhook/number",
            {"CallSid": parent, "From": OTHER_NUMBER, "To": LINE},
        )
        log = self.Call.search([("sid", "=", parent)])
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": parent,
        }
        calls = self.Call.with_user(self.user)
        # the caller is held in the call; the colleague is called beside it
        ticket = calls.action_browser_call(False, False, colleague.id)["ticket"]
        self.post(
            APP,
            {
                "CallSid": CONSULT,
                "From": f"client:{self.identity()}",
                "To": "colleague",
                "Ticket": ticket,
            },
        )
        self._event("in-progress", call=CONSULTED, browser=CONSULT)
        api, updates = self._api({child: leg})
        with api:
            with self.assertRaisesRegex(UserError, "Choose the call"):
                calls.action_browser_join(CONSULT, CONSULT)
            self.assertTrue(calls.action_browser_join(CONSULT, child))
        row = self.Phone.search([("browser_sid", "=", child)])
        self.assertEqual([moved for moved, _body in updates], [CONSULTED, parent])
        room = self._room(updates[0][1])
        # recorded as the part after a blind transfer, for the caller's call
        joined = f"/voiceml/webhook/phone/joined/{row.id}"
        self.assertEqual(
            (room.get("record"), room.get("recordingStatusCallback")),
            ("record-from-start", BASE_URL + joined),
        )
        self.assertEqual(
            (log.transferred_by_id, log.handoff_target_id, log.transfer_number),
            (self.user, colleague, False),
        )
        # the colleague's browser leg now controls the caller
        theirs = self.Phone.search([("browser_sid", "=", CONSULTED)])
        self.assertEqual(
            (theirs.user_id, theirs.state, theirs.other_sid, theirs.remote),
            (colleague, "active", parent, OTHER_NUMBER),
        )
        api, updates = self._api()
        with api:
            self.Call.with_user(colleague).action_browser_hold(CONSULTED)
        self.assertEqual([moved for moved, _body in updates], [parent])
        # the room's recording is kept with the caller's call
        recording = sid("RE", 7)
        self.post(joined, {"RecordingSid": recording, "RecordingStatus": "in-progress"})
        self.assertFalse(log.transfer_recording_sid)
        self.post(joined, {"RecordingSid": recording, "RecordingStatus": "completed"})
        self.assertEqual(log.transfer_recording_sid, recording)

    def test_attended_transfer_to_a_colleague_who_called(self):
        colleague = self._colleague(voiceml_screen=False)
        theirs, child = sid("CA", 141), sid("CA", 142)
        ticket = self.Call.with_user(colleague).action_browser_call(
            False, False, self.user.id
        )["ticket"]
        self.post(
            APP,
            {
                "CallSid": theirs,
                "From": f"client:{self.identity(colleague)}",
                "To": "colleague",
                "Ticket": ticket,
            },
        )
        self._event("in-progress", call=child, browser=theirs)
        row = self._connected()
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": theirs,
        }
        api, updates = self._api({child: leg})
        with api:
            self.assertTrue(
                self.Call.with_user(self.user).action_browser_join(child, BROWSER)
            )
        self.assertEqual([moved for moved, _body in updates], [theirs, LEG])
        self.assertEqual(row.transfer_user_id, colleague)
        log = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(
            (log.handoff_target_id, log.transfer_number), (colleague, False)
        )
        # their call now controls the caller
        self.assertEqual(
            self.Phone.search([("browser_sid", "=", theirs)]).other_sid, LEG
        )

    def test_a_join_records_the_room_under_always(self):
        """The browser leaves both calls: the room records what it recorded."""
        self.company.voiceml_browser_recording = "always"
        row = self._connected()
        self._consulted()
        api, updates = self._api()
        with api:
            self.assertTrue(
                self.Call.with_user(self.user).action_browser_join(CONSULT, BROWSER)
            )
        room = self._room(updates[0][1])
        self.assertEqual(
            (room.get("record"), room.get("recordingStatusCallback")),
            ("record-from-start", f"{BASE_URL}/voiceml/webhook/phone/joined/{row.id}"),
        )

    def test_a_transfer_that_fails_changes_nothing_or_keeps_the_caller(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        consult = self._consulted()
        # the consulted party could not be moved: nothing changed
        api, updates = self._api(refused={CONSULTED})
        with api, self.assertRaises(UserError):
            calls.action_browser_join(CONSULT, BROWSER)
        self.assertEqual(updates, [(CONSULTED, "refused")])
        self.assertEqual((row.state, consult.state), ("active", "active"))
        # the caller could not follow: the consulted party is told, the caller stays
        api, updates = self._api(refused={LEG})
        with api, self.assertLogs(PHONE, "WARNING"):
            self.assertFalse(calls.action_browser_join(CONSULT, BROWSER))
        self.assertEqual(
            [moved for moved, _body in updates], [CONSULTED, LEG, CONSULTED]
        )
        sorry = ET.fromstring(updates[2][1]["Twiml"])
        self.assertEqual(
            [(el.tag, el.text) for el in sorry],
            [("Say", "The transfer could not be completed."), ("Hangup", None)],
        )
        self.assertEqual((row.state, consult.state), ("active", "done"))
        self.assertFalse(self.Call.search([("sid", "=", LEG)]).transferred_by_id)

    # parking

    def _parker(self, login="vml_parker", **values):
        return new_test_user(
            self.env,
            login,
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            **values,
        )

    def test_park_and_pick_up_a_call(self):
        partner = self.env["res.partner"].create(
            {"name": "Called Co", "phone": DESTINATION}
        )
        row = self._connected()
        calls = self.Call.with_user(self.user)
        taker = self._parker()
        slots = self.env["res.users"].with_user(taker).voiceml_phone_parked()
        self.assertEqual(
            [slot["slot"] for slot in slots], [1, 2, 3, 4, 5, 6], "six by default"
        )
        self.assertFalse(any(slot["remote"] for slot in slots))
        with self.assertRaisesRegex(UserError, "no such parking slot"):
            calls.action_browser_park(BROWSER, 7)
        api, updates = self._api()
        with api, patch.object(type(self.env["bus.bus"]), "_sendone") as sent:
            self.assertEqual(
                calls.action_browser_park(BROWSER, 2),
                {"slot": 2, "remote": DESTINATION},
            )
        # every browser phone user of the company is told, the taker too
        told = {call.args[0] for call in sent.call_args_list}
        self.assertLessEqual({self.user, taker}, told)
        ((leg, body),) = updates
        self.assertEqual(leg, LEG, "the other party is moved, not the browser")
        (enqueue,) = ET.fromstring(body["Twiml"])
        namespace = self.identity().rsplit("_", 1)[0]
        self.assertEqual(
            (enqueue.tag, enqueue.text), ("Enqueue", f"{namespace}_park_2")
        )
        wait = f"/voiceml/webhook/phone/park/{row.id}"
        left = f"/voiceml/webhook/phone/unparked/{row.id}"
        self.assertEqual(
            (enqueue.get("waitUrl"), enqueue.get("action")),
            (BASE_URL + wait, BASE_URL + left),
        )
        self.assertEqual(
            (row.state, row.park_slot, row.parked_by_id), ("parked", 2, self.user)
        )
        self.assertIn("parked by", partner.message_ids[0].body)
        # the browser's dial ends with the party gone: it is left alone
        self.assertEqual(
            tags(self._action(DialCallStatus="completed", DialBridged="true")), []
        )
        self.assertEqual(row.state, "parked")
        self.assertEqual(
            tags(self.post(wait, {"CallSid": LEG, "QueueTime": "40"})), ["Say", "Pause"]
        )
        # the slot shows who waits, by name to those who may read the contact
        slot = self.env["res.users"].with_user(taker).voiceml_phone_parked()[1]
        self.assertEqual(
            {k: slot[k] for k in ("slot", "remote", "name", "parked_by", "mine")},
            {
                "slot": 2,
                "remote": DESTINATION,
                "name": "Called Co",
                "parked_by": self.user.name,
                "mine": False,
            },
        )
        # a slot that is taken cannot take another call
        browser, other = sid("CA", 151), sid("CA", 152)
        self.post(APP, self._browser(browser=browser))
        self._event("in-progress", call=other, browser=browser)
        api, updates = self._api()
        with api, self.assertRaisesRegex(UserError, "Slot 2 is taken"):
            calls.action_browser_park(browser, 2)
        self.assertFalse(updates)
        # the first to pick it up wins; the ticket brings the party back
        picked = self.Call.with_user(taker).action_browser_pick_up(2)
        self.assertEqual(picked["remote"], DESTINATION)
        with self.assertRaisesRegex(UserError, "Someone else"):
            calls.action_browser_pick_up(2)
        self.assertEqual(row.user_id, taker)
        # the taker's browser could not start the call: only the taker's own,
        # unused ticket frees the slot, for a colleague at once
        self.assertFalse(calls.action_browser_pick_up_release(2, picked["ticket"]))
        self.assertFalse(
            self.Call.with_user(taker).action_browser_pick_up_release(2, "x" * 32)
        )
        self.assertTrue(
            self.Call.with_user(taker).action_browser_pick_up_release(
                2, picked["ticket"]
            )
        )
        self.assertFalse(row.ticket)
        self.assertEqual(row.state, "parked")
        again = calls.action_browser_pick_up(2)
        self.assertTrue(calls.action_browser_pick_up_release(2, again["ticket"]))
        picked = self.Call.with_user(taker).action_browser_pick_up(2)
        taken = sid("CA", 153)
        response = self.post(
            APP,
            {
                "CallSid": taken,
                "From": f"client:{self.identity(taker)}",
                "Ticket": picked["ticket"],
            },
        )
        (dial,) = ET.fromstring(response.text)
        self.assertEqual(
            (dial.tag, dial[0].tag, dial[0].text),
            ("Dial", "Queue", f"{namespace}_park_2"),
        )
        self.assertEqual(
            (row.state, row.browser_sid, row.other_sid), ("active", taken, LEG)
        )
        log = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(log.user_id, taker, "the taker handles the call now")
        # the party still waits for the taker's leg: a late wait request holds
        # it, and its leaving the queue then does not end the taken call
        self.assertEqual(
            tags(self.post(wait, {"CallSid": LEG, "QueueTime": "100"})), ["Pause"]
        )
        self.assertEqual(
            tags(self.post(left, {"CallSid": LEG, "QueueResult": "leave"})), ["Hangup"]
        )
        self.assertEqual(row.state, "active")
        self.assertIn("picked up by", partner.message_ids[0].body)
        self.assertFalse(
            any(
                s["remote"]
                for s in self.env["res.users"].with_user(taker).voiceml_phone_parked()
            )
        )
        with self.assertRaisesRegex(UserError, "Nobody is parked"):
            self.Call.with_user(taker).action_browser_pick_up(2)
        # the taker controls it as their own call
        api, updates = self._api()
        with api:
            self.Call.with_user(taker).action_browser_hold(taken)
        self.assertEqual([moved for moved, _body in updates], [LEG])
        # the queue's action after the bridge ends: nothing more
        self.assertEqual(
            tags(self.post(left, {"CallSid": LEG, "QueueResult": "bridged"})),
            ["Hangup"],
        )

    def test_a_parked_call_nobody_picks_up_rings_who_parked_it(self):
        self.user.voiceml_screen = False
        row = self._connected()
        api, _updates = self._api()
        with api:
            self.Call.with_user(self.user).action_browser_park(BROWSER, 1)
        wait = f"/voiceml/webhook/phone/park/{row.id}"
        self.assertEqual(
            tags(self.post(wait, {"CallSid": sid("CA", 9)})),
            ["Leave"],
            "only its party",
        )
        with patch(f"{PHONE}.MAX_PARK", timedelta(seconds=-1)):
            self.assertEqual(tags(self.post(wait, {"CallSid": LEG})), ["Leave"])
            with self.assertRaisesRegex(UserError, "Nobody is parked"):
                self.Call.with_user(self._parker()).action_browser_pick_up(1)
        (dial,) = ET.fromstring(
            self.post(
                f"/voiceml/webhook/phone/unparked/{row.id}",
                {"CallSid": LEG, "QueueResult": "leave"},
            ).text
        )
        self.assertEqual(
            (dial.tag, [leg.text for leg in dial]), ("Dial", [AGENT_PHONE])
        )
        self.assertEqual(row.state, "done")
        # a party that hung up while parked frees the slot
        browser, other = sid("CA", 161), sid("CA", 162)
        self.post(APP, self._browser(browser=browser))
        self._event("in-progress", call=other, browser=browser)
        api, _updates = self._api()
        with api:
            self.Call.with_user(self.user).action_browser_park(browser, 1)
        self._event("completed", call=other, browser=browser, CallDuration="9")
        slots = self.env["res.users"].with_user(self.user).voiceml_phone_parked()
        self.assertFalse(slots[0]["remote"])

    def test_parking_slots_are_the_companys(self):
        self.company.voiceml_park_slots = 2
        self.assertEqual(
            len(self.env["res.users"].with_user(self.user).voiceml_phone_parked()), 2
        )
        self.assertEqual(
            self.env["res.users"]
            .with_user(self.user)
            .voiceml_phone_registration()["park_slots"],
            2,
        )
        with self.assertRaises(ValidationError):
            self.company.voiceml_park_slots = 21
        self.company.voiceml_park_slots = 0
        self.assertEqual(
            self.env["res.users"].with_user(self.user).voiceml_phone_parked(), []
        )
        outsider = new_test_user(
            self.env, "vml_park_outsider", groups="base.group_user"
        )
        self.assertEqual(
            self.env["res.users"].with_user(outsider).voiceml_phone_parked(), []
        )
        with self.assertRaises(AccessError):
            self.Call.with_user(outsider).action_browser_pick_up(1)

    def test_conference_start_invite_and_leave(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        conference_sid = sid("CF", 201)
        invited_sid = sid("CA", 202)
        host_sid = sid("CA", 203)
        requests = []
        # the provider has no such participant yet (not joined): the kick is 404
        kick = {"missing": False}

        def handler(request):
            requests.append(request)
            path = request.url.path
            if request.method == "DELETE" and kick["missing"]:
                return json_response({"message": "not found", "code": 20404}, 404)
            if request.method == "POST" and path.endswith(f"/Calls/{LEG}.json"):
                return json_response({"sid": LEG, "status": "in-progress"})
            if request.method == "POST" and path.endswith("/Participants.json"):
                return json_response({"call_sid": invited_sid, "status": "ringing"})
            if request.method == "GET" and path.endswith("/Conferences.json"):
                name = (
                    self.env["voiceml.phone.conference"]
                    .sudo()
                    .search([("user_id", "=", self.user.id)], limit=1)
                    .name
                )
                return json_response(
                    {
                        "conferences": [
                            {
                                "sid": conference_sid,
                                "friendly_name": name,
                                "status": "in-progress",
                            }
                        ]
                    }
                )
            if request.method == "GET" and path.endswith("/Participants.json"):
                return json_response(
                    {
                        "participants": [
                            {
                                "call_sid": host_sid,
                                "status": "connected",
                                "label": "host",
                                "muted": False,
                                "hold": False,
                            }
                        ]
                    }
                )
            if request.method == "DELETE":
                return httpx.Response(204)
            if request.method == "POST" and path.endswith(
                f"/Conferences/{conference_sid}.json"
            ):
                return json_response({"sid": conference_sid, "status": "completed"})
            return json_response({"message": "not found", "code": 20404}, 404)

        with self.mock_api(handler):
            started = calls.action_browser_conference(BROWSER)
            conference = (
                self.env["voiceml.phone.conference"]
                .sudo()
                .browse(started["conference"]["id"])
            )
            self.assertEqual(row.state, "conference")
            self.assertEqual(len(started["ticket"]), 32)
            self.assertEqual(len(conference.participant_ids), 2)
            redirect = next(request for request in requests if request.method == "POST")
            body = form(redirect)
            self.assertIn("Twiml", body)
            document = ET.fromstring(body["Twiml"])
            room = document.find("Dial/Conference")
            self.assertEqual(room.text, conference.name)
            self.assertEqual(room.get("endConferenceOnExit"), "false")
            self.assertEqual(room.get("maxParticipants"), "10")
            self.assertEqual(
                room.get("statusCallback"),
                f"{BASE_URL}/voiceml/webhook/phone/conference/{conference.id}",
            )
            # The host uses the returned single-use ticket to join the same room.
            response = self.post(
                APP,
                {
                    "CallSid": host_sid,
                    "From": f"client:{self.identity()}",
                    "Ticket": started["ticket"],
                },
            )
            room = ET.fromstring(response.text).find("Dial/Conference")
            self.assertEqual(room.text, conference.name)
            self.assertEqual(room.get("endConferenceOnExit"), "true")
            self.assertEqual(row.browser_sid, host_sid)
            self.assertEqual(row.state, "active")
            # A number is invited through the participant REST resource.
            invited = calls.action_browser_conference_invite(
                conference.id, number=OTHER_NUMBER
            )
            participant = conference.participant_ids.filtered(
                lambda participant: participant.call_sid == invited_sid
            )
            self.assertEqual(participant.number, OTHER_NUMBER)
            self.assertEqual(participant.status, "ringing")
            self.assertEqual(len(invited["participants"]), 3)
            invite_request = [
                request
                for request in requests
                if request.method == "POST"
                and request.url.path.endswith("/Participants.json")
            ][-1]
            invite_body = form(invite_request)
            self.assertEqual(invite_body["From"], CALLER)
            self.assertEqual(invite_body["To"], OTHER_NUMBER)
            self.assertEqual(invite_body["EndConferenceOnExit"], "false")
            self.assertTrue(self.Call.search([("sid", "=", invited_sid)]).exists())
            # Participant state is read back from the provider and reconciled.
            state = calls.action_browser_conference_state(conference.id)
            self.assertEqual(state["id"], conference.id)
            self.assertEqual(conference.sid, conference_sid)
            # Removing a participant uses its stable Odoo id; one the room does
            # not have yet is hung up, so that it cannot join unlisted
            kick["missing"] = True
            requests.clear()
            calls.action_browser_conference_remove(conference.id, participant.id)
            self.assertEqual(participant.status, "completed")
            self.assertTrue(
                any(
                    request.method == "POST"
                    and request.url.path.endswith(f"/Calls/{invited_sid}.json")
                    and form(request).get("Status") == "completed"
                    for request in requests
                )
            )
            # and should its leg join all the same, it is put out
            kick["missing"] = False
            requests.clear()
            self.post(
                f"/voiceml/webhook/phone/conference/{conference.id}",
                {
                    "ConferenceSid": conference_sid,
                    "FriendlyName": conference.name,
                    "CallSid": invited_sid,
                    "ParticipantLabel": participant.marker,
                    "StatusCallbackEvent": "participant-join",
                },
            )
            self.assertTrue(
                any(
                    request.method == "DELETE" and invited_sid in request.url.path
                    for request in requests
                ),
                "a removed participant that joins is kicked",
            )
            self.assertEqual(participant.status, "completed")
            self.assertNotIn(
                participant.id,
                [item["id"] for item in conference._data()["participants"]],
                "finished participants leave the live snapshot",
            )
            # Leaving ends the room and every browser row belonging to it.
            self.assertTrue(calls.action_browser_conference_leave(conference.id))
            self.assertEqual(conference.state, "done")
            self.assertEqual(row.state, "done")

    def test_conference_browser_invite_and_host_callback_cleanup(self):
        row = self._connected()
        colleague = self._colleague("vml_conference_colleague", name="Conf Colleague")
        colleague.voiceml_ring_browser = True
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
            conference = (
                self.env["voiceml.phone.conference"]
                .sudo()
                .browse(started["conference"]["id"])
            )
            with patch.object(type(self.env["bus.bus"]), "_sendone") as sent:
                invited = calls.action_browser_conference_invite(
                    conference.id, user_id=colleague.id
                )
        # the invite names its company: a tab in another one leaves it alone
        (payload,) = [
            call.args[2]
            for call in sent.call_args_list
            if call.args[0] == colleague and call.args[2]["kind"] == "invite"
        ]
        self.assertEqual(payload["company_id"], conference.company_id.id)
        invite = self.Phone.search(
            [("conference_id", "=", conference.id), ("user_id", "=", colleague.id)]
        )
        self.assertTrue(invite.conference_invite)
        self.assertEqual(invite.state, "ticket")
        self.assertEqual(
            self.env["res.users"]
            .with_user(colleague)
            .voiceml_phone_registration()["conference_invite"]["id"],
            conference.id,
        )
        self.assertEqual(len(invited["participants"]), 3)
        accepted = self.Call.with_user(colleague).action_browser_conference_accept(
            conference.id
        )
        self.assertEqual(accepted["ticket"], invite.ticket)
        host_sid = sid("CA", 211)
        guest_sid = sid("CA", 212)
        self.post(
            APP,
            {
                "CallSid": host_sid,
                "From": f"client:{self.identity()}",
                "Ticket": started["ticket"],
            },
        )
        response = self.post(
            APP,
            {
                "CallSid": guest_sid,
                "From": f"client:{self.identity(colleague)}",
                "Ticket": accepted["ticket"],
            },
        )
        room = ET.fromstring(response.text).find("Dial/Conference")
        self.assertEqual(room.get("endConferenceOnExit"), "false")
        self.assertEqual(invite.state, "active")
        self.assertEqual(invite.browser_sid, guest_sid)
        # A signed participant-leave event for the host cleans up the whole room.
        self.post(
            f"/voiceml/webhook/phone/conference/{conference.id}",
            {
                "ConferenceSid": sid("CF", 213),
                "FriendlyName": conference.name,
                "StatusCallbackEvent": "participant-leave",
                "CallSid": host_sid,
                "ParticipantLabel": f"host-{conference.id}",
            },
        )
        self.assertEqual(conference.state, "done")
        self.assertEqual(row.state, "done")
        self.assertEqual(invite.state, "done")
        self.assertEqual(
            set(conference.participant_ids.mapped("status")), {"completed"}
        )
        with self.assertRaisesRegex(UserError, "expired"):
            self.Call.with_user(colleague).action_browser_conference_accept(
                conference.id
            )

    def test_conference_callbacks_and_invite_expiry(self):
        row = self._connected()
        colleague = self._colleague("vml_conference_events", name="Event Colleague")
        colleague.voiceml_ring_browser = True
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
            conference = (
                self.env["voiceml.phone.conference"]
                .sudo()
                .browse(started["conference"]["id"])
            )
            calls.action_browser_conference_invite(conference.id, user_id=colleague.id)
        invite = self.Phone.search(
            [("conference_id", "=", conference.id), ("user_id", "=", colleague.id)]
        )
        participant = conference.participant_ids.filtered(
            lambda participant: participant.phone_call_id == invite
        )
        host_sid = sid("CA", 221)
        guest_sid = sid("CA", 222)
        self.post(
            APP,
            {
                "CallSid": host_sid,
                "From": f"client:{self.identity()}",
                "Ticket": started["ticket"],
            },
        )
        accepted = self.Call.with_user(colleague).action_browser_conference_accept(
            conference.id
        )
        self.post(
            APP,
            {
                "CallSid": guest_sid,
                "From": f"client:{self.identity(colleague)}",
                "Ticket": accepted["ticket"],
            },
        )
        callback = f"/voiceml/webhook/phone/conference/{conference.id}"
        common = {
            "ConferenceSid": sid("CF", 224),
            "FriendlyName": conference.name,
            "CallSid": guest_sid,
            "ParticipantLabel": participant.marker,
        }
        self.post(callback, {**common, "StatusCallbackEvent": "participant-join"})
        self.assertEqual(participant.status, "connected")
        self.post(
            callback,
            {**common, "StatusCallbackEvent": "participant-mute", "Muted": "true"},
        )
        self.assertTrue(participant.muted)
        self.post(
            callback,
            {**common, "StatusCallbackEvent": "participant-hold", "Hold": "true"},
        )
        self.assertTrue(participant.hold)
        self.assertEqual(participant.status, "on-hold")
        self.post(callback, {**common, "StatusCallbackEvent": "participant-leave"})
        self.assertEqual(participant.status, "completed")
        self.assertEqual(invite.state, "done", "the guest browser row is cleaned up")
        self.assertEqual(conference.state, "active", "a guest leaving keeps the room")
        self.assertEqual(row.state, "active")
        # Old or repeated callbacks cannot put the departed guest back on the roster.
        for event in (
            {"StatusCallbackEvent": "participant-join"},
            {"StatusCallbackEvent": "participant-hold", "Hold": "true"},
            {"StatusCallbackEvent": "participant-unhold"},
            {"CallStatus": "ringing"},
            {"CallStatus": "in-progress"},
            {"StatusCallbackEvent": "participant-leave", "CallStatus": "ringing"},
            {"CallStatus": "completed"},
        ):
            # a departed guest who "joins" again is put out of the room; here
            # the provider answers that the leg is already gone
            answer = self.mock_api(
                lambda request: json_response(
                    {"code": 20404, "message": "not found"}, 404
                )
            )
            with self.subTest(callback=event), answer as sent:
                self.post(callback, {**common, **event})
                self.assertEqual(participant.status, "completed")
                self.assertEqual(invite.state, "done")
                if event == {"StatusCallbackEvent": "participant-join"}:
                    self.assertTrue(sent, "the stale join is undone at the provider")
                    self.assertTrue(
                        all(guest_sid in str(request.url) for request in sent)
                    )
        self.assertNotIn(
            participant.id, [item["id"] for item in conference._data()["participants"]]
        )
        # A callback for another room cannot change this one.
        self.post(
            callback,
            {
                **common,
                "FriendlyName": "another-room",
                "StatusCallbackEvent": "conference-end",
            },
        )
        self.assertEqual(conference.state, "active")
        # An invitation that was not accepted expires and disappears.
        other = self._colleague("vml_conference_expired", name="Expired Colleague")
        other.voiceml_ring_browser = True
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            calls.action_browser_conference_invite(conference.id, user_id=other.id)
        expired = self.Phone.search(
            [("conference_id", "=", conference.id), ("user_id", "=", other.id)]
        )
        with patch(f"{PHONE}.TICKET_TTL", timedelta(seconds=-1)):
            with self.assertRaisesRegex(UserError, "expired"):
                self.Call.with_user(other).action_browser_conference_accept(
                    conference.id
                )
            # the refusal rolls back; the invitation is ended by the clean-up
            conference._expire_invitations()
        self.assertEqual(expired.state, "done")
        self.assertEqual(
            conference.participant_ids.filtered(
                lambda participant: participant.phone_call_id == expired
            ).status,
            "completed",
        )
        # The host's leave event finishes the room and all its browser rows.
        self.post(
            callback,
            {
                "ConferenceSid": sid("CF", 224),
                "FriendlyName": conference.name,
                "StatusCallbackEvent": "participant-leave",
                "CallSid": host_sid,
                "ParticipantLabel": f"host-{conference.id}",
            },
        )
        self.assertEqual(conference.state, "done")
        self.assertEqual(row.state, "done")
        roster = conference.participant_ids
        self.post(callback, {**common, "StatusCallbackEvent": "conference-end"})
        self.post(
            callback,
            {
                **common,
                "CallSid": sid("CA", 223),
                "ParticipantLabel": "late-provider-leg",
                "StatusCallbackEvent": "participant-join",
            },
        )
        self.assertEqual(conference.participant_ids, roster)
        self.assertEqual(conference.state, "done")

    def test_conference_recording_and_host_only_controls(self):
        self.company.voiceml_browser_recording = "always"
        self._connected()
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
        conference = (
            self.env["voiceml.phone.conference"]
            .sudo()
            .browse(started["conference"]["id"])
        )
        other = self._colleague("vml_conference_other")
        with self.assertRaisesRegex(UserError, "cannot control"):
            self.Call.with_user(other).action_browser_conference_state(conference.id)
        host_sid = sid("CA", 231)
        self.post(
            APP,
            {
                "CallSid": host_sid,
                "From": f"client:{self.identity()}",
                "Ticket": started["ticket"],
            },
        )
        with self.assertRaisesRegex(UserError, "conference controls"):
            calls.action_browser_hold(host_sid)
        recording = sid("RE", 231)
        self.post(
            f"/voiceml/webhook/phone/conference-recording/{conference.id}",
            {"RecordingSid": recording, "RecordingStatus": "completed"},
        )
        call = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(
            (call.conference_recording_sid, call.transfer_recording_sid),
            (recording, False),
        )
        # a transfer recording on the same call keeps its own slot
        transfer = sid("RE", 232)
        self.post(
            "/voiceml/webhook/recording",
            {
                "CallSid": LEG,
                "RecordingSid": transfer,
                "RecordingStatus": "completed",
            },
            query="part=transfer",
        )
        self.assertEqual(
            (call.conference_recording_sid, call.transfer_recording_sid),
            (recording, transfer),
        )

    def test_conference_decline_and_capacity(self):
        row = self._connected()
        colleague = self._colleague("vml_conference_decline", name="Decline Colleague")
        colleague.voiceml_ring_browser = True
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
            conference = (
                self.env["voiceml.phone.conference"]
                .sudo()
                .browse(started["conference"]["id"])
            )
            calls.action_browser_conference_invite(conference.id, user_id=colleague.id)
        invite = self.Phone.search(
            [("conference_id", "=", conference.id), ("user_id", "=", colleague.id)]
        )
        self.assertTrue(
            self.Call.with_user(colleague).action_browser_conference_decline(
                conference.id
            )
        )
        self.assertEqual(invite.state, "done")
        self.assertEqual(conference.state, "active")
        self.assertEqual(
            conference.participant_ids.filtered(
                lambda participant: participant.phone_call_id == invite
            ).status,
            "completed",
        )
        with self.assertRaisesRegex(UserError, "expired"):
            self.Call.with_user(colleague).action_browser_conference_accept(
                conference.id
            )
        # The host and the original party plus eight others fill the room.
        for n in range(8):
            conference._new_participant(
                label=f"Extra {n}", status="connected", call_sid=sid("CA", 300 + n)
            )
        with self.assertRaisesRegex(UserError, "at most 10"):
            calls.action_browser_conference_invite(conference.id, number=OTHER_NUMBER)
        self.assertEqual(row.state, "conference")

    def test_conference_unjoined_host_expires(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
        conference = (
            self.env["voiceml.phone.conference"]
            .sudo()
            .browse(started["conference"]["id"])
        )
        host_sid = sid("CA", 903)
        self.post(
            APP,
            {
                "CallSid": host_sid,
                "From": f"client:{self.identity()}",
                "Ticket": started["ticket"],
            },
        )

        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "GET" and request.url.path.endswith(
                "/Conferences.json"
            ):
                return json_response({"conferences": []})
            return json_response({"sid": LEG, "status": "completed"})

        with (
            patch(
                "odoo.addons.voiceml_connector.models.voiceml_conference.CONFERENCE_JOIN_TTL",
                timedelta(seconds=-1),
            ),
            self.mock_api(handler),
        ):
            self.env["voiceml.phone.conference"]._cron_conference_cleanup()
        self.assertEqual(conference.state, "done")
        self.assertEqual(row.state, "done")
        self.assertTrue(
            any(
                request.method == "POST"
                and request.url.path.endswith(f"/Calls/{LEG}.json")
                and form(request).get("Status") == "completed"
                for request in requests
            ),
            "the original party is hung up even when no room SID resolves",
        )
        self.assertTrue(
            any(
                request.method == "POST"
                and request.url.path.endswith(f"/Calls/{host_sid}.json")
                and form(request).get("Status") == "completed"
                for request in requests
            ),
            "a redeemed host leg which never joined is also hung up",
        )

    def test_a_host_leg_that_never_joined_ends_the_room_at_the_provider(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
        conference = (
            self.env["voiceml.phone.conference"]
            .sudo()
            .browse(started["conference"]["id"])
        )
        host_sid = sid("CA", 904)
        self.post(
            APP,
            {
                "CallSid": host_sid,
                "From": f"client:{self.identity()}",
                "Ticket": started["ticket"],
            },
        )
        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "GET" and request.url.path.endswith(
                "/Conferences.json"
            ):
                return json_response({"conferences": []})
            return json_response({"sid": LEG, "status": "completed"})

        # the host's leg fails before it joins: its <Dial> action comes
        with self.mock_api(handler):
            self._action(browser=host_sid, DialCallStatus="completed")
        self.assertEqual(conference.state, "done")
        self.assertEqual(row.state, "done")
        self.assertTrue(
            any(
                request.method == "POST"
                and request.url.path.endswith(f"/Calls/{LEG}.json")
                and form(request).get("Status") == "completed"
                for request in requests
            ),
            "the other party is not left in a room nobody ends",
        )

    def test_conference_invites_by_sid_and_ends_a_ringing_leg_it_gives_up(self):
        self._connected()
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
        conference = (
            self.env["voiceml.phone.conference"]
            .sudo()
            .browse(started["conference"]["id"])
        )
        conference_sid = sid("CF", 905)
        conference.sid = conference_sid
        invited_sid = sid("CA", 906)
        requests = []

        def handler(request):
            requests.append(request)
            path = request.url.path
            if request.method == "POST" and path.endswith("/Participants.json"):
                return json_response({"call_sid": invited_sid, "status": "ringing"})
            if request.method == "GET" and path.endswith("/Participants.json"):
                # joined members only, as VoiceTel lists them: not the ringing leg
                return json_response({"participants": []})
            return json_response({"sid": invited_sid, "status": "completed"})

        with self.mock_api(handler):
            calls.action_browser_conference_invite(conference.id, number=OTHER_NUMBER)
        (invite,) = [
            request
            for request in requests
            if request.method == "POST"
            and request.url.path.endswith("/Participants.json")
        ]
        self.assertIn(f"/Conferences/{conference_sid}/", invite.url.path)
        participant = conference.participant_ids.filtered(
            lambda item: item.call_sid == invited_sid
        )
        self.assertEqual(participant.status, "ringing")
        requests.clear()
        with (
            patch(
                "odoo.addons.voiceml_connector.models.voiceml_conference.CONFERENCE_JOIN_TTL",
                timedelta(seconds=-1),
            ),
            self.mock_api(handler),
        ):
            calls.action_browser_conference_state(conference.id)
        self.assertTrue(_finished(participant.status))
        self.assertTrue(
            any(
                request.method == "POST"
                and request.url.path.endswith(f"/Calls/{invited_sid}.json")
                and form(request).get("Status") == "completed"
                for request in requests
            ),
            "a ringing leg given up is hung up",
        )

    def test_conference_refresh_ends_provider_before_local_cleanup(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        conference_sid = sid("CF", 242)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
        conference = (
            self.env["voiceml.phone.conference"]
            .sudo()
            .browse(started["conference"]["id"])
        )
        host_sid = sid("CA", 243)
        self.post(
            APP,
            {
                "CallSid": host_sid,
                "From": f"client:{self.identity()}",
                "Ticket": started["ticket"],
            },
        )
        party = conference.participant_ids.filtered(
            lambda participant: participant.call_sid == LEG
        )
        requests = []
        states = []

        def handler(request):
            requests.append(request)
            path = request.url.path
            if request.method == "GET" and path.endswith("/Conferences.json"):
                return json_response(
                    {
                        "conferences": [
                            {
                                "sid": conference_sid,
                                "friendly_name": conference.name,
                                "status": "in-progress",
                            }
                        ]
                    }
                )
            if request.method == "GET" and path.endswith("/Participants.json"):
                return json_response(
                    {
                        "participants": [
                            {
                                "call_sid": LEG,
                                "label": party.marker,
                                "status": "connected",
                                "muted": False,
                                "hold": False,
                            }
                        ]
                    }
                )
            if request.method == "POST" and path.endswith(
                f"/Conferences/{conference_sid}.json"
            ):
                states.append(conference.state)
                return json_response({"sid": conference_sid, "status": "completed"})
            return json_response({"message": "not found"}, 404)

        with (
            patch(
                "odoo.addons.voiceml_connector.models.voiceml_conference.CONFERENCE_JOIN_TTL",
                timedelta(seconds=-1),
            ),
            self.mock_api(handler),
        ):
            calls.action_browser_conference_state(conference.id)
        self.assertEqual(states, ["active"], "the provider is ended before local done")
        self.assertEqual(conference.state, "done")
        self.assertEqual(row.state, "done")
        self.assertTrue(
            any(
                request.method == "POST"
                and request.url.path.endswith(f"/Conferences/{conference_sid}.json")
                for request in requests
            )
        )

    def test_conference_cleanup_does_not_starve_behind_healthy_rooms(self):
        Conference = self.env["voiceml.phone.conference"].sudo()
        healthy = Conference.create(
            {
                "company_id": self.company.id,
                "user_id": self.user.id,
                "name": "healthy-room",
            }
        )
        healthy._new_participant(
            is_host=True,
            joined=True,
            status="connected",
            call_sid=sid("CA", 970),
        )
        needing = Conference.create(
            {
                "company_id": self.company.id,
                "user_id": self.user.id,
                "name": "needing-room",
            }
        )
        needing._new_participant(
            is_host=True,
            joined=False,
            status="connecting",
            call_sid=sid("CA", 971),
        )
        needing._new_participant(
            status="connecting",
            call_sid=sid("CA", 972),
        )

        def handler(request):
            if request.method == "GET" and request.url.path.endswith(
                "/Conferences.json"
            ):
                return json_response({"conferences": []})
            return json_response({"sid": "CA" + "0" * 32, "status": "completed"})

        with (
            patch(
                "odoo.addons.voiceml_connector.models.voiceml_conference.CONFERENCE_JOIN_TTL",
                timedelta(seconds=-1),
            ),
            self.mock_api(handler),
        ):
            Conference._cron_conference_cleanup(limit=1)
        self.assertEqual(healthy.state, "active")
        self.assertEqual(needing.state, "done")

    def test_conference_terminal_status_releases_capacity(self):
        self._connected()
        calls = self.Call.with_user(self.user)
        conference_sid = sid("CF", 241)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
        conference = (
            self.env["voiceml.phone.conference"]
            .sudo()
            .browse(started["conference"]["id"])
        )
        party = conference.participant_ids.filtered(
            lambda participant: participant.call_sid == LEG
        )
        remote_status = "complete"

        def handler(request):
            if request.method == "GET" and request.url.path.endswith(
                "/Conferences.json"
            ):
                return json_response(
                    {
                        "conferences": [
                            {
                                "sid": conference_sid,
                                "friendly_name": conference.name,
                                "status": "in-progress",
                            }
                        ]
                    }
                )
            if request.method == "GET" and request.url.path.endswith(
                "/Participants.json"
            ):
                return json_response(
                    {
                        "participants": [
                            {
                                "call_sid": LEG,
                                "label": party.marker,
                                "status": remote_status,
                                "muted": False,
                                "hold": False,
                            }
                        ]
                    }
                )
            return json_response({"message": "not found"}, 404)

        with self.mock_api(handler):
            calls.action_browser_conference_state(conference.id)
        self.assertEqual(party.status, "completed")
        self.assertNotIn(
            party.id, [item["id"] for item in conference._data()["participants"]]
        )
        remote_status = "connected"
        with self.mock_api(handler):
            calls.action_browser_conference_state(conference.id)
        self.assertEqual(party.status, "completed", "a stale list cannot revive it")
        self.assertEqual(
            conference._event_values("", {"CallStatus": "busy"})["status"],
            "failed",
        )
        self.assertEqual(
            conference._event_values("", {"CallStatus": "no-answer"})["status"],
            "failed",
        )

    def test_conference_expired_invite_releases_capacity(self):
        self._connected()
        colleague = self._colleague(
            "vml_conference_capacity", name="Capacity Colleague"
        )
        colleague.voiceml_ring_browser = True
        calls = self.Call.with_user(self.user)
        with self.mock_api(
            lambda request: json_response({"sid": LEG, "status": "in-progress"})
        ):
            started = calls.action_browser_conference(BROWSER)
            conference = (
                self.env["voiceml.phone.conference"]
                .sudo()
                .browse(started["conference"]["id"])
            )
            for n in range(7):
                conference._new_participant(
                    label=f"Extra {n}",
                    status="connected",
                    joined=True,
                    call_sid=sid("CA", 250 + n),
                )
            calls.action_browser_conference_invite(conference.id, user_id=colleague.id)
        invite = self.Phone.search(
            [("conference_id", "=", conference.id), ("user_id", "=", colleague.id)]
        )
        participant = conference.participant_ids.filtered(
            lambda participant: participant.phone_call_id == invite
        )
        self.assertEqual(len(conference._data()["participants"]), 10)
        with patch(f"{PHONE}.TICKET_TTL", timedelta(seconds=-1)):
            conference._check_capacity()
        self.assertEqual(invite.state, "done")
        self.assertEqual(participant.status, "completed")
        self.assertEqual(len(conference._data()["participants"]), 9)
        conference._new_participant(
            label="One more", status="connected", joined=True, call_sid=sid("CA", 260)
        )
        with self.assertRaisesRegex(UserError, "at most 10"):
            conference._check_capacity()

    def test_a_busy_browser_call_still_answers_its_dial_action(self):
        """A control holding the row past the wait: the leg ends, without an error.

        The answer is run on the browser leg; a 503 would be played to the user
        as the provider's application error.
        """
        row = self._connected()
        with (
            patch(
                "odoo.addons.voiceml_connector.controllers.phone.VoiceMLPhone._wait_for_row",
                return_value=False,
            ),
            self.assertLogs("odoo.addons.voiceml_connector.controllers.phone", "INFO"),
        ):
            response = self._action()
        self.assertEqual((response.status_code, tags(response)), (200, []))
        self.assertEqual(row.state, "active", "left to the control that holds it")

    def test_ticket_redemption_checks_the_row_lock(self):
        row = self.Phone.create(
            {
                "company_id": self.company.id,
                "user_id": self.user.id,
                "direction": "outbound",
                "state": "held",
                "ticket": "q" * 32,
                "ticket_date": fields.Datetime.now(),
                "held_since": fields.Datetime.now(),
                "destination": DESTINATION,
                "caller_id": CALLER,
                "remote": DESTINATION,
                "parent_sid": sid("CA", 901),
                "browser_sid": sid("CA", 900),
                "other_sid": sid("CA", 902),
            }
        )
        identity = self.identity()
        with patch.object(
            type(self.Phone), "try_lock_for_update", return_value=self.Phone.browse()
        ) as lock:
            with self.assertRaises(LockError):
                row._use(self.env, sid("CA", 910), f"client:{identity}")
            lock.assert_called_once()
        self.assertEqual(row.state, "held")
        self.assertEqual(row.ticket, "q" * 32)
        self.assertIsNotNone(row._use(self.env, sid("CA", 910), f"client:{identity}"))
        self.assertIsNone(row._use(self.env, sid("CA", 911), f"client:{identity}"))
        self.assertEqual(row.state, "active")
        self.assertFalse(row.ticket)

    def test_hang_up_a_held_call(self):
        row = self._connected()
        calls = self.Call.with_user(self.user)
        api, updates = self._api()
        with api:
            calls.action_browser_hold(BROWSER)
            self.assertTrue(calls.action_browser_hangup_held(row.id))
        self.assertEqual(updates[-1], (LEG, {"Status": "completed"}))
        self.assertEqual(row.state, "done")
        with self.assertRaisesRegex(UserError, "no longer on hold"):
            calls.action_browser_hangup_held(row.id)

    def test_control_is_the_users_own(self):
        self._connected()
        peer = new_test_user(
            self.env,
            "vml_phone_peer",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        # the provider knows the leg, as the user's: not the peer's to control
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": sid("CA", 99),
        }
        api, updates = self._api({BROWSER: leg})
        with (
            api,
            self.assertLogs(PHONE, "WARNING"),
            self.assertRaisesRegex(UserError, "cannot be controlled"),
        ):
            self.Call.with_user(peer).action_browser_hold(BROWSER)
        self.assertFalse(updates)
        with self.assertRaisesRegex(UserError, "not connected"):
            self.Call.with_user(self.user).action_browser_hold("not-a-sid")

    def test_a_dialed_leg_without_its_first_event_is_found(self):
        self.post(APP, self._browser())
        row = self.Phone.search([])

        def handler(request):
            if request.method == "GET":
                self.assertEqual(request.url.params.get("ParentCallSid"), BROWSER)
                return json_response(
                    {
                        "calls": [{"sid": LEG, "status": "in-progress"}],
                        "next_page_uri": None,
                    }
                )
            return json_response({"sid": LEG, "status": "in-progress"})

        with self.mock_api(handler):
            self.Call.with_user(self.user).action_browser_hold(BROWSER)
        self.assertEqual(row.other_sid, LEG)

    # calls to a user

    def test_the_browser_rings_with_the_phone(self):
        number = self.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 65), "user_id": self.user.id}
        )
        params = {"CallSid": sid("CA", 65), "From": OTHER_NUMBER, "To": LINE}
        root = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertEqual([leg.tag for leg in root[0]], ["Number"])
        self.user.voiceml_ring_browser = True
        number.with_context(voiceml_sync=True).record_calls = True
        (dial,) = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [
                ("Client", self.identity()),
                ("Number", AGENT_PHONE),
            ],
        )
        for leg in dial:
            self.assertEqual(
                leg.get("url"), f"{BASE_URL}/voiceml/webhook/screen/{self.user.id}"
            )
        self.assertEqual(dial.get("record"), "record-from-answer")
        # the browser alone, without screening
        self.user.write({"voiceml_phone": False, "voiceml_screen": False})
        (dial,) = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        ((tag, url),) = [(leg.tag, leg.get("url")) for leg in dial]
        self.assertEqual((tag, url), ("Client", None))
        action = f"/voiceml/webhook/dial/{self.user.id}"
        self.assertEqual(dial.get("action"), BASE_URL + action)
        missed = self.post(
            action, {"CallSid": sid("CA", 65), "DialCallStatus": "no-answer"}
        )
        self.assertIsNotNone(ET.fromstring(missed.text).find("Record"))
        with patch.object(type(number), "_voiceml_open", return_value=False):
            closed = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
            self.assertIsNone(closed.find("Dial"))
        # a company without the phone, or a user without VoiceML, has voicemail
        self.company.voiceml_phone_enabled = False
        voicemail = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertIsNotNone(voicemail.find("Record"))

    def test_the_browser_opt_in_is_company_scoped(self):
        self.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 65), "user_id": self.user.id}
        )
        other = self.env["res.company"].create({"name": "Other"})
        self.user.company_ids += other
        self.user.with_company(other).voiceml_ring_browser = True
        params = {"CallSid": sid("CA", 65), "From": OTHER_NUMBER, "To": LINE}
        root = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertEqual([leg.tag for leg in root[0]], ["Number"])
        self.user.voiceml_ring_browser = True
        self.user.group_ids -= self.env.ref("voiceml_connector.group_voiceml_user")
        root = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertEqual([leg.tag for leg in root[0]], ["Number"])

    def test_a_ring_group_rings_browsers_and_phones(self):
        groups = "base.group_user,voiceml_connector.group_voiceml_user"
        browser_only = new_test_user(
            self.env, "vml_ring_browser", groups=groups, voiceml_screen=False
        )
        phone_only = new_test_user(
            self.env, "vml_ring_phone", groups=groups, voiceml_phone=CALLER
        )
        nowhere = new_test_user(self.env, "vml_ring_nowhere", groups=groups)
        (self.user | browser_only | nowhere).voiceml_ring_browser = True
        nowhere.group_ids -= self.env.ref("voiceml_connector.group_voiceml_user")
        members = self.user | browser_only | phone_only | nowhere
        self.env["voiceml.number"].create(
            {
                "phone": LINE,
                "sid": sid("PN", 66),
                "ring_user_ids": [(6, 0, members.ids)],
            }
        )
        params = {"CallSid": sid("CA", 66), "From": OTHER_NUMBER, "To": LINE}
        (dial,) = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        screen = f"{BASE_URL}/voiceml/webhook/screen/"
        self.assertEqual(
            [(leg.tag, leg.text, leg.get("url")) for leg in dial],
            [
                ("Client", self.identity(), f"{screen}{self.user.id}"),
                ("Number", AGENT_PHONE, f"{screen}{self.user.id}"),
                ("Client", self.identity(browser_only), None),
                ("Number", CALLER, f"{screen}{phone_only.id}"),
            ],
            "the user without VoiceML and without a phone is not rung",
        )
        # without the browser phone, a member reached only there is not either
        self.company.voiceml_phone_enabled = False
        (dial,) = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertEqual([leg.tag for leg in dial], ["Number", "Number"])

    def test_a_ring_group_rings_an_extension(self):
        groups = "base.group_user,voiceml_connector.group_voiceml_user"
        member = new_test_user(
            self.env, "vml_ring_extension", groups=groups, voiceml_screen=False
        )
        extension = self._extension("105", user=member)
        member.sudo().voiceml_extension_id = extension.id
        self.env["voiceml.number"].create(
            {
                "phone": LINE,
                "sid": sid("PN", 66),
                "ring_user_ids": [(6, 0, member.ids)],
            }
        )
        params = {"CallSid": sid("CA", 66), "From": OTHER_NUMBER, "To": LINE}
        (dial,) = ET.fromstring(self.post("/voiceml/webhook/number", params).text)
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [("Sip", "sip:105@sip.example.com")],
        )

    def test_an_agent_hands_off_to_a_browser_only_user(self):
        groups = "base.group_user,voiceml_connector.group_voiceml_user"
        target = new_test_user(
            self.env, "vml_handoff_browser", groups=groups, voiceml_screen=False
        )
        agent = self.env["voiceml.agent"].create(
            {"name": "Desk", "handoff_user_ids": [(6, 0, target.ids)]}
        )
        call = self.Call.create(
            {
                "sid": sid("CA", 67),
                "company_id": self.company.id,
                "direction": "inbound",
                "agent_id": agent.id,
            }
        )
        handoff = {
            "CallSid": call.sid,
            "SessionStatus": "ended",
            "HandoffData": json.dumps({"action": "transfer", "user_id": target.id}),
        }
        path = f"/voiceml/webhook/agent/{agent.id}/done"
        refused = ET.fromstring(self.post(path, handoff).text)
        self.assertEqual([el.tag for el in refused], ["Say", "Hangup"])
        with self.assertRaisesRegex(UserError, "not an available handoff target"):
            self.Call._voiceml_handoff_user(call, target.id, reachable=True)
        target.voiceml_ring_browser = True
        self.assertEqual(
            self.Call._voiceml_handoff_user(call, target.id, reachable=True), target
        )
        (dial,) = ET.fromstring(self.post(path, handoff).text)
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [("Client", self.identity(target))],
        )
        self.assertEqual(call.handoff_target_id, target)

    def test_favorites_of_the_sip_phone_are_named_once_per_user(self):
        users = self.env["res.users"].with_user(self.user)
        self.assertNotIn("favorites_from", users.voiceml_phone_registration())
        legacy = [
            "voiceml.phone.favorites:one.example.com:101",
            "voiceml.phone.favorites:two.example.com:202",
        ]
        self.user.sudo().voiceml_phone_favorites_from = "\n".join(legacy)
        self.assertEqual(users.voiceml_phone_registration()["favorites_from"], legacy)
        with self.assertRaises(AccessError):
            self.user.with_user(self.user).read(["voiceml_phone_favorites_from"])

    def test_hold_an_inbound_call(self):
        parent, child = sid("CA", 91), sid("CA", 92)
        self.Call._voiceml_log(
            self.company, parent, "inbound", OTHER_NUMBER, LINE, user_id=self.user.id
        )
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "from": OTHER_NUMBER,
            "status": "in-progress",
            "parent_call_sid": parent,
        }
        calls = self.Call.with_user(self.user)
        for wrong in (
            {"to": "client:someone_else"},
            {"status": "completed"},
            {"parent_call_sid": None},
            {"account_sid": "AC" + "f" * 32},
        ):
            api, updates = self._api({child: {**leg, **wrong}})
            with (
                api,
                self.assertLogs(PHONE, "WARNING"),
                self.assertRaisesRegex(UserError, "cannot be controlled"),
            ):
                calls.action_browser_hold(child)
            self.assertFalse(updates, wrong)
        api, updates = self._api({child: leg})
        with api:
            held = calls.action_browser_hold(child)
        self.assertEqual(held["remote"], OTHER_NUMBER)
        ((moved, body),) = updates
        self.assertEqual(moved, parent, "the caller is moved; the browser leg drops")
        self.assertEqual(ET.fromstring(body["Twiml"])[0].tag, "Enqueue")
        row = self.Phone.browse(held["id"])
        self.assertEqual((row.direction, row.other_sid), ("inbound", parent))
        # nobody came back: the caller may leave a message
        left = self.post(
            f"/voiceml/webhook/phone/held/{row.id}",
            {"CallSid": parent, "QueueResult": "leave"},
        )
        self.assertIsNotNone(ET.fromstring(left.text).find("Record"))
        self.assertEqual(row.state, "done")
        # the caller is transferred without a caller ID of Odoo's
        child = sid("CA", 93)
        api, updates = self._api({child: leg})
        with api:
            calls.action_browser_transfer(DESTINATION, child)
        row = self.Phone.search([("browser_sid", "=", child)])
        transfer = f"/voiceml/webhook/phone/transfer/{row.id}"
        target = f"number=16313530000&t={row._transfer_token('number=16313530000')}"
        self.assertEqual(updates[0][1]["Url"], f"{BASE_URL}{transfer}?{target}")
        (dial,) = ET.fromstring(
            self.post(transfer, {"CallSid": parent}, query=target).text
        )
        self.assertIsNone(dial.get("callerId"))
        # a caller nobody took is offered the voicemail of the user they called
        missed = ET.fromstring(
            self.post(
                f"/voiceml/webhook/phone/transferred/{row.id}",
                {"CallSid": parent, "DialCallStatus": "no-answer"},
            ).text
        )
        self.assertEqual([el.tag for el in missed], ["Say", "Record"])
        self.assertTrue(missed[0].text.startswith("The person you were transferred to"))
        # the message is left for the user who handled the call
        self.assertEqual(
            self.Call.search([("sid", "=", parent)])._voiceml_voicemail_targets(),
            self.user,
        )

    def _colleague(self, login="vml_colleague", **values):
        return new_test_user(
            self.env,
            login,
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            **values,
        )

    def _extension(
        self, username="101", user=None, domain_name="sip.example.com", company=None
    ):
        company = company or self.env.company
        domain = (
            self.env["voiceml.sip.domain"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "domain_name": domain_name,
                    "sip_registration": True,
                    "company_id": company.id,
                }
            )
        )
        credential_list = (
            self.env["voiceml.sip.credential.list"]
            .with_context(voiceml_sync=True)
            .create(
                {"friendly_name": f"Extensions {domain_name}", "company_id": company.id}
            )
        )
        domain.with_context(voiceml_sync=True).write(
            {
                "register_credential_list_ids": [credential_list.id],
                "call_credential_list_ids": [credential_list.id],
            }
        )
        return (
            self.env["voiceml.sip.credential"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "credential_list_id": credential_list.id,
                    "username": username,
                    "user_id": user.id if user else False,
                }
            )
        )

    def test_extension_ticket_dials_sip_without_exposing_uri(self):
        extension = self._extension("101")
        authorized = self.Call.with_user(self.user).action_browser_call(
            False, False, False, False, extension.id
        )
        self.assertEqual(set(authorized), {"ticket", "to", "extension_id"})
        self.assertEqual(
            (authorized["to"], authorized["extension_id"]), ("101", extension.id)
        )
        row = self.Phone.search([("extension_id", "=", extension.id)])
        self.assertEqual(
            (row.direction, row.colleague_id), ("internal", self.env["res.users"])
        )
        response = self.post(
            APP,
            {
                "CallSid": BROWSER,
                "From": f"client:{self.identity()}",
                "To": "extension",
                "Ticket": authorized["ticket"],
            },
        )
        (dial,) = ET.fromstring(response.text)
        (sip,) = dial
        self.assertEqual((sip.tag, sip.text), ("Sip", "sip:101@sip.example.com"))
        self.assertEqual(dial.get("action"), f"{BASE_URL}{ACTION}")
        log = self.Call.search([("sid", "=", BROWSER)])
        self.assertEqual(
            (log.direction, log.user_id, log.peer_user_id),
            ("internal", self.user, self.env["res.users"]),
        )
        self._event("in-progress", call=LEG, browser=BROWSER)
        self._action(
            browser=BROWSER,
            DialCallSid=LEG,
            DialCallStatus="completed",
            DialBridged="true",
            DialCallDuration="12",
        )
        self.assertEqual(
            self.Phone.search([("browser_sid", "=", BROWSER)]).state, "done"
        )
        self.assertEqual((log.status, log.duration), ("completed", 12))
        self.assertFalse(self.Call.search([("sid", "=", LEG)]))
        found = (
            self.env["voiceml.sip.credential"]
            .with_user(self.user)
            .voiceml_phone_extensions("101")
        )
        self.assertEqual([item["extensionId"] for item in found], [extension.id])

    def test_colleague_rings_preferred_extension(self):
        colleague = self._colleague(voiceml_phone=CALLER, voiceml_screen=False)
        colleague.sudo().write({"voiceml_ring_browser": True})
        extension = self._extension("102", user=colleague)
        colleague.sudo().voiceml_extension_id = extension.id
        ticket = self.Call.with_user(self.user).action_browser_call(
            False, False, colleague.id
        )["ticket"]
        response = self.post(
            APP,
            {
                "CallSid": CONSULT,
                "From": f"client:{self.identity()}",
                "To": "colleague",
                "Ticket": ticket,
            },
        )
        (dial,) = ET.fromstring(response.text)
        self.assertEqual([leg.tag for leg in dial], ["Client", "Sip", "Number"])
        self.assertEqual(dial[1].text, "sip:102@sip.example.com")
        log = self.Call.search([("sid", "=", CONSULT)])
        self.assertEqual(
            (log.direction, log.user_id, log.peer_user_id),
            ("internal", self.user, colleague),
        )

    def test_direct_assigned_extension_logs_its_user(self):
        colleague = self._colleague()
        extension = self._extension("103", user=colleague)
        authorized = self.Call.with_user(self.user).action_browser_call(
            False, False, False, False, extension.id
        )
        response = self.post(
            APP,
            {
                "CallSid": CONSULT,
                "From": f"client:{self.identity()}",
                "To": "extension",
                "Ticket": authorized["ticket"],
            },
        )
        (dial,) = ET.fromstring(response.text)
        self.assertEqual(dial.find("Sip").text, "sip:103@sip.example.com")
        log = self.Call.search([("sid", "=", CONSULT)])
        self.assertEqual(log.peer_user_id, colleague)

    def test_extension_company_is_enforced(self):
        other = self.env["res.company"].create({"name": "Other"})
        extension = self._extension("104", company=other)
        with self.assertRaises(UserError):
            self.Call.with_user(self.user).action_browser_call(
                False, False, False, False, extension.id
            )

    def test_transfer_an_inbound_call_to_a_colleague(self):
        colleague = self._colleague(voiceml_phone=CALLER, voiceml_screen=False)
        colleague.voiceml_ring_browser = True
        number = self.env["voiceml.number"].create(
            {
                "phone": LINE,
                "sid": sid("PN", 68),
                "user_id": self.user.id,
                "record_calls": True,
            }
        )
        partner = self.env["res.partner"].create(
            {"name": "Caller Co", "phone": OTHER_NUMBER}
        )
        parent, child = sid("CA", 101), sid("CA", 102)
        self.post(
            "/voiceml/webhook/number",
            {"CallSid": parent, "From": OTHER_NUMBER, "To": number.phone},
        )
        log = self.Call.search([("sid", "=", parent)])
        self.assertEqual((log.partner_id, log.user_id), (partner, self.user))
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": parent,
        }
        calls = self.Call.with_user(self.user)
        api, updates = self._api({child: leg})
        with api:
            self.assertTrue(
                calls.action_browser_transfer(False, child, user_id=colleague.id)
            )
        row = self.Phone.search([("browser_sid", "=", child)])
        ((moved, body),) = updates
        self.assertEqual(moved, parent)
        target = f"user={colleague.id}"
        target += f"&t={row._transfer_token(target)}"
        self.assertEqual(
            body["Url"], f"{BASE_URL}/voiceml/webhook/phone/transfer/{row.id}?{target}"
        )
        # the colleague is rung like any call to them, and recording goes on
        (dial,) = ET.fromstring(
            self.post(
                f"/voiceml/webhook/phone/transfer/{row.id}",
                {"CallSid": parent},
                query=target,
            ).text
        )
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [("Client", self.identity(colleague)), ("Number", CALLER)],
        )
        self.assertEqual(
            dial.get("action"), f"{BASE_URL}/voiceml/webhook/dial/{colleague.id}"
        )
        self.assertEqual(dial.get("record"), "record-from-answer")
        callback = dial.get("recordingStatusCallback")
        self.assertEqual(
            callback, f"{BASE_URL}/voiceml/webhook/recording?part=transfer"
        )
        # the call says who sent it where; the colleague sees it and its voicemail
        self.assertEqual(
            (log.transferred_by_id, log.handoff_target_id, log.transfer_number),
            (self.user, colleague, False),
        )
        self.assertEqual(log._voiceml_voicemail_targets(), colleague)
        # recording goes on only where it was on: a number routed to a user
        number.with_context(voiceml_sync=True).write(
            {"user_id": False, "ring_user_ids": [(6, 0, self.user.ids)]}
        )
        self.assertFalse(row._recorded())
        number.with_context(voiceml_sync=True).write(
            {"ring_user_ids": [(5,)], "user_id": self.user.id}
        )
        self.assertTrue(row._recorded())
        self.assertEqual(self.Call.with_user(colleague).search([]), log)
        note = partner.message_ids.filtered(lambda m: "transferred by" in m.body)
        self.assertIn(colleague.name, note.body)
        # the first part and the part after the transfer are both kept
        first, second = sid("RE", 1), sid("RE", 2)
        self.post(
            "/voiceml/webhook/recording",
            {"CallSid": parent, "RecordingSid": first, "RecordingStatus": "completed"},
        )
        self.post(
            "/voiceml/webhook/recording",
            {"CallSid": parent, "RecordingSid": second, "RecordingStatus": "completed"},
            query="part=transfer",
        )
        self.assertEqual(
            (log.recording_sid, log.transfer_recording_sid), (first, second)
        )

    def test_access_by_implication_is_access(self):
        """A system administrator has the VoiceML groups through implication."""
        boss = new_test_user(
            self.env,
            "vml_implied",
            name="Ida",
            groups="base.group_system",
            voiceml_phone=OTHER_NUMBER,
        )
        group = self.env.ref("voiceml_connector.group_voiceml_user")
        self.assertNotIn(group, boss.group_ids)
        self.assertTrue(boss.has_group("voiceml_connector.group_voiceml_user"))
        users = self.env["res.users"].with_user(self.user)
        self.assertEqual(
            [
                (line["id"], line["status"])
                for line in users.voiceml_phone_colleagues("ida")
            ],
            [(boss.id, "available")],
        )
        self.assertEqual(
            [line["id"] for line in users.voiceml_phone_colleagues("", [boss.id])],
            [boss.id],
        )
        self._connected()
        api, _updates = self._api()
        with api, patch.object(type(self.env["bus.bus"]), "_sendone") as sent:
            self.Call.with_user(self.user).action_browser_park(BROWSER, 1)
        self.assertIn(
            (boss, "voiceml_phone/parked", {}),
            [call.args for call in sent.call_args_list],
        )

    def test_who_can_take_a_transfer(self):
        reachable = self._colleague("vml_colleague_a", name="Ada", voiceml_phone=CALLER)
        browser = self._colleague("vml_colleague_b", name="Bea")
        browser.voiceml_ring_browser = True
        self._colleague("vml_colleague_c", name="Cy")  # no phone, no browser
        far = self.env["res.company"].create({"name": "Far"})
        self._colleague(
            "vml_colleague_d",
            name="Dee",
            voiceml_phone=CALLER,
            company_id=far.id,
            company_ids=far.ids,
        )
        plain = new_test_user(
            self.env, "vml_colleague_e", name="Eve", groups="base.group_user"
        )
        plain.voiceml_phone = CALLER
        users = self.env["res.users"].with_user(self.user)
        cy = self.env["res.users"].search([("login", "=", "vml_colleague_c")])
        listed = {
            line["id"]: line["status"] for line in users.voiceml_phone_colleagues("")
        }
        self.assertEqual(
            {i: listed.get(i) for i in (reachable.id, browser.id, cy.id, plain.id)},
            {
                reachable.id: "available",
                browser.id: "available",
                cy.id: "unreachable",
                plain.id: None,  # not a VoiceML user
            },
        )
        self.assertNotIn(self.user.id, listed)
        self.assertEqual(
            [line["name"] for line in users.voiceml_phone_colleagues("be")], ["Bea"]
        )
        outsider = new_test_user(self.env, "vml_colleague_x", groups="base.group_user")
        self.assertEqual(
            self.env["res.users"].with_user(outsider).voiceml_phone_colleagues(""), []
        )
        self._connected()
        calls = self.Call.with_user(self.user)
        logins = ("vml_colleague_c", "vml_colleague_d", "vml_colleague_e")
        targets = self.env["res.users"].search([("login", "in", logins)])
        for refused in [*targets.ids, self.user.id, "1", 99999]:
            api, updates = self._api()
            with api, self.assertRaisesRegex(UserError, "cannot take a call"):
                calls.action_browser_transfer(False, BROWSER, user_id=refused)
            self.assertFalse(updates, refused)

    def _messages_api(self, legs, refuse=()):
        """The provider's calls, subscriptions and messages, as one mock."""
        sent = []

        def handler(request):
            parts = request.url.path.split("/Calls/", 1)[1].removesuffix(".json")
            leg, _, resource = parts.partition("/")
            if request.method == "GET":
                return json_response({"sid": leg, **legs[leg]})
            sent.append((leg, resource, form(request)))
            if (leg, resource) in refuse:
                return json_response(refuse[leg, resource], 400)
            answer = {"sid": "KX" + "1" * 32, "call_sid": leg, "uri": "/x.json"}
            return json_response(
                {**answer, "account_sid": ACCOUNT_SID, "date_created": None}, 201
            )

        return self.mock_api(handler), sent

    def _call_between_browsers(self):
        colleague = self._colleague("vml_chat", name="Ada", voiceml_screen=False)
        colleague.voiceml_ring_browser = True
        ticket = self.Call.with_user(self.user).action_browser_call(
            False, False, colleague.id
        )["ticket"]
        me, ada = (f"client:{self.identity(u)}" for u in (self.user, colleague))
        self.post(APP, {"CallSid": BROWSER, "From": me, "Ticket": ticket})
        self._event("in-progress", call=LEG, From=me)
        account = {"account_sid": ACCOUNT_SID, "status": "in-progress"}
        legs = {
            BROWSER: {**account, "from": me, "to": "", "parent_call_sid": None},
            LEG: {**account, "from": me, "to": ada, "parent_call_sid": BROWSER},
        }
        return colleague, legs

    def test_colleagues_exchange_messages_during_their_call(self):
        colleague, legs = self._call_between_browsers()
        subscribe, send = "UserDefinedMessageSubscriptions", "UserDefinedMessages"
        api, sent = self._messages_api(legs)
        with api:
            for _again in range(2):
                self.Call.with_user(self.user).action_browser_messages(BROWSER)
            self.Call.with_user(colleague).action_browser_messages(LEG)
        rows = [
            self.Phone.search([("browser_sid", "=", leg)]) for leg in (BROWSER, LEG)
        ]
        paths = [f"/voiceml/webhook/phone/message/{row.id}" for row in rows]
        self.assertEqual(
            [(leg, what, values["Callback"]) for leg, what, values in sent],
            [
                (BROWSER, subscribe, BASE_URL + paths[0]),
                (LEG, subscribe, BASE_URL + paths[1]),
            ],
        )
        content = {"id": "12345678-a", "text": "<b>Line 2</b> & more"}
        # each browser's message reaches the other's leg, unchanged
        for path, own, other in ((paths[0], BROWSER, LEG), (paths[1], LEG, BROWSER)):
            api, sent = self._messages_api(legs)
            with api:
                self.post(path, {"CallSid": own, "Content": json.dumps(content)})
            ((leg, what, values),) = sent
            self.assertEqual((leg, what), (other, send))
            self.assertEqual(json.loads(values["Content"]), content)
        # nothing else is passed on: another leg, no text, too long, not ours
        api, sent = self._messages_api(legs)
        with api:
            self.post(paths[0], {"CallSid": LEG, "Content": json.dumps(content)})
            for bad in (
                "",
                "[]",
                "{",
                json.dumps({"text": "no id"}),
                json.dumps({**content, "text": ""}),
                json.dumps({**content, "text": "x" * 1001}),
                json.dumps({**content, "id": "<script>"}),
                json.dumps({**content, "text": {"a": 1}}),
            ):
                self.post(paths[0], {"CallSid": BROWSER, "Content": bad})
        self.assertEqual(sent, [])
        self.assertEqual(
            self.post(paths[0], {"CallSid": BROWSER}, signature="x").status_code, 403
        )

    def test_a_message_that_cannot_be_delivered_is_said_so(self):
        _colleague, legs = self._call_between_browsers()
        gone = {"message": "Call is not in the expected state", "code": 21220}
        exists = {"message": "Session already exist with same name", "code": 400}
        api, sent = self._messages_api(
            legs,
            {
                (LEG, "UserDefinedMessages"): gone,
                # the page was reloaded: the leg has its subscription
                (BROWSER, "UserDefinedMessageSubscriptions"): exists,
            },
        )
        with api:
            self.Call.with_user(self.user).action_browser_messages(BROWSER)
            row = self.Phone.search([("browser_sid", "=", BROWSER)])
            self.assertEqual(row.messages_sid, BROWSER)
            self.post(
                f"/voiceml/webhook/phone/message/{row.id}",
                {
                    "CallSid": BROWSER,
                    "Content": json.dumps({"id": "12345678-b", "text": "Hi"}),
                },
            )
        self.assertEqual(sent[-1][0], BROWSER)
        self.assertEqual(json.loads(sent[-1][2]["Content"]), {"failed": "12345678-b"})

    def test_messages_need_two_browsers_and_a_colleague(self):
        _colleague, legs = self._call_between_browsers()
        legs[LEG]["to"] = OTHER_NUMBER
        legs[LEG]["from"] = CALLER
        api, sent = self._messages_api(legs)
        calls = self.Call.with_user(self.user)
        with api, self.assertRaisesRegex(UserError, "on their phone"):
            calls.action_browser_messages(BROWSER)
        self.assertEqual(sent, [])
        self._action(DialCallStatus="completed")
        other = sid("CA", 151)
        self.post(APP, self._browser(browser=other))
        self._event("in-progress", call=sid("CA", 152), browser=other)
        api, sent = self._messages_api(legs)
        with api, self.assertRaisesRegex(UserError, "between two colleagues"):
            calls.action_browser_messages(other)
        self.assertEqual(sent, [])

    def test_call_a_colleague(self):
        colleague = self._colleague(
            "vml_callee", name="Ada", voiceml_phone=OTHER_NUMBER, voiceml_screen=False
        )
        colleague.voiceml_ring_browser = True
        calls = self.Call.with_user(self.user)
        ticket = calls.action_browser_call(False, False, colleague.id)
        self.assertEqual(
            (ticket["to"], ticket["colleague_id"], len(ticket["ticket"])),
            ("Ada", colleague.id, 32),
        )
        row = self.Phone.search([("ticket", "=", ticket["ticket"])])
        self.assertEqual(
            (row.direction, row.colleague_id, row.destination, row.caller_id),
            ("internal", colleague, False, CALLER),
        )
        response = self.post(
            APP,
            {
                "CallSid": BROWSER,
                "From": f"client:{self.identity()}",
                "To": "colleague",
                "Ticket": ticket["ticket"],
            },
        )
        # rung like any call to them, the phone shown the caller's caller ID
        (dial,) = ET.fromstring(response.text)
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [("Client", self.identity(colleague)), ("Number", OTHER_NUMBER)],
        )
        self.assertEqual(dial.get("callerId"), CALLER)
        action = f"/voiceml/webhook/dial/{colleague.id}"
        self.assertEqual(dial.get("action"), BASE_URL + action)
        for leg in dial:
            self.assertEqual(
                (leg.get("statusCallback"), leg.get("statusCallbackEvent")),
                (f"{BASE_URL}{STATUS}", "answered"),
            )
        log = self.Call.search([("sid", "=", BROWSER)])
        self.assertEqual(
            (log.direction, log.user_id, log.peer_user_id, log.from_number),
            ("internal", self.user, colleague, False),
        )
        # the colleague answers in the browser: the call is in progress, that
        # leg is the other party, and both show as on a call
        self._event("in-progress", call=LEG, From=f"client:{self.identity()}")
        self._event("canceled", call=sid("CA", 47))  # the phone leg lost the race
        self.assertEqual(log.status, "in-progress")
        self.assertEqual(row.other_sid, LEG)
        self.assertEqual(
            self.Call.search_count([("sid", "in", [LEG, sid("CA", 47)])]), 0
        )
        busy = self.env["res.users"].browse([self.user.id, colleague.id])
        self.assertEqual(busy._voiceml_on_a_call(self.company), busy)
        # the colleague screening the call hears who calls
        prompt = ET.fromstring(
            self.post(
                f"/voiceml/webhook/screen/{colleague.id}",
                {"CallSid": sid("CA", 46), "ParentCallSid": BROWSER},
            ).text
        )
        self.assertIn(self.user.name, prompt.find("Gather/Say").text)
        # both see it, each from their side
        self.assertEqual(self.Call.with_user(colleague).search([]), log)
        self.post(
            action,
            {
                "CallSid": BROWSER,
                "DialCallStatus": "completed",
                "DialCallDuration": "33",
                "DialBridged": "true",
            },
        )
        self.assertEqual((log.status, log.duration), ("completed", 33))
        mine = self.env["res.users"].with_user(self.user).voiceml_phone_recent()
        theirs = self.env["res.users"].with_user(colleague).voiceml_phone_recent()
        pick = ("direction", "name", "colleague_id", "outcome", "number")
        self.assertEqual(
            {k: mine[0][k] for k in pick},
            {
                "direction": "outbound",
                "name": "Ada",
                "colleague_id": colleague.id,
                "outcome": "answered",
                "number": "",
            },
        )
        self.assertEqual(
            {k: theirs[0][k] for k in pick},
            {
                "direction": "inbound",
                "name": self.user.name,
                "colleague_id": self.user.id,
                "outcome": "answered",
                "number": "",
            },
        )
        # a colleague who did not answer: their voicemail, and their notice
        ticket = calls.action_browser_call(False, False, colleague.id)
        second = sid("CA", 48)
        self.post(
            APP,
            {
                "CallSid": second,
                "From": f"client:{self.identity()}",
                "Ticket": ticket["ticket"],
            },
        )
        missed = ET.fromstring(
            self.post(action, {"CallSid": second, "DialCallStatus": "no-answer"}).text
        )
        self.assertIsNotNone(missed.find("Record"))
        log = self.Call.search([("sid", "=", second)])
        self.assertEqual((log.status, log.missed), ("no-answer", True))
        notice = self.env["mail.message"].search(
            [("subject", "=", "Missed call")], order="id desc", limit=1
        )
        self.assertIn(self.user.name, notice.body)
        self.assertIn(colleague.partner_id, notice.partner_ids)
        self.assertEqual(log._voiceml_voicemail_targets(), colleague)
        theirs = self.env["res.users"].with_user(colleague).voiceml_phone_recent()
        self.assertEqual(theirs[0]["outcome"], "missed")
        # nobody calls themselves, or a colleague who cannot take it
        for refused in (self.user.id, 99999):
            with self.assertRaisesRegex(UserError, "cannot take a call"):
                calls.action_browser_call(False, False, refused)

    def test_a_browser_identity_names_the_colleague(self):
        colleague = self._colleague("vml_identified", name="Bea")
        plain = new_test_user(
            self.env, "vml_identified_plain", groups="base.group_user"
        )
        archived = self._colleague("vml_identified_archived", name="Old")
        archived.active = False
        users = self.env["res.users"].with_user(self.user)
        self.assertEqual(
            users.voiceml_phone_identify(f"client:{self.identity(colleague)}"),
            {"id": colleague.id, "name": "Bea"},
        )
        other = self.env["res.company"].create({"name": "Other"})
        foreign = colleague._voiceml_phone_identity(other)
        namespace = self.identity(colleague).split("_")[1]
        for wrong in (
            foreign,  # another company
            self.identity(colleague).replace(namespace, "0" * 16),  # another database
            f"client:{self.identity(plain)}",  # not a VoiceML user
            f"client:{self.identity(archived)}",  # archived colleague
            "client:odoo_x",
            "+15005550006",
            None,
        ):
            self.assertFalse(users.voiceml_phone_identify(wrong), wrong)

    def test_do_not_disturb_rings_nobody(self):
        colleague = self._colleague("vml_quiet", name="Cy", voiceml_phone=OTHER_NUMBER)
        colleague.voiceml_ring_browser = True
        users = self.env["res.users"].with_user(colleague)
        self.assertNotIn("dnd_until", users.voiceml_phone_registration())
        until = users.voiceml_phone_dnd(60)
        self.assertTrue(until)
        self.assertEqual(users.voiceml_phone_registration()["dnd_until"], until)
        self.assertTrue(colleague._voiceml_dnd())
        self.assertFalse(colleague._voiceml_reachable(self.company))
        self.assertFalse(colleague._voiceml_browser_client(self.company))
        listed = {
            line["id"]: line["status"]
            for line in self.env["res.users"]
            .with_user(self.user)
            .voiceml_phone_colleagues("")
        }
        self.assertEqual(listed[colleague.id], "dnd")
        # a call to them goes to their voicemail; nobody can call or send them one
        number = self.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 71), "user_id": colleague.id}
        )
        root = ET.fromstring(
            self.post(
                "/voiceml/webhook/number",
                {"CallSid": sid("CA", 220), "From": DESTINATION, "To": number.phone},
            ).text
        )
        self.assertIsNone(root.find("Dial"))
        self.assertIsNotNone(root.find("Record"))
        with self.assertRaisesRegex(UserError, "cannot take a call"):
            self.Call.with_user(self.user).action_browser_call(
                False, False, colleague.id
            )
        # the users' own setting, off again
        self.assertFalse(users.voiceml_phone_dnd(False))
        self.assertFalse(colleague._voiceml_dnd())
        self.assertTrue(colleague._voiceml_reachable(self.company))
        for wrong in (0, -5, 24 * 60 + 1, "60"):
            self.assertFalse(users.voiceml_phone_dnd(wrong), wrong)
        # an administrator may set any end; one in the past is no longer in force
        colleague.voiceml_dnd_until = "2000-01-01 00:00:00"
        self.assertFalse(colleague._voiceml_dnd())

    def test_a_colleague_on_a_call_is_busy(self):
        colleague = self._colleague("vml_busy", name="Dee", voiceml_phone=OTHER_NUMBER)
        self.Call.create(
            {
                "sid": sid("CA", 230),
                "company_id": self.company.id,
                "direction": "inbound",
                "status": "in-progress",
                "user_id": colleague.id,
            }
        )
        line = {
            c["id"]: c
            for c in self.env["res.users"]
            .with_user(self.user)
            .voiceml_phone_colleagues("", [colleague.id])
        }[colleague.id]
        self.assertEqual(line["status"], "busy")
        self.assertIn("presence", line)

    def test_a_caller_who_hangs_up_on_hold_is_gone(self):
        parent, child = sid("CA", 95), sid("CA", 96)
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": parent,
        }
        api, _updates = self._api({child: leg})
        with api:
            held = self.Call.with_user(self.user).action_browser_hold(child)
        self.post(
            "/voiceml/webhook/call-status",
            {"CallSid": parent, "CallStatus": "completed"},
        )
        self.assertEqual(self.Phone.browse(held["id"]).state, "done")
        self.assertFalse(
            self.env["res.users"].with_user(self.user).voiceml_phone_held()
        )

    # recording

    def _recorder(self):
        """The provider for recordings: starts, stops, and the audio."""
        made, updates = [], []

        def handler(request):
            path = request.url.path
            if request.method == "POST" and path.endswith("/Recordings.json"):
                rsid = sid("RE", 300 + len(made))
                made.append((path, form(request)))
                return json_response({"sid": rsid, "status": "in-progress"})
            if request.method == "POST":
                updates.append((path.rsplit("/", 1)[-1], form(request)))
                return json_response({"sid": "RE", "status": "stopped"})
            return httpx.Response(200, content=b"audio")

        return self.mock_api(handler), made, updates

    def test_record_on_demand(self):
        self._connected()
        self.company.voiceml_browser_recording = "choice"
        calls = self.Call.with_user(self.user)
        api, made, updates = self._recorder()
        with api:
            self.assertEqual(
                calls.action_browser_recording(BROWSER),
                {
                    "policy": "choice",
                    "recording": False,
                    "automatic": False,
                    "can_record": True,
                },
            )
            state = calls.action_browser_record(BROWSER, True)
            self.assertEqual((state["recording"], state["can_record"]), (True, True))
            calls.action_browser_record(BROWSER, True)  # already recording: once
            calls.action_browser_record(BROWSER, False)
            calls.action_browser_record(BROWSER, True)
            calls.action_browser_record(BROWSER, False)
        self.assertEqual(len(made), 2, "a recording per start")
        path, body = made[0]
        self.assertTrue(path.endswith(f"/Calls/{BROWSER}/Recordings.json"))
        row = self.Phone.search([("parent_sid", "=", BROWSER)])
        callback = f"{BASE_URL}/voiceml/webhook/phone/recording/{row.id}"
        expected = {
            "RecordingStatusCallback": callback,
            "RecordingStatusCallbackMethod": "POST",
            "RecordingChannels": "dual",
        }
        if PROVIDER == "voiceml":  # only where the provider can play the tone
            expected["PlayBeep"] = "true"
        self.assertEqual(body, expected)
        self.assertEqual(
            updates,
            [
                (f"{sid('RE', 300)}.json", {"Status": "stopped"}),
                (f"{sid('RE', 301)}.json", {"Status": "stopped"}),
            ],
        )
        log = self.Call.search([("sid", "=", LEG)])
        self.assertEqual(log.recording_ids.mapped("status"), ["stopped", "stopped"])
        self.assertEqual(log.recording_ids.user_id, self.user)
        # the provider reports each; the job downloads them all
        for n in (300, 301):
            self.post(
                f"/voiceml/webhook/phone/recording/{row.id}",
                {
                    "CallSid": BROWSER,
                    "RecordingSid": sid("RE", n),
                    "RecordingStatus": "completed",
                    "RecordingDuration": "12",
                },
            )
        self.assertEqual(log.recording_ids.mapped("status"), ["completed", "completed"])
        for status in ("in-progress", "stopped", "completed"):
            self.post(
                f"/voiceml/webhook/phone/recording/{row.id}",
                {
                    "CallSid": BROWSER,
                    "RecordingSid": sid("RE", 300),
                    "RecordingStatus": status,
                    "RecordingDuration": "0",
                },
            )
        self.assertEqual(log.recording_ids.mapped("status"), ["completed", "completed"])
        self.assertEqual(log.recording_ids.mapped("duration"), [12, 12])
        api, made, updates = self._recorder()
        with api:
            self.Call._cron_fetch_audio()
        self.assertEqual(
            [audio.raw.content for audio in log.recording_ids.attachment_id],
            [b"audio", b"audio"],
        )
        self.assertEqual(
            set(log.recording_ids.attachment_id.mapped("res_id")), {log.id}
        )
        # the user sees their call's recordings; a colleague does not
        Recordings = self.env["voiceml.call.recording"]
        self.assertEqual(Recordings.with_user(self.user).search([]), log.recording_ids)
        peer = self._colleague("vml_recording_peer")
        self.assertFalse(Recordings.with_user(peer).search([]))
        # a callback for a leg that is not this call's is ignored
        self.post(
            f"/voiceml/webhook/phone/recording/{row.id}",
            {
                "CallSid": sid("CA", 99),
                "RecordingSid": sid("RE", 399),
                "RecordingStatus": "completed",
            },
        )
        self.assertEqual(Recordings.search_count([("sid", "=", sid("RE", 399))]), 0)

    def test_old_recording_leg_after_resume(self):
        for n, state in enumerate(("held", "parked")):
            parent = sid("CA", 400 + n)
            child = sid("CA", 410 + n)
            call = self.Call._voiceml_log(
                self.company,
                parent,
                "inbound",
                OTHER_NUMBER,
                LINE,
                user_id=self.user.id,
            )
            session = self.Phone.create(
                {
                    "user_id": self.user.id,
                    "company_id": self.company.id,
                    "direction": "inbound",
                    "other_sid": parent,
                    "browser_sid": child,
                    "state": state,
                    "held_since": fields.Datetime.now(),
                    "park_slot": 1 if state == "parked" else 0,
                }
            )
            recording = self.env["voiceml.call.recording"]._voiceml_note(
                call, sid("RE", 420 + n), child, self.user
            )
            self.assertEqual(recording.session_id, session)
            session._reissue()
            new_leg = sid("CA", 430 + n)
            session._use(self.env, new_leg, f"client:{self.identity()}")
            self.assertEqual(session.browser_sid, new_leg)
            url = f"/voiceml/webhook/phone/recording/{session.id}"
            params = {
                "CallSid": child,
                "RecordingSid": recording.sid,
                "RecordingStatus": "completed",
                "RecordingDuration": "23",
            }
            self.post(url, dict(params, RecordingSid=sid("RE", 440 + n)))
            self.post(url, dict(params, CallSid=new_leg))
            self.post(url, dict(params, CallSid=sid("CA", 450 + n)))
            self.assertEqual(call.recording_ids, recording)
            self.assertEqual(recording.status, "in-progress")
            self.post(url, params)
            self.assertEqual((recording.status, recording.duration), ("completed", 23))

    def test_recording_off_refuses(self):
        self._connected()
        calls = self.Call.with_user(self.user)
        api, made, _updates = self._recorder()
        with api:
            self.assertEqual(
                calls.action_browser_recording(BROWSER)["can_record"], False
            )
            with self.assertRaisesRegex(UserError, "does not record"):
                calls.action_browser_record(BROWSER, True)
        self.assertFalse(made)

    def test_every_browser_call_recorded(self):
        self.company.voiceml_browser_recording = "always"
        response = self.post(APP, self._browser())
        (dial,) = ET.fromstring(response.text)
        row = self.Phone.search([("parent_sid", "=", BROWSER)])
        callback = f"{BASE_URL}/voiceml/webhook/phone/recording/{row.id}"
        self.assertEqual(
            (dial.get("record"), dial.get("recordingStatusCallback")),
            ("record-from-answer", callback),
        )
        self._event("in-progress")
        calls = self.Call.with_user(self.user)
        api, made, _updates = self._recorder()
        with api:
            state = calls.action_browser_recording(BROWSER)
            self.assertEqual((state["automatic"], state["can_record"]), (True, False))
            with self.assertRaisesRegex(UserError, "cannot be stopped"):
                calls.action_browser_record(BROWSER, False)
        self.assertFalse(made, "the dial records it")
        self.post(
            f"/voiceml/webhook/phone/recording/{row.id}",
            {
                "CallSid": BROWSER,
                "RecordingSid": sid("RE", 310),
                "RecordingStatus": "completed",
            },
        )
        recording = self.Call.search([("sid", "=", LEG)]).recording_ids
        self.assertEqual(
            (recording.sid, recording.automatic, recording.status),
            (sid("RE", 310), True, "completed"),
        )
        # an inbound call answered in the browser is recorded once the panel says so
        parent, child = sid("CA", 311), sid("CA", 312)
        self.Call._voiceml_log(
            self.company, parent, "inbound", OTHER_NUMBER, LINE, user_id=self.user.id
        )
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": parent,
        }
        started = []

        def handler(request):
            path = request.url.path
            if request.method == "GET":
                return json_response({"sid": child, **leg})
            started.append(path)
            return json_response({"sid": sid("RE", 313), "status": "in-progress"})

        with self.mock_api(handler):
            state = calls.action_browser_recording(child)
            again = calls.action_browser_recording(child)
        self.assertEqual((state["automatic"], state["recording"]), (True, True))
        self.assertEqual(again, state)
        self.assertEqual(len(started), 1, "started once")
        self.assertTrue(started[0].endswith(f"/Calls/{child}/Recordings.json"))
        inbound = self.Call.search([("sid", "=", parent)]).recording_ids
        self.assertEqual(
            (inbound.sid, inbound.automatic, inbound.leg_sid),
            (sid("RE", 313), True, child),
        )

    def _video_colleague(self, **values):
        colleague = self._colleague(
            "vml_video_peer",
            name="Ada",
            voiceml_phone=OTHER_NUMBER,
            voiceml_screen=False,
            **values,
        )
        colleague.voiceml_ring_browser = True
        return colleague

    def test_a_video_call_rings_the_browser_and_asks_for_direct_media(self):
        colleague = self._video_colleague()
        self.company.write(
            {"voiceml_phone_video": True, "voiceml_browser_recording": "choice"}
        )
        calls = self.Call.with_user(self.user)
        listed = self.env["res.users"].with_user(self.user).voiceml_phone_colleagues
        registration = (
            self.env["res.users"].with_user(self.user).voiceml_phone_registration()
        )
        if PROVIDER != "voiceml":
            self.assertFalse(registration["video"])
            self.assertFalse(listed("Ada")[0]["video"])
            with self.assertRaises(UserError):
                calls.action_browser_call(False, False, colleague.id, True)
            return
        self.assertTrue(registration["video"])
        self.assertTrue(listed("Ada")[0]["video"])
        ticket = calls.action_browser_call(False, False, colleague.id, True)
        self.assertTrue(ticket["video"])
        app = {"From": f"client:{self.identity()}", "To": "colleague"}
        (dial,) = ET.fromstring(
            self.post(APP, {"CallSid": BROWSER, "Ticket": ticket["ticket"], **app}).text
        )
        (leg,) = dial  # their phone has no picture
        self.assertEqual(leg.tag, "Client")
        self.assertEqual(leg.findtext("Identity"), self.identity(colleague))
        self.assertEqual(
            {item.get("name"): item.get("value") for item in leg.iter("Parameter")},
            {"BypassMedia": "true", "Video": "true"},
        )
        self.assertEqual(dial.get("answerOnBridge"), "true")
        self.assertIsNone(dial.get("record"))
        # the sound does not pass the recorder: neither side may record
        self._event("in-progress", call=LEG, From=f"client:{self.identity()}")
        called = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity(colleague)}",
            "status": "in-progress",
            "parent_call_sid": BROWSER,
        }
        for user, browser in ((self.user, BROWSER), (colleague, LEG)):
            controls = self.Call.with_user(user)
            api, updates = self._api({LEG: called})
            with self.subTest(user=user.login), api:
                state = controls.action_browser_recording(browser)
                self.assertFalse(state["can_record"])
                with self.assertRaises(UserError):
                    controls.action_browser_record(browser)
                self.assertFalse(updates)
        # any other call is dialed as before
        ticket = calls.action_browser_call(False, False, colleague.id)
        self.assertFalse(ticket["video"])
        (dial,) = ET.fromstring(
            self.post(APP, {"CallSid": CONSULT, "Ticket": ticket["ticket"], **app}).text
        )
        self.assertEqual([leg.tag for leg in dial], ["Client", "Number"])
        self.assertFalse(list(dial.iter("Parameter")))
        self.assertIsNone(dial.get("answerOnBridge"))

    def test_no_video_call_where_it_cannot_be_one(self):
        colleague = self._video_colleague()
        calls = self.Call.with_user(self.user)
        with self.assertRaises(UserError):  # off until the company turns it on
            calls.action_browser_call(False, False, colleague.id, True)
        self.company.voiceml_phone_video = True
        with self.assertRaises(UserError):  # not to a number
            calls.action_browser_call(DESTINATION, False, False, True)
        self.company.voiceml_browser_recording = "always"
        self.assertFalse(self.company._voiceml_phone_video())
        with self.assertRaises(UserError):  # every call is recorded
            calls.action_browser_call(False, False, colleague.id, True)
        self.company.voiceml_browser_recording = "off"
        colleague.voiceml_ring_browser = False
        with self.assertRaises(UserError):  # their phone alone rings
            calls.action_browser_call(False, False, colleague.id, True)
        self.assertFalse(self.Phone.search_count([("video", "=", True)]))

    def test_always_survives_hold_and_records_an_internal_call_once(self):
        self.company.voiceml_browser_recording = "always"
        row = self._connected()
        calls = self.Call.with_user(self.user)
        api, _updates = self._api()
        with api:
            calls.action_browser_hold(BROWSER)
        ticket = calls.action_browser_resume(row.id)["ticket"]
        (dial,) = ET.fromstring(
            self.post(
                APP,
                {
                    "CallSid": RESUMED,
                    "From": f"client:{self.identity()}",
                    "Ticket": ticket,
                },
            ).text
        )
        self.assertEqual(dial[0].tag, "Queue")
        self.assertEqual(dial.get("record"), "record-from-answer", "still recorded")
        # an internal call: the caller's <Dial> records it, the colleague's leg not
        colleague = self._colleague("vml_recorded_peer", voiceml_screen=False)
        colleague.voiceml_ring_browser = True
        ticket = calls.action_browser_call(False, False, colleague.id)["ticket"]
        caller_leg, colleague_leg = sid("CA", 330), sid("CA", 331)
        (dial,) = ET.fromstring(
            self.post(
                APP,
                {
                    "CallSid": caller_leg,
                    "From": f"client:{self.identity()}",
                    "Ticket": ticket,
                },
            ).text
        )
        self.assertEqual(dial.get("record"), "record-from-answer")
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity(colleague)}",
            "status": "in-progress",
            "parent_call_sid": caller_leg,
        }
        api, updates = self._api({colleague_leg: leg})
        with api:
            state = self.Call.with_user(colleague).action_browser_recording(
                colleague_leg
            )
        self.assertEqual((state["recording"], state["automatic"]), (True, True))
        self.assertFalse(updates, "no second recording")
        # The colleague sends the caller on to a third colleague. The caller's
        # <Dial> ended with the redirect: the transfer's <Dial> records the rest.
        third = self._colleague("vml_recorded_third", voiceml_screen=False)
        third.voiceml_ring_browser = True
        api, updates = self._api({colleague_leg: leg})
        with api:
            self.Call.with_user(colleague).action_browser_transfer(
                False, colleague_leg, user_id=third.id
            )
        ((moved, body),) = updates
        self.assertEqual(moved, caller_leg)
        route, query = body["Url"].removeprefix(BASE_URL).split("?")
        (dial,) = ET.fromstring(
            self.post(route, {"CallSid": caller_leg}, query=query).text
        )
        self.assertEqual(dial.get("record"), "record-from-answer")
        self.assertEqual(
            dial.get("recordingStatusCallback"),
            f"{BASE_URL}/voiceml/webhook/recording?part=transfer",
        )
        # the third colleague's panel says so, and starts no recording of its own
        third_leg = sid("CA", 332)
        api, updates = self._api(
            {third_leg: {**leg, "to": f"client:{self.identity(third)}"}}
        )
        with api:
            state = self.Call.with_user(third).action_browser_recording(third_leg)
        self.assertEqual((state["recording"], state["automatic"]), (True, True))
        self.assertFalse(updates, "recorded at the transfer's dial")

    def test_a_number_that_records_shows_the_recording(self):
        number = self.env["voiceml.number"].create(
            {
                "phone": LINE,
                "sid": sid("PN", 72),
                "user_id": self.user.id,
                "record_calls": True,
            }
        )
        parent, child = sid("CA", 320), sid("CA", 321)
        self.post(
            "/voiceml/webhook/number",
            {"CallSid": parent, "From": OTHER_NUMBER, "To": number.phone},
        )
        self.company.voiceml_browser_recording = "choice"
        leg = {
            "account_sid": ACCOUNT_SID,
            "to": f"client:{self.identity()}",
            "status": "in-progress",
            "parent_call_sid": parent,
        }
        api, _updates = self._api({child: leg})
        with api:
            state = self.Call.with_user(self.user).action_browser_recording(child)
        self.assertEqual(
            state,
            {
                "policy": "choice",
                "recording": True,
                "automatic": True,
                "can_record": False,
            },
        )

    # the panel

    def test_recent_calls_say_what_became_of_each_call(self):
        partner = self.env["res.partner"].create(
            {"name": "Caller Co", "phone": OTHER_NUMBER}
        )
        peer = self._colleague("vml_recent_peer")

        def log(n, direction, status, **values):
            other = {"from_number": OTHER_NUMBER, "to_number": LINE}
            if direction == "outbound":
                other = {"from_number": CALLER, "to_number": DESTINATION}
            return self.Call.create(
                {
                    "sid": sid("CA", 200 + n),
                    "company_id": self.company.id,
                    "direction": direction,
                    "status": status,
                    "user_id": self.user.id,
                    **other,
                    **values,
                }
            )

        answered = log(1, "inbound", "completed", partner_id=partner.id, duration=42)
        missed = log(2, "inbound", "completed", missed=True)
        voicemail = log(3, "inbound", "completed", voicemail_sid=sid("RE", 9))
        gone = log(4, "inbound", "no-answer")
        placed = log(5, "outbound", "completed")
        busy = log(6, "outbound", "busy")
        ringing = log(7, "outbound", "ringing")
        rang = log(8, "inbound", "completed", user_id=False)
        rang.ring_user_ids = self.user
        handed = log(9, "inbound", "completed", user_id=peer.id)
        handed.handoff_target_id = self.user
        log(10, "inbound", "completed", user_id=peer.id)  # someone else's
        lines = self.env["res.users"].with_user(self.user).voiceml_phone_recent()
        by_id = {line["id"]: line for line in lines}
        self.assertEqual(
            {
                call.id: by_id[call.id]["outcome"]
                for call in (
                    answered,
                    missed,
                    voicemail,
                    gone,
                    placed,
                    busy,
                    ringing,
                    rang,
                    handed,
                )
            },
            {
                answered.id: "answered",
                missed.id: "missed",
                voicemail.id: "voicemail",
                gone.id: "missed",
                placed.id: "answered",
                busy.id: "busy",
                ringing.id: "in_progress",
                rang.id: "answered",
                handed.id: "answered",
            },
        )
        self.assertEqual(len(lines), 9, "only the user's own calls")
        self.assertEqual(
            {
                k: by_id[answered.id][k]
                for k in ("number", "name", "partner_id", "direction", "duration")
            },
            {
                "number": OTHER_NUMBER,
                "name": "Caller Co",
                "partner_id": partner.id,
                "direction": "inbound",
                "duration": 42,
            },
        )
        self.assertEqual(by_id[placed.id]["number"], DESTINATION)
        self.assertEqual([line["id"] for line in lines][0], handed.id, "newest first")
        self.assertEqual(
            len(self.env["res.users"].with_user(self.user).voiceml_phone_recent(3)), 3
        )
        outsider = new_test_user(
            self.env, "vml_recent_outsider", groups="base.group_user"
        )
        self.assertEqual(
            self.env["res.users"].with_user(outsider).voiceml_phone_recent(), []
        )

    def test_a_missed_call_is_marked(self):
        number = self.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 69), "user_id": self.user.id}
        )
        params = {"CallSid": sid("CA", 210), "From": OTHER_NUMBER, "To": number.phone}
        self.post("/voiceml/webhook/number", params)
        call = self.Call.search([("sid", "=", sid("CA", 210))])
        self.assertFalse(call.missed)
        self.post(
            f"/voiceml/webhook/dial/{self.user.id}",
            {"CallSid": call.sid, "DialCallStatus": "no-answer"},
        )
        self.assertTrue(call.missed)
        group = self.env["voiceml.number"].create(
            {
                "phone": "+15005550007",
                "sid": sid("PN", 70),
                "ring_user_ids": [(6, 0, self.user.ids)],
            }
        )
        self.post(
            "/voiceml/webhook/number",
            {"CallSid": sid("CA", 211), "From": OTHER_NUMBER, "To": group.phone},
        )
        self.post(
            f"/voiceml/webhook/ring/dial/{group.id}",
            {"CallSid": sid("CA", 211), "DialCallStatus": "busy"},
        )
        self.assertTrue(self.Call.search([("sid", "=", sid("CA", 211))]).missed)

    # setup

    def test_route_app_points_the_twiml_app_at_odoo(self):
        settings = self.env["res.config.settings"].create({})
        app = self.company.voiceml_phone_app_sid
        with self.mock_api(lambda request: json_response({"sid": app})) as requests:
            result = settings.action_voiceml_phone_route_app()
        self.assertEqual(result["tag"], "display_notification")
        (request,) = requests
        self.assertTrue(request.url.path.endswith(f"/Applications/{app}.json"))
        self.assertEqual(
            form(request),
            {
                "VoiceUrl": f"{BASE_URL}{APP}",
                "VoiceMethod": "POST",
                # the browser legs' own status, which internal calls need
                "StatusCallback": f"{BASE_URL}/voiceml/webhook/call-status",
                "StatusCallbackMethod": "POST",
            },
        )
        # without an app, one is made
        self.company.voiceml_phone_app_sid = False
        made = "AP" + "4" * 32
        with self.mock_api(lambda request: json_response({"sid": made})) as requests:
            settings.action_voiceml_phone_route_app()
        (request,) = requests
        self.assertTrue(request.url.path.endswith("/Applications.json"))
        self.assertEqual(form(request)["VoiceUrl"], f"{BASE_URL}{APP}")
        self.assertEqual(self.company.voiceml_phone_app_sid, made)
        # an app the account no longer has (another provider): a new one
        fresh = "AP" + "5" * 32

        def gone_then_made(request):
            if request.url.path.endswith(f"/Applications/{made}.json"):
                return json_response({"message": "not found", "code": 20404}, 404)
            return json_response({"sid": fresh})

        with self.mock_api(gone_then_made) as requests:
            settings.action_voiceml_phone_route_app()
        self.assertEqual(len(requests), 2)
        self.assertEqual(self.company.voiceml_phone_app_sid, fresh)
        # a SID Odoo would refuse to keep: the new app is removed, not left behind
        self.company.voiceml_phone_app_sid = False
        odd = "AP" + "z" * 32

        def odd_sid(request):
            return json_response({"sid": odd})

        with (
            self.mock_api(odd_sid) as requests,
            self.assertRaisesRegex(UserError, "cannot use"),
        ):
            settings.action_voiceml_phone_route_app()
        self.assertEqual(
            [(r.method, r.url.path.rsplit("/", 1)[-1]) for r in requests],
            [("POST", "Applications.json"), ("DELETE", f"{odd}.json")],
        )
        self.assertFalse(self.company.voiceml_phone_app_sid)
        outsider = new_test_user(self.env, "vml_phone_reader", groups="base.group_user")
        with self.assertRaises(AccessError):
            settings.with_user(outsider).action_voiceml_phone_route_app()
