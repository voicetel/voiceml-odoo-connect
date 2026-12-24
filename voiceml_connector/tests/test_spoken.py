from unittest.mock import patch
from xml.etree import ElementTree as ET

from odoo import Command
from odoo.tests import new_test_user, tagged

from ..tools.spoken import spoken_tag
from .common import VoiceMLHttpCase, sid

LINE = "+15005550006"
EMPTY_LINE = "+15005550007"
GROUP_LINE = "+15005550008"
CALLER = "+15005550100"


@tagged("post_install", "-at_install")
class TestSpokenLanguage(VoiceMLHttpCase):
    """Callers hear the company's spoken language: its prompts and its voice."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for code in ("fr_FR", "es_MX", "ja_JP"):
            cls.env["res.lang"]._activate_lang(code)
        cls.company.partner_id.lang = "en_US"
        cls.user = new_test_user(
            cls.env,
            "vml_spoken_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
        )
        cls.unreachable = new_test_user(
            cls.env,
            "vml_spoken_unreachable",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        # made while the company speaks English: the English defaults stored
        cls.menu = cls.env["voiceml.menu"].create(
            {
                "name": "Main",
                "option_ids": [
                    Command.create(
                        {"digit": "1", "label": "Ventes", "user_id": cls.user.id}
                    )
                ],
            }
        )
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.number = Number.create(
            {"phone": LINE, "sid": sid("PN", 1), "menu_id": cls.menu.id}
        )
        cls.empty = Number.create({"phone": EMPTY_LINE, "sid": sid("PN", 2)})
        cls.group = Number.create(
            {
                "phone": GROUP_LINE,
                "sid": sid("PN", 3),
                "ring_user_ids": [Command.set(cls.unreachable.ids)],
            }
        )

    def inbound(self, line=LINE, n=1):
        response = self.post(
            "/voiceml/webhook/number",
            {"CallSid": sid("CA", n), "From": CALLER, "To": line},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return ET.fromstring(response.content)

    def menu_say(self, n=1):
        gather = self.inbound(n=n)[0]
        self.assertEqual(gather.tag, "Gather")
        return gather[0]

    def test_voice_language_tags(self):
        for code, tag in (
            ("fr_FR", "fr-FR"),
            ("fr_BE", "fr-FR"),
            ("fr_CA", "fr-CA"),
            ("es_ES", "es-ES"),
            ("es_MX", "es-MX"),
            ("es_419", "es-MX"),
            ("de_CH", "de-DE"),
            ("it_IT", "it-IT"),
            ("nl_BE", "nl-NL"),
            ("pt_BR", "pt-BR"),
            ("pt_PT", None),
            ("en_US", None),
            ("en_GB", None),
            ("ja_JP", None),
            (False, None),
        ):
            self.assertEqual(spoken_tag(code), tag, code)

    def test_english_by_default(self):
        say = self.menu_say()
        self.assertEqual(say.text, "Thanks for calling. Press 1 for Ventes.")
        self.assertIsNone(say.get("language"), "the account's default voice")

    def test_french(self):
        self.company.voiceml_spoken_language = "fr_FR"
        say = self.menu_say()
        # the welcome left at its English default is spoken translated
        self.assertEqual(
            (say.text, say.get("language")),
            ("Merci de votre appel. Pour Ventes, appuyez sur 1.", "fr-FR"),
        )
        (gather, _again) = self.post_menu(Digits="5")
        self.assertTrue(
            gather[0].text.startswith("Désolé, ce choix n'est pas valide."),
            gather[0].text,
        )
        self.assertEqual(gather[0].get("language"), "fr-FR")
        # a text the administrator wrote is spoken as written
        self.menu.welcome = "Bienvenue chez nous."
        self.assertTrue(self.menu_say(2).text.startswith("Bienvenue chez nous. Pour"))
        # a built-in prompt of the webhooks, and the voicemail greeting default
        (say, hangup) = self.inbound(EMPTY_LINE, 3)
        self.assertEqual(
            (say.text, say.get("language"), hangup.tag),
            (
                "Désolé, ce numéro ne peut pas recevoir d'appels pour le moment.",
                "fr-FR",
                "Hangup",
            ),
        )
        (say, record) = self.inbound(GROUP_LINE, 4)
        self.assertEqual(
            (say.text, say.get("language"), record.tag),
            (
                "Personne n'est disponible pour le moment. "
                "Veuillez laisser un message après le bip sonore.",
                "fr-FR",
                "Record",
            ),
        )

    def post_menu(self, **params):
        response = self.post(
            f"/voiceml/webhook/menu/{self.menu.id}", {"CallSid": sid("CA", 1), **params}
        )
        self.assertEqual(response.status_code, 200, response.text)
        return ET.fromstring(response.content)

    def test_the_company_contact_language(self):
        """Without a spoken language, the company's own one."""
        self.company.partner_id.lang = "es_MX"
        say = self.menu_say()
        self.assertEqual(
            (say.text, say.get("language")),
            ("Gracias por llamar. Para Ventes, marque 1.", "es-MX"),
        )
        # the spoken language wins over the contact's
        self.company.voiceml_spoken_language = "fr_FR"
        self.assertEqual(self.menu_say(2).get("language"), "fr-FR")

    def test_a_language_without_translations_speaks_english(self):
        self.company.voiceml_spoken_language = "ja_JP"
        say = self.menu_say()
        self.assertEqual(
            (say.text, say.get("language")),
            ("Thanks for calling. Press 1 for Ventes.", None),
        )

    def test_an_inactive_language_speaks_english(self):
        self.company.voiceml_spoken_language = "fr_FR"
        self.env["res.lang"].search([("code", "=", "fr_FR")]).active = False
        say = self.menu_say()
        self.assertEqual(
            (say.text, say.get("language")),
            ("Thanks for calling. Press 1 for Ventes.", None),
        )

    def test_defaults_in_the_spoken_language(self):
        """What an administrator sees in a new record is what callers hear."""
        self.company.voiceml_spoken_language = "fr_FR"
        menu = self.env["voiceml.menu"].create({"name": "Nouveau"})
        self.assertEqual(
            (menu.welcome, menu.invalid),
            ("Merci de votre appel.", "Désolé, ce choix n'est pas valide."),
        )
        number = (
            self.env["voiceml.number"]
            .with_context(voiceml_sync=True)
            .create({"phone": "+15005550009", "sid": sid("PN", 9)})
        )
        self.assertEqual(
            number.closed_message,
            "Nous sommes fermés pour le moment. "
            "Veuillez rappeler pendant nos heures d'ouverture.",
        )
        self.assertTrue(number.ring_greeting.startswith("Personne n'est disponible"))

    def test_a_default_in_another_language_follows_the_company(self):
        """A default stored in one spoken language is spoken in the current one."""
        self.company.voiceml_spoken_language = "fr_FR"
        menu = self.env["voiceml.menu"].create(
            {
                "name": "Nouveau",
                "option_ids": [
                    Command.create(
                        {"digit": "1", "label": "Ventes", "user_id": self.user.id}
                    )
                ],
            }
        )
        self.number.menu_id = menu
        self.assertEqual(menu.welcome, "Merci de votre appel.")
        self.company.voiceml_spoken_language = "es_MX"
        say = self.menu_say()
        self.assertEqual(
            (say.text, say.get("language")),
            ("Gracias por llamar. Para Ventes, marque 1.", "es-MX"),
        )
        self.company.voiceml_spoken_language = "en_US"
        self.assertEqual(
            self.menu_say(2).text, "Thanks for calling. Press 1 for Ventes."
        )

    def test_prompts_made_outside_webhooks(self):
        """A user's action speaks the company's language, not the user's."""
        self.company.voiceml_spoken_language = "fr_FR"
        user_env = self.env(user=self.user, context={"lang": "es_MX"})
        hold = "Please hold."  # a variable: no msgid of the tests in the .pot
        spoken = self.company.with_env(user_env)._voiceml_spoken()
        self.assertEqual(spoken.uid, self.user.id)
        self.assertEqual(spoken._(hold), "Veuillez patienter.")
        self.company.voiceml_spoken_language = False
        spoken = self.company.with_env(user_env)._voiceml_spoken()
        self.assertEqual(spoken._(hold), hold)

    def test_notices_follow_the_recipient_not_the_spoken_language(self):
        """Callers hear the company's language; a user reads their own."""
        self.company.voiceml_spoken_language = "fr_FR"
        self.user.lang = "es_MX"
        webhook = self.company._voiceml_spoken(
            self.company._voiceml_technical_env("user_voiceml_webhook")
        )
        call = (
            webhook["voiceml.call"]
            .sudo()
            .create(
                {
                    "sid": sid("CA", 70),
                    "company_id": self.company.id,
                    "direction": "inbound",
                    "user_id": self.user.id,
                }
            )
        )
        self.assertEqual(call.env.lang, "fr_FR")
        thread = type(self.env["mail.thread"])
        original = thread.message_notify
        seen = []

        def spy(record, **kwargs):
            seen.append(record.env.lang)
            return original(record, **kwargs)

        with patch.object(thread, "message_notify", spy):
            call._voiceml_notify_missed(self.user)
        self.assertEqual(seen, ["es_MX"])
        # a language no longer active falls back to English instead of failing
        self.assertEqual(call._voiceml_lang_env("de_DE").lang, "en_US")
        self.assertEqual(call._voiceml_lang_env(False).lang, "en_US")
