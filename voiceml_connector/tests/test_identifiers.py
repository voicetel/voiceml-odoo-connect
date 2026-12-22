from odoo.exceptions import ValidationError
from odoo.tests import tagged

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
