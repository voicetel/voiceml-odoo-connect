import base64
import hmac
import json

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import common, new_test_user, tagged


def decode(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


@tagged("post_install", "-at_install")
class TestTwilioRegistration(common.TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write(
            {
                "voiceml_provider": "twilio",
                "voiceml_account_sid": "AC" + "1" * 32,
                "voiceml_twilio_phone_enabled": True,
                "voiceml_twilio_signing_sid": "SK" + "2" * 32,
                "voiceml_twilio_signing_secret": "test-signing-secret",
                "voiceml_twilio_phone_app_sid": "AP" + "3" * 32,
            }
        )
        cls.phone_user = new_test_user(
            cls.env,
            "phone_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )

    def test_token_uses_current_user_and_company(self):
        users = self.env["res.users"].with_user(self.phone_user)
        result = users.voiceml_twilio_registration()
        self.assertEqual(set(result), {"provider", "token"})
        header, payload, signature = result["token"].split(".")
        self.assertEqual(json.loads(decode(header))["cty"], "twilio-fpa;v=1")
        claims = json.loads(decode(payload))
        self.assertEqual(claims["sub"], self.company.voiceml_account_sid)
        self.assertEqual(claims["exp"] - claims["iat"], 300)
        self.assertEqual(
            claims["grants"]["voice"]["outgoing"]["application_sid"],
            self.company.voiceml_twilio_phone_app_sid,
        )
        self.assertTrue(
            claims["grants"]["identity"].endswith(
                f"_{self.company.id}_{self.phone_user.id}"
            )
        )
        self.assertEqual(
            decode(signature),
            hmac.digest(
                b"test-signing-secret", f"{header}.{payload}".encode(), "sha256"
            ),
        )
        with self.assertRaises(AccessError):
            self.company.with_user(self.phone_user).read(
                ["voiceml_twilio_signing_secret"]
            )

    def test_no_token_for_unauthorized_or_unconfigured_company(self):
        outsider = new_test_user(self.env, "no_phone_user", groups="base.group_user")
        self.assertEqual(outsider.with_user(outsider).voiceml_twilio_registration(), {})
        other = self.env["res.company"].create(
            {"name": "Other", "voiceml_provider": "twilio"}
        )
        self.phone_user.company_ids += other
        users = self.env["res.users"].with_user(self.phone_user).with_company(other)
        self.assertEqual(users.voiceml_twilio_registration(), {"provider": "twilio"})
        other.voiceml_provider = "voiceml"
        self.assertEqual(users.voiceml_twilio_registration(), {})

    def test_sid_validation_and_disable_toggle(self):
        with self.assertRaises(ValidationError):
            self.company.write({"voiceml_twilio_signing_sid": "BAD"})
        with self.assertRaises(ValidationError):
            self.company.write({"voiceml_twilio_phone_app_sid": "BAD"})
        self.company.voiceml_twilio_phone_enabled = False
        users = self.env["res.users"].with_user(self.phone_user)
        self.assertEqual(users.voiceml_twilio_registration(), {"provider": "twilio"})
