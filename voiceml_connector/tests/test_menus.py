from xml.etree import ElementTree as ET

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from .common import BASE_URL, VoiceMLHttpCase, sid

LINE = "+15005550006"
CALLER = "+15005550100"


@tagged("post_install", "-at_install")
class TestMenus(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            "vml_menu_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
        )
        cls.submenu = cls.env["voiceml.menu"].create(
            {"name": "Sub", "welcome": "Submenu."}
        )
        cls.menu = cls.env["voiceml.menu"].create(
            {
                "name": "Main",
                "welcome": "Welcome.",
                "invalid": "Try again.",
                "timeout": 6,
                "option_ids": [
                    Command.create(
                        {"digit": "1", "label": "Sales", "user_id": cls.user.id}
                    ),
                    Command.create(
                        {"digit": "2", "label": "Billing", "phone": "+15005550999"}
                    ),
                    Command.create(
                        {"digit": "3", "label": "More", "submenu_id": cls.submenu.id}
                    ),
                    Command.create({"digit": "9", "label": "Bye", "action": "hangup"}),
                ],
            }
        )
        cls.number = cls.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 1), "menu_id": cls.menu.id}
        )

    def call(self, path, **params):
        response = self.post(path, params)
        self.assertEqual(response.status_code, 200, response.text)
        return ET.fromstring(response.content)

    def test_render(self):
        root = self.call(
            "/voiceml/webhook/number", CallSid=sid("CA", 1), From=CALLER, To=LINE
        )
        (gather, again) = root
        self.assertEqual(gather.tag, "Gather")
        # for a caller who presses nothing
        self.assertEqual(
            (again.tag, again.text),
            ("Redirect", f"{BASE_URL}/voiceml/webhook/menu/{self.menu.id}/silent/1"),
        )
        self.assertEqual((gather.get("numDigits"), gather.get("timeout")), ("1", "6"))
        self.assertEqual(
            gather.get("action"), f"{BASE_URL}/voiceml/webhook/menu/{self.menu.id}"
        )
        say = gather[0].text
        self.assertIn("Welcome.", say)
        self.assertIn("Press 1 for Sales.", say)
        self.assertIn("Press 2 for Billing.", say)

    def test_destinations(self):
        path = f"/voiceml/webhook/menu/{self.menu.id}"
        (dial,) = self.call(path, CallSid=sid("CA", 1), Digits="1")
        self.assertEqual(dial.tag, "Dial", "press 1 dials a user")
        (dial,) = self.call(path, CallSid=sid("CA", 1), Digits="2")
        self.assertEqual(dial[0].text, "+15005550999", "press 2 dials a number")
        self.assertEqual(
            dial.get("action"), f"{BASE_URL}/voiceml/webhook/menu/{self.menu.id}/dialed"
        )
        (gather, _again) = self.call(path, CallSid=sid("CA", 1), Digits="3")
        self.assertEqual(gather[0].text, "Submenu.", "press 3 opens the submenu")
        (hangup,) = self.call(path, CallSid=sid("CA", 1), Digits="9")
        self.assertEqual(hangup.tag, "Hangup", "press 9 hangs up")
        (gather, _again) = self.call(path, CallSid=sid("CA", 1), Digits="5")
        self.assertTrue(gather[0].text.startswith("Try again."), "a bad key re-prompts")
        far_company = self.env["res.company"].create({"name": "Far"})
        far = self.env["voiceml.menu"].create(
            {"name": "Far", "welcome": "X", "company_id": far_company.id}
        )
        (hangup,) = self.call(f"/voiceml/webhook/menu/{far.id}", Digits="1")
        self.assertEqual(hangup.tag, "Hangup", "a foreign menu is not reachable")

    def test_a_number_that_does_not_answer_brings_the_menu_back(self):
        path = f"/voiceml/webhook/menu/{self.menu.id}/dialed"
        for params in (
            {"DialCallStatus": "no-answer"},
            {"DialCallStatus": "busy"},
            {"DialCallStatus": "failed"},
            {"DialCallStatus": "completed", "DialBridged": "false"},
        ):
            (gather, _again) = self.call(path, CallSid=sid("CA", 1), **params)
            self.assertEqual(gather.tag, "Gather", params)
            self.assertTrue(
                gather[0].text.startswith("Sorry, that number did not answer."), params
            )
        for params in (
            {"DialCallStatus": "completed", "DialBridged": "true"},
            {"DialCallStatus": "completed"},
            {"DialCallStatus": "canceled"},
        ):
            (hangup,) = self.call(path, CallSid=sid("CA", 1), **params)
            self.assertEqual(hangup.tag, "Hangup", params)
        # another company's menu is never played
        far = self.env["voiceml.menu"].create(
            {
                "name": "Far",
                "welcome": "X",
                "company_id": self.env["res.company"].create({"name": "Far"}).id,
            }
        )
        (hangup,) = self.call(
            f"/voiceml/webhook/menu/{far.id}/dialed", DialCallStatus="busy"
        )
        self.assertEqual(hangup.tag, "Hangup")

    def test_hash_and_star_are_digits(self):
        self.menu.option_ids = [
            Command.create({"digit": "#", "label": "Desk", "user_id": self.user.id}),
            Command.create(
                {"digit": "*", "label": "More", "submenu_id": self.submenu.id}
            ),
        ]
        path = f"/voiceml/webhook/menu/{self.menu.id}"
        (prompt, _again) = self.call(path)
        self.assertIn("Press # for Desk.", prompt[0].text)
        self.assertEqual(prompt.get("finishOnKey"), "")
        self.assertEqual(prompt.get("numDigits"), "1")
        (dial,) = self.call(path, CallSid=sid("CA", 3), Digits="#")
        self.assertEqual(dial.tag, "Dial")
        (submenu, _again) = self.call(path, Digits="*")
        self.assertEqual(submenu[0].text, "Submenu.")
        self.assertEqual(submenu.get("finishOnKey"), "")
        (retry, _again) = self.call(path, Digits="5")
        self.assertEqual(retry.get("finishOnKey"), "")
        self.assertEqual(retry.get("timeout"), "6")

    def test_validation(self):
        with self.assertRaisesRegex(ValidationError, "destination"):
            self.env["voiceml.menu.option"].create(
                {
                    "menu_id": self.menu.id,
                    "digit": "4",
                    "label": "Both",
                    "user_id": self.user.id,
                    "phone": "+15005550999",
                }
            )
        with self.assertRaisesRegex(ValidationError, "0-9"):
            self.env["voiceml.menu.option"].create(
                {
                    "menu_id": self.menu.id,
                    "digit": "a",
                    "label": "Bad",
                    "action": "hangup",
                }
            )
        with self.assertRaisesRegex(ValidationError, "E.164"):
            self.env["voiceml.menu.option"].create(
                {"menu_id": self.menu.id, "digit": "8", "label": "Bad", "phone": "555"}
            )

    @mute_logger("odoo.sql_db")
    def test_one_option_per_key(self):
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env["voiceml.menu.option"].create(
                {
                    "menu_id": self.menu.id,
                    "digit": "1",
                    "label": "Again",
                    "action": "hangup",
                }
            )
        self.env["voiceml.menu.option"].create(
            {
                "menu_id": self.submenu.id,
                "digit": "1",
                "label": "Other menu",
                "action": "hangup",
            }
        )

    def test_destinations_stay_in_the_company(self):
        far = self.env["res.company"].create({"name": "Far"})
        far_menu = self.env["voiceml.menu"].create(
            {"name": "Far", "welcome": "X", "company_id": far.id}
        )
        stranger = new_test_user(
            self.env,
            "vml_menu_stranger",
            groups="base.group_user",
            company_id=far.id,
            company_ids=far.ids,
        )
        Option = self.env["voiceml.menu.option"]
        with self.assertRaisesRegex(ValidationError, "user must belong"):
            Option.create(
                {
                    "menu_id": self.menu.id,
                    "digit": "4",
                    "label": "Stranger",
                    "user_id": stranger.id,
                }
            )
        with self.assertRaisesRegex(ValidationError, "submenu must belong"):
            Option.create(
                {
                    "menu_id": self.menu.id,
                    "digit": "5",
                    "label": "Far",
                    "submenu_id": far_menu.id,
                }
            )
        with self.assertRaisesRegex(ValidationError, "menu's company"):
            self.menu.company_id = far
