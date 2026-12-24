from psycopg2 import IntegrityError
from voiceml.webhooks import compute_signature

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.modules.neutralize import get_neutralization_queries
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from ..tools import client
from .common import ACCOUNT_SID, API_KEY, BASE_URL, VoiceMLCase


@tagged("post_install", "-at_install")
class TestCompany(VoiceMLCase):
    def test_host_follows_provider(self):
        for provider, host, n in (
            ("twilio", "api.twilio.com", 1),
            ("voiceml", "voiceml.voicetel.com", 2),
        ):
            self.company.write(
                {
                    "voiceml_provider": provider,
                    "voiceml_account_sid": "AC" + f"{n}" * 32,
                    "voiceml_api_key": f"key-{n}",
                }
            )
            self.assertEqual(self.company.voiceml_api_host, host)

    def test_a_new_provider_needs_new_credentials(self):
        """The stored SID and key would be sent to the other provider's host."""
        other = "twilio" if self.company.voiceml_provider == "voiceml" else "voiceml"
        with self.assertRaisesRegex(UserError, "of the new voice provider"):
            self.company.voiceml_provider = other
        with self.assertRaisesRegex(UserError, "of the new voice provider"):
            self.env["res.config.settings"].create({"voiceml_provider": other})
        # the form writes them one at a time: all three in one save is a switch
        settings = self.env["res.config.settings"].create(
            {
                "voiceml_provider": other,
                "voiceml_account_sid": "AC" + "9" * 32,
                "voiceml_api_key": "the-new-key",
            }
        )
        settings.execute()
        self.assertEqual(
            (self.company.voiceml_provider, self.company.voiceml_account_sid),
            (other, "AC" + "9" * 32),
        )
        # a company without an account yet chooses freely
        fresh = self.env["res.company"].create({"name": "Fresh"})
        fresh.voiceml_provider = other

    def test_constraints(self):
        for field, value in (
            ("voiceml_account_sid", "AC123"),
            ("voiceml_account_sid", "XX" + "a" * 32),
            ("voiceml_api_host", "https://api.example.com"),
            ("voiceml_api_host", "api.example.com/path"),
            ("voiceml_api_host", "localhost"),
            ("voiceml_relay_url", "https://relay.example.com"),
            ("voiceml_relay_url", "wss://user:pw@relay.example.com"),
            ("voiceml_relay_url", "wss://relay.example.com/?a=1"),
            ("voiceml_llm_url", "http://llm.example.com/v1"),
        ):
            with (
                self.subTest(field=field, value=value),
                self.assertRaises(ValidationError),
            ):
                self.company.write({field: value})
        self.company.write(
            {
                "voiceml_relay_url": "wss://relay.example.com",
                "voiceml_llm_url": "https://llm.example.com/v1",
            }
        )

    @mute_logger("odoo.sql_db")
    def test_account_sid_unique(self):
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env["res.company"].create(
                {"name": "Other", "voiceml_account_sid": ACCOUNT_SID}
            )

    def test_from_account_sid(self):
        Company = self.env["res.company"]
        self.assertEqual(Company._voiceml_from_account_sid(ACCOUNT_SID), self.company)
        for bad in (None, 5, "", "AC" + "z" * 32, ACCOUNT_SID + "x", [ACCOUNT_SID]):
            self.assertFalse(Company._voiceml_from_account_sid(bad))

    def test_signed_url(self):
        self.assertEqual(
            self.company._voiceml_signed_url("/voiceml/webhook/number"),
            "https://odoo.example.com/voiceml/webhook/number",
        )
        self.assertEqual(
            self.company._voiceml_signed_url("/p", "a=1&b=2"),
            "https://odoo.example.com/p?a=1&b=2",
        )
        self.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "http://odoo.example.com"
        )
        self.assertIsNone(self.company._voiceml_signed_url("/p"))

    def test_verify(self):
        url = "https://odoo.example.com/voiceml/webhook/number"
        params = [("AccountSid", ACCOUNT_SID), ("CallSid", "CA" + "1" * 32)]
        good = compute_signature(API_KEY, url, params)
        self.assertTrue(self.company._voiceml_verify(url, params, good))
        self.assertFalse(self.company._voiceml_verify(url, params[:1], good))
        self.assertFalse(self.company._voiceml_verify(url + "?x=1", params, good))
        self.assertFalse(
            self.company._voiceml_verify(
                url, params, compute_signature("other", url, params)
            )
        )
        self.assertFalse(self.company._voiceml_verify(url, params, ""))
        self.assertFalse(self.company._voiceml_verify(url, params, None))
        self.assertFalse(self.company._voiceml_verify(url, params, "A" * 200))
        self.assertFalse(self.company._voiceml_verify(None, params, good))
        self.company.voiceml_api_key = False
        self.assertFalse(self.company._voiceml_verify(url, params, good))

    def test_technical_env(self):
        env = self.company._voiceml_technical_env("user_voiceml_webhook")
        user = self.env.ref("voiceml_connector.user_voiceml_webhook")
        self.assertEqual(env.uid, user.id)
        self.assertFalse(env.su)
        self.assertEqual(env.companies, self.company)
        self.assertFalse(user.active)
        self.assertTrue(user.share)
        self.assertEqual(
            user.group_ids, self.env.ref("voiceml_connector.group_voiceml_webhook")
        )

    def test_new_company_joins_technical_users(self):
        other = self.env["res.company"].create({"name": "Other"})
        user = self.env.ref("voiceml_connector.user_voiceml_webhook")
        self.assertIn(other, user.company_ids)
        self.assertEqual(
            other._voiceml_technical_env("user_voiceml_webhook").companies, other
        )

    def test_settings_admin_company_access_for_conferences_and_sms_reads(self):
        other = self.env["res.company"].create({"name": "Other"})
        companies = self.company | other
        admin = new_test_user(
            self.env,
            "vml_settings_admin",
            groups="base.group_system",
            company_id=self.company.id,
            company_ids=[(6, 0, self.company.ids)],
        )
        Conference = self.env["voiceml.phone.conference"]
        conf_values = {"user_id": admin.id, "name": "Test conference"}
        local = Conference.create({**conf_values, "company_id": self.company.id})
        foreign = Conference.create({**conf_values, "company_id": other.id})
        Participant = self.env["voiceml.phone.conference.participant"]
        SmsRead = self.env["voiceml.sms.read"]
        read_values = {"user_id": admin.id, "number": "+15005550100"}
        scenarios = (
            (
                local,
                foreign,
                {"name": "Changed conference"},
                {"company_id": other.id, "name": "Moved conference"},
                {**conf_values, "company_id": other.id, "name": "New conference"},
            ),
            (
                Participant.create({"conference_id": local.id, "marker": "leg"}),
                Participant.create({"conference_id": foreign.id, "marker": "leg"}),
                {"label": "Changed participant"},
                {"conference_id": foreign.id, "marker": "moved"},
                {"conference_id": foreign.id, "marker": "new"},
            ),
            (
                SmsRead.create({**read_values, "company_id": self.company.id}),
                SmsRead.create({**read_values, "company_id": other.id}),
                {"last_message_id": 42},
                {"company_id": other.id, "number": "+15005550101"},
                {**read_values, "company_id": other.id, "number": "+15005550102"},
            ),
        )
        for own, theirs, changes, move, create_values in scenarios:
            with self.subTest(model=own._name):
                available = (
                    own.browse()
                    .with_user(admin)
                    .with_context(allowed_company_ids=self.company.ids)
                )
                visible = available.search([("id", "in", (own | theirs).ids)])
                self.assertEqual(visible.ids, own.ids)
                denied = available.browse(theirs.id)
                with self.assertRaises(AccessError):
                    denied.read(list(changes))
                with self.assertRaises(AccessError):
                    denied.write(changes)
                with self.assertRaises(AccessError):
                    denied.unlink()
                with self.assertRaises(AccessError), self.cr.savepoint():
                    available.create(create_values)
                visible.write(changes)
                with self.assertRaises(AccessError):
                    visible.write(move)

        admin.sudo().write({"company_ids": [(6, 0, companies.ids)]})
        for own, theirs, changes, move, create_values in reversed(scenarios):
            with self.subTest(model=own._name, companies="both"):
                available = (
                    own.browse()
                    .with_user(admin)
                    .with_context(allowed_company_ids=companies.ids)
                )
                both = available.search([("id", "in", (own | theirs).ids)])
                self.assertEqual(set(both.ids), set((own | theirs).ids))
                allowed = available.browse(theirs.id)
                self.assertEqual(len(allowed.read(list(changes))), 1)
                available.browse(own.id).write(move)
                allowed.unlink()
                available.create(create_values).unlink()

    def test_secrets_hidden(self):
        user = new_test_user(
            self.env,
            "vml_user",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        company = self.company.with_user(user)
        for field in ("voiceml_api_key", "voiceml_llm_key"):
            with self.assertRaises(AccessError):
                company.read([field])
        self.assertEqual(
            company.read(["voiceml_account_sid"])[0]["voiceml_account_sid"], ACCOUNT_SID
        )

    def test_settings(self):
        settings = self.env["res.config.settings"].create({})
        self.assertEqual(settings.voiceml_account_sid, ACCOUNT_SID)
        self.assertEqual(settings.voiceml_api_key, API_KEY)
        settings.voiceml_fetch_prices = True
        settings.execute()
        self.assertTrue(self.company.voiceml_fetch_prices)

    def test_a_users_phone_and_call_preferences_are_their_own(self):
        owner = new_test_user(
            self.env,
            "vml_prefs_owner",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        owner.write({"voiceml_phone": "+15005550006", "voiceml_greeting": "Hi"})
        colleague = new_test_user(
            self.env,
            "vml_prefs_colleague",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        private = [
            "voiceml_phone",
            "voiceml_greeting",
            "voiceml_dnd_until",
            "voiceml_screen",
            "voiceml_ring_timeout",
            "voiceml_caller_id_id",
        ]
        for field in private:
            with self.subTest(field=field), self.assertRaises(AccessError):
                owner.with_user(colleague).read([field])
        # each user reads and writes their own, as in their preferences
        mine = owner.with_user(owner)
        self.assertEqual(
            mine.read(["voiceml_phone"])[0]["voiceml_phone"], "+15005550006"
        )
        mine.write({"voiceml_greeting": "Hello", "voiceml_ring_timeout": 30})
        self.assertEqual(
            (owner.voiceml_greeting, owner.voiceml_ring_timeout), ("Hello", 30)
        )
        # and the preferences form still shows them to the user
        view = self.env.ref("base.view_users_form_simple_modif")
        arch = mine.get_view(view.id)["arch"]
        for field in private:
            self.assertIn(f'name="{field}"', arch, field)

    def test_endpoints_need_a_system_administrator(self):
        manager = new_test_user(
            self.env,
            "vml_erp_manager",
            groups="base.group_user,base.group_erp_manager,"
            "voiceml_connector.group_voiceml_admin",
        )
        company = self.company.with_user(manager)
        company.write({"voiceml_fetch_prices": True})
        for field, value in (
            ("voiceml_api_host", "api.example.com"),
            ("voiceml_llm_url", "https://llm.example.com/v1"),
            ("voiceml_llm_model", "another-model"),
            ("voiceml_relay_url", "wss://relay.example.com"),
            # where call audio goes: whether at all, and as what
            ("voiceml_analyze_calls", True),
            ("voiceml_speech_model", "speech-test"),
        ):
            with (
                self.subTest(field=field),
                self.assertRaisesRegex(AccessError, "system administrators"),
            ):
                company.write({field: value})
            # an unchanged value is not a change
            company.write({field: self.company[field]})
        other = "twilio" if self.company.voiceml_provider == "voiceml" else "voiceml"
        with self.assertRaisesRegex(AccessError, "system administrators"):
            company.write({"voiceml_provider": other})
        with self.assertRaisesRegex(AccessError, "system administrators"):
            self.env["res.company"].with_user(manager).create(
                {"name": "Elsewhere", "voiceml_api_host": "api.example.com"}
            )
        system = new_test_user(
            self.env, "vml_system", groups="base.group_user,base.group_system"
        )
        self.company.with_user(system).write(
            {
                "voiceml_api_host": "api.example.com",
                "voiceml_llm_url": "https://llm.example.com/v1",
                "voiceml_relay_url": "wss://relay.example.com",
            }
        )
        self.assertEqual(self.company.voiceml_api_host, "api.example.com")

    def test_a_neutralized_copy_cannot_reach_the_provider(self):
        """Odoo runs the module's neutralize.sql on a copy of the database."""
        company = self.company.sudo()
        company.write(
            {
                "voiceml_signing_key_sid": "SK" + "a" * 32,
                "voiceml_signing_key_secret": "signing-secret",
                "voiceml_phone_app_sid": "AP" + "b" * 32,
                "voiceml_phone_enabled": True,
                "voiceml_llm_url": "https://llm.example.com/v1",
                "voiceml_llm_key": "llm-key",
                "voiceml_analyze_calls": True,
                "voiceml_fetch_prices": True,
                "voiceml_sip_sync": "hourly",
            }
        )
        url = f"{BASE_URL}/voiceml/webhook/number"
        signature = compute_signature(API_KEY, url, {})
        self.assertTrue(company._voiceml_verify(url, {}, signature))
        self.assertTrue(company._voiceml_phone_configured())
        self.env.flush_all()
        queries = list(get_neutralization_queries(["voiceml_connector"]))
        self.assertTrue(queries, "the module has a neutralize.sql")
        for query in queries:
            self.env.cr.execute(query)
        self.env.invalidate_all()
        self.assertRecordValues(
            company,
            [
                {
                    "voiceml_api_key": False,
                    "voiceml_signing_key_secret": False,
                    "voiceml_llm_key": False,
                    "voiceml_phone_enabled": False,
                    "voiceml_analyze_calls": False,
                    "voiceml_fetch_prices": False,
                    "voiceml_sip_sync": "off",
                    # what is no secret stays, to show what the copy was
                    "voiceml_account_sid": ACCOUNT_SID,
                }
            ],
        )
        # nothing is asked of the provider, no browser registers, no webhook passes
        with self.assertRaisesRegex(UserError, "API key first"):
            with client.client(company):
                self.fail("a client was made without a key")
        self.assertFalse(company._voiceml_phone_configured())
        self.assertFalse(company._voiceml_phone_ready())
        self.assertFalse(company._voiceml_verify(url, {}, signature))
