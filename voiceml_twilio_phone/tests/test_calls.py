from datetime import timedelta
from unittest.mock import patch
from xml.etree import ElementTree as ET

import httpx

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.voiceml_connector.tests.common import (
    BASE_URL,
    VoiceMLHttpCase,
    json_response,
    sid,
)

# the platform's dedicated test numbers
DESTINATION = "+16313530000"
OTHER_NUMBER = "+12165280911"
CALLER = "+18029886911"
AGENT_PHONE = "+12165285911"
APP = "/voiceml/webhook/twilio/app"
STATUS = "/voiceml/webhook/twilio/status"
ACTION = "/voiceml/webhook/twilio/dial"
BROWSER, LEG = sid("CA", 41), sid("CA", 42)


def tags(response):
    return [verb.tag for verb in ET.fromstring(response.text)]


@tagged("post_install", "-at_install")
class TestTwilioCalls(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write(
            {
                "voiceml_provider": "twilio",
                "voiceml_twilio_phone_enabled": True,
                "voiceml_twilio_signing_sid": "SK" + "2" * 32,
                "voiceml_twilio_signing_secret": "test-signing-secret",
                "voiceml_twilio_phone_app_sid": "AP" + "3" * 32,
            }
        )
        groups = "base.group_user,voiceml_connector.group_voiceml_user"
        if "crm.lead" in cls.env:
            groups += ",sales_team.group_sale_salesman"
        cls.user = new_test_user(
            cls.env,
            "vml_twilio_agent",
            groups=groups,
            voiceml_phone=AGENT_PHONE,
        )
        cls.caller_id = cls.env["voiceml.caller.id"].create(
            {"phone": CALLER, "kind": "external"}
        )
        cls.caller_id.write({"state": "validated", "is_default": True})
        cls.Ticket = cls.env["voiceml.twilio.call"]
        cls.Call = cls.env["voiceml.call"]

    def _ticket(self, number=DESTINATION, lead_id=False):
        return self.Call.with_user(self.user).action_twilio_browser_call(
            number, lead_id
        )

    def _browser(self, number=DESTINATION, lead_id=False, browser=BROWSER, **overrides):
        """What the browser leg sends to the TwiML App."""
        params = {
            "CallSid": browser,
            "From": f"client:{self.user._voiceml_twilio_identity(self.company)}",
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

    def test_ticket_authorizes_one_destination(self):
        ticket = self._ticket("+1 631-353-0000")
        self.assertEqual(ticket["to"], DESTINATION)
        self.assertEqual(len(ticket["ticket"]), 32)
        self.assertEqual(
            set(ticket), {"ticket", "to"}, "nothing about the caller ID travels"
        )
        row = self.Ticket.sudo().search([])
        self.assertEqual(
            (row.destination, row.caller_id, row.user_id, row.company_id),
            (DESTINATION, CALLER, self.user, self.company),
        )
        self.assertFalse(row.parent_sid or row.call_sid or row.record_model_id)
        # tickets hold who is about to call whom: system administrators only
        with self.assertRaises(AccessError):
            self.Ticket.with_user(self.user).check_access("read")
        boss = new_test_user(self.env, "vml_twilio_boss", groups="base.group_system")
        self.assertEqual(self.Ticket.with_user(boss).search_count([]), 1)
        with self.assertRaisesRegex(UserError, "valid phone"):
            self._ticket("abc")
        outsider = new_test_user(
            self.env, "vml_twilio_outsider", groups="base.group_user"
        )
        with self.assertRaises(AccessError):
            self.Call.with_user(outsider).action_twilio_browser_call(DESTINATION)

    def test_ticket_needs_the_transport_and_a_caller_id(self):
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
            self.Ticket.sudo().search([]).caller_id,
            CALLER,
            "a caller ID that is no longer validated gives way to the default",
        )
        self.caller_id.write({"state": "new", "is_default": False})
        with self.assertRaisesRegex(UserError, "choose a caller ID"):
            self._ticket()
        self.company.voiceml_twilio_phone_enabled = False
        self.assertFalse(
            self.Call.with_user(self.user).action_twilio_browser_call(DESTINATION)
        )
        self.company.write(
            {"voiceml_twilio_phone_enabled": True, "voiceml_provider": "voiceml"}
        )
        self.assertFalse(self._ticket())
        self.company.write(
            {"voiceml_provider": "twilio", "voiceml_twilio_phone_app_sid": False}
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
        row = self.Ticket.sudo().search([])
        self.assertEqual(row.parent_sid, BROWSER)
        self.assertFalse(
            self.Call.search([]), "nothing is logged before the provider dials"
        )

    def test_app_request_refuses_what_it_should(self):
        refusals = (
            {"Ticket": "x" * 32},
            {"Ticket": "short"},
            {"From": "client:someone_else"},
            {"From": self.user._voiceml_twilio_identity(self.company)},
            {"CallSid": "not-a-sid"},
        )
        with self.assertLogs("odoo.addons.voiceml_twilio_phone", "WARNING") as logs:
            for overrides in refusals:
                response = self.post(APP, self._browser(**overrides))
                self.assertEqual(
                    (response.status_code, tags(response)), (200, ["Hangup"]), overrides
                )
        self.assertEqual(len(logs.output), len(refusals))
        self.assertFalse(self.Ticket.sudo().search([("parent_sid", "!=", False)]))
        self.assertEqual(
            self.post(
                APP,
                {"CallSid": BROWSER, "From": "client:x", "Ticket": "x" * 32},
                signature="",
            ).status_code,
            403,
        )

    def test_ticket_is_used_once_and_expires(self):
        params = self._browser()
        self.assertEqual(tags(self.post(APP, params)), ["Dial"])
        with self.assertLogs("odoo.addons.voiceml_twilio_phone", "WARNING") as logs:
            self.assertEqual(tags(self.post(APP, params)), ["Hangup"])
        self.assertEqual(len(logs.output), 1)
        # a ticket that sat unused is refused after two minutes
        self.Ticket.sudo().search([]).unlink()
        params = self._browser()
        with (
            self.assertLogs("odoo.addons.voiceml_twilio_phone", "WARNING") as logs,
            patch(
                "odoo.addons.voiceml_twilio_phone.models.twilio_phone.TICKET_TTL",
                timedelta(seconds=-1),
            ),
        ):
            self.assertEqual(tags(self.post(APP, params)), ["Hangup"])
        self.assertEqual(len(logs.output), 1)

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
        row = self.Ticket.sudo().search([])
        self.assertEqual((row.call_sid, row.done), (LEG, False))
        self._event("ringing")
        self._event("in-progress")
        self.assertEqual(call.status, "in-progress")
        self.assertEqual(self._event("completed", CallDuration="42").status_code, 204)
        self.assertEqual((call.status, call.duration), ("completed", 42))
        self.assertTrue(row.done)
        # a repeated or late event changes nothing and logs nothing more
        self._event("completed", CallDuration="99")
        self._event("initiated")
        self.assertEqual((call.status, call.duration), ("completed", 42))
        self.assertEqual(self.Call.search_count([]), 1)
        # another leg under the same browser leg is not this call
        self._event("ringing", call=sid("CA", 43))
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
        self.assertTrue(self.Ticket.sudo().search([]).done)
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
        self.assertEqual(len(lead.message_ids.filtered(lambda m: "42 s" in m.body)), 1)
        # a lead whose number was not dialed is not the record of the call
        browser, call = sid("CA", 71), sid("CA", 72)
        self.post(APP, self._browser(OTHER_NUMBER, lead.id, browser=browser))
        self._event("completed", call=call, browser=browser, To=OTHER_NUMBER)
        self.assertFalse(self.Call.search([("sid", "=", call)]).record_model_id)

    def test_route_app_sets_the_twiml_app_voice_url(self):
        settings = self.env["res.config.settings"].create({})
        app = self.company.voiceml_twilio_phone_app_sid
        with self.mock_api(lambda request: json_response({"sid": app})) as requests:
            result = settings.action_voiceml_twilio_route_app()
        self.assertEqual(result["tag"], "display_notification")
        (request,) = requests
        self.assertTrue(request.url.path.endswith(f"/Applications/{app}.json"))
        self.assertEqual(
            dict(httpx.QueryParams(request.content.decode())),
            {"VoiceUrl": f"{BASE_URL}{APP}", "VoiceMethod": "POST"},
        )
        outsider = new_test_user(
            self.env, "vml_twilio_reader", groups="base.group_user"
        )
        with self.assertRaises(AccessError):
            settings.with_user(outsider).action_voiceml_twilio_route_app()
        self.company.voiceml_twilio_phone_app_sid = False
        with self.assertRaisesRegex(UserError, "Set the Twilio browser transport"):
            settings.action_voiceml_twilio_route_app()
