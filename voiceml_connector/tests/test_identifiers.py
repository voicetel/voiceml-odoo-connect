from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import new_test_user, tagged

from .common import ACCOUNT_SID, VoiceMLCase, sid


@tagged("post_install", "-at_install")
class TestIdentifiers(VoiceMLCase):
    def test_account_sid_rejects_trailing_newline(self):
        Company = self.env["res.company"]
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.company.voiceml_account_sid = ACCOUNT_SID + "\n"
        self.assertFalse(Company._voiceml_from_account_sid(ACCOUNT_SID + "\n"))

    def test_number_identity_rejects_trailing_newline(self):
        number = self.env["voiceml.number"].create(
            {"phone": "+15005550006", "sid": sid("PN", 1)}
        )
        for values in (
            {"phone": "+15005550006\n"},
            {"sid": sid("PN", 1) + "\n"},
        ):
            with (
                self.subTest(values=values),
                self.assertRaises(ValidationError),
                self.env.cr.savepoint(),
            ):
                number.write(values)

    def test_call_log_rejects_sid_trailing_newline(self):
        Call = self.env["voiceml.call"]
        call = Call._voiceml_log(
            self.company,
            sid("CA", 1) + "\n",
            "inbound",
            "+15005550100",
            "+15005550006",
        )
        self.assertFalse(call)
        self.assertFalse(Call.search([]))

    def test_user_phone_rejects_trailing_newline(self):
        user = new_test_user(
            self.env,
            "vml_newline",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        # the user's own preference, which an RPC writes without the form
        for record in (user, user.with_user(user)):
            with (
                self.subTest(uid=record.env.uid),
                self.assertRaises(ValidationError),
                self.env.cr.savepoint(),
            ):
                record.write({"voiceml_phone": "+15005550006\n"})
        self.assertFalse(user.voiceml_phone)

    def test_caller_id_rejects_trailing_newline(self):
        CallerId = self.env["voiceml.caller.id"]
        caller_id = CallerId.create({"phone": "+15005550006"})
        # a number that can be formatted is, when it is written as when created
        caller_id.write({"phone": "+1 (631) 353-0000\n"})
        self.assertEqual(caller_id.phone, "+16313530000")
        self.assertEqual(
            CallerId.create({"phone": "+1 216 528 0911\n"}).phone, "+12165280911"
        )
        # one that cannot is checked as it is
        with patch.object(type(CallerId), "_phone_format", return_value=False):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                caller_id.write({"phone": "+15005550007\n"})
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                CallerId.create({"phone": "+15005550007\n"})
        self.assertEqual(caller_id.phone, "+16313530000")

    def test_menu_option_rejects_phone_trailing_newline(self):
        menu = self.env["voiceml.menu"].create({"name": "Main", "welcome": "Hello"})
        values = {"menu_id": menu.id, "digit": "1", "label": "Sales"}
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env["voiceml.menu.option"].create(
                {**values, "phone": "+15005550006\n"}
            )
        option = self.env["voiceml.menu.option"].create(
            {**values, "phone": "+15005550006"}
        )
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            option.phone = "+15005550007\n"
