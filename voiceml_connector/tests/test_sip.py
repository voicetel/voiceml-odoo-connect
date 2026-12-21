from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import mute_logger

from ..models import voiceml_sync_mixin
from ..tools import profile
from .common import PROVIDER, VoiceMLCase, sid
from .fake_sip import FakeSip

DOMAINS = "SIP/Domains"


class SipCase(VoiceMLCase):
    def setUp(self):
        super().setUp()
        self.api = FakeSip()
        self.enterContext(self.mock_api(self.api))

    def load(self):
        """Load as the menu does; the notice's text."""
        action = self.env.ref("voiceml_connector.action_voiceml_load_sip").run()
        self.assertEqual(action["params"]["next"]["tag"], "soft_reload")
        return action["params"]["message"]

    def counts(self, added=0, changed=0, removed=0):
        self.assertEqual(
            self.load(),
            f"SIP configuration loaded: {added} added, {changed} changed, "
            f"{removed} removed.",
        )

    def refused(self, message, call, *args):
        """``call`` fails with ``message`` and leaves no trace in Odoo."""
        with self.assertRaisesRegex(UserError, message), self.env.cr.savepoint():
            call(*args)
        self.env.invalidate_all()


@tagged("post_install", "-at_install")
class TestSipDomains(SipCase):
    @property
    def domains(self):
        return self.env["voiceml.sip.domain"].search([])

    def test_load(self):
        for number in range(5):  # three pages
            self.api.add(DOMAINS, domain_name=f"d{number}.example.com")
        office = self.api.add(
            DOMAINS,
            domain_name="office.example.com",
            friendly_name="Office",
            sip_registration=True,
            secure=True,
            voice_url="https://example.com/voice",
            voice_method="GET",
            transfer_mode="SIP-only",
        )
        self.api.add(DOMAINS, domain_name="odd.example.com", voice_method="PUT")
        self.api.items[DOMAINS]["bad"] = {"sid": "bad", "domain_name": "x"}
        self.counts(added=7)
        domain = self.domains.filtered(lambda d: d.sid == office["sid"])
        self.assertRecordValues(
            domain,
            [
                {
                    "domain_name": "office.example.com",
                    "friendly_name": "Office",
                    "sip_registration": True,
                    "secure": True,
                    "voice_url": "https://example.com/voice",
                    "voice_method": "GET",
                    "transfer_mode": "sip-only",
                    "emergency_calling_enabled": False,
                    "company_id": self.company.id,
                }
            ],
        )
        self.counts()  # nothing changed there: nothing is written here
        office["friendly_name"], office["secure"] = "Head office", False
        self.api.items[DOMAINS].pop(next(iter(self.api.items[DOMAINS])))
        self.counts(changed=1, removed=1)
        self.assertEqual((domain.friendly_name, domain.secure), ("Head office", False))
        self.assertEqual(len(self.domains), 6)
        self.assertFalse(self.api.sent, "a load sends nothing")

    def test_load_shows_what_odoo_would_refuse(self):
        self.api.add(DOMAINS, domain_name="Not A Host", voice_url="ftp://x")
        self.counts(added=1)
        self.assertEqual(self.domains.domain_name, "Not A Host")

    def test_an_unfinished_load_changes_nothing(self):
        self.api.add(DOMAINS, domain_name="a.example.com")
        self.counts(added=1)
        self.api.refuse("GET", DOMAINS, status=500)
        self.refused("failed to answer", self.load)
        self.assertEqual(len(self.domains), 1)
        self.api.refusals.clear()
        self.patch(voiceml_sync_mixin, "MAX_PAGES", 1)
        for number in range(3):
            self.api.add(DOMAINS, domain_name=f"d{number}.example.com")
        self.refused("does not end", self.load)
        self.assertEqual(len(self.domains), 1, "part of a list removes nothing")

    def test_one_load_at_a_time(self):
        with self.registry.cursor() as other:
            other.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                [f"voiceml_sip_load:{self.company.id}"],
            )
            self.refused("being loaded already", self.load)

    def test_create_change_and_delete(self):
        form = Form(self.env["voiceml.sip.domain"])
        form.domain_name = "office.example.com"
        form.sip_registration = True
        domain = form.save()
        method, path, sent = self.api.sent.pop()
        self.assertEqual((method, path), ("POST", DOMAINS))
        self.assertEqual(sent["domain_name"], "office.example.com")
        self.assertIs(sent["sip_registration"], True)
        self.assertNotIn("voice_url", sent)
        self.assertEqual(domain.sid, sid("SD", 1))
        self.assertEqual(
            "transfer_mode" in sent, PROVIDER == "voiceml", "Twilio has no such setting"
        )
        self.assertEqual(domain.has_device_settings, PROVIDER == "voiceml")

        path = f"{DOMAINS}/{domain.sid}"
        domain.write({"voice_url": "https://example.com/a", "secure": False})
        self.assertEqual(
            self.api.sent, [("POST", path, {"voice_url": "https://example.com/a"})]
        )
        self.api.sent.clear()
        domain.voice_url = False
        self.assertEqual(self.api.sent, [("POST", path, {"voice_url": ""})])
        self.api.sent.clear()
        domain.write({"voice_url": False})
        self.assertFalse(self.api.sent, "an unchanged value is not sent")
        self.counts(changed=0 if PROVIDER == "voiceml" else 1)

        self.api.sent.clear()
        domain.unlink()
        self.assertEqual(self.api.sent, [("DELETE", path, {})])
        self.assertFalse(self.api.items[DOMAINS])

    def test_a_refusal_changes_nothing(self):
        Domain = self.env["voiceml.sip.domain"]
        self.api.refuse("POST", DOMAINS, "Domain a.example.com already exists.")
        self.refused(
            "a.example.com already exists",
            Domain.create,
            {"domain_name": "a.example.com"},
        )
        self.assertFalse(self.domains)
        self.api.refusals.clear()
        domain = Domain.create({"domain_name": "a.example.com"})
        path = f"{DOMAINS}/{domain.sid}"
        self.api.refuse("POST", path, "not this")
        self.refused("not this", domain.write, {"friendly_name": "A"})
        self.assertFalse(domain.friendly_name)
        self.api.refuse("DELETE", path, "in use", status=409)
        self.refused("in use", domain.unlink)
        self.assertTrue(domain.exists())
        self.api.refusals.clear()
        self.api.items[DOMAINS].clear()
        domain.unlink()  # gone there already
        self.assertFalse(self.domains)

    def test_half_done(self):
        """The provider has no transactions: the user is told to load."""
        domains = self.env["voiceml.sip.domain"].create(
            [{"domain_name": f"d{number}.example.com"} for number in range(2)]
        )
        self.api.refuse("POST", f"{DOMAINS}/{domains[1].sid}", "not this")
        self.refused(
            r"not this\n\nThe provider had already made 1 of",
            domains.write,
            {"friendly_name": "A"},
        )
        self.assertFalse(domains[0].friendly_name)
        self.counts(changed=1 if PROVIDER == "voiceml" else 2)
        self.assertEqual(domains[0].friendly_name, "A")

    def test_checked_before_it_is_sent(self):
        Domain = self.env["voiceml.sip.domain"]
        for values in (
            {"domain_name": "Not A Host"},
            {"domain_name": "a.example.com", "voice_url": "ftp://example.com"},
        ):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                Domain.create(values)
        self.assertFalse(self.api.sent)
        domain = Domain.create({"domain_name": "a.example.com"})
        self.api.sent.clear()
        self.refused(
            "Create a new record", domain.write, {"domain_name": "b.example.com"}
        )
        other = self.env["res.company"].create({"name": "Other"})
        self.env.user.company_ids += other
        self.refused("Create a new record", domain.write, {"company_id": other.id})
        self.assertFalse(self.api.sent)

    @mute_logger("odoo.sql_db")
    def test_loaded_once(self):
        Domain = self.env["voiceml.sip.domain"].with_context(voiceml_sync=True)
        values = {"domain_name": "a.example.com", "sid": sid("SD", 1)}
        Domain.create(values)
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            Domain.create(values)

    def test_companies_are_kept_apart(self):
        self.api.add(DOMAINS, domain_name="a.example.com")
        self.counts(added=1)
        other = self.env["res.company"].create(
            {
                "name": "Other",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": "AC" + "b" * 32,
                "voiceml_api_key": "k",
            }
        )
        admin = new_test_user(
            self.env,
            "vml_sip_admin",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
            company_id=other.id,
            company_ids=[other.id],
        )
        Domain = self.env["voiceml.sip.domain"].with_user(admin)
        self.assertFalse(Domain.search([]))
        with self.assertRaises(AccessError):
            self.domains.with_user(admin).read(["domain_name"])
        with self.assertRaises(AccessError):
            self.company.with_user(admin).action_voiceml_load_sip()

    def test_administrators_only(self):
        self.env["voiceml.sip.domain"].create({"domain_name": "a.example.com"})
        user = new_test_user(
            self.env,
            "vml_sip_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        with self.assertRaises(AccessError):
            self.env["voiceml.sip.domain"].with_user(user).search([])
        with self.assertRaises(AccessError):
            self.company.with_user(user).action_voiceml_load_sip()
        menu = self.env.ref("voiceml_connector.menu_voiceml_sip")
        self.assertNotIn(
            menu.id, self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()
        )

    def test_recording_setting(self):
        there = self.api.add(DOMAINS, domain_name="a.example.com")
        path = f"{DOMAINS}/{there['sid']}"
        self.api.recording[path] = {
            "mode": "record-from-answer-dual",
            "trim": "trim-silence",
        }
        self.counts(added=1)
        domain = self.domains
        if PROVIDER == "twilio":  # no such setting: not asked for, not sent
            self.assertEqual(domain.recording_mode, "do-not-record")
            domain.recording_mode = "record-from-answer"
            self.assertFalse(self.api.sent)
            return
        self.assertEqual(
            (domain.recording_mode, domain.recording_trim),
            ("record-from-answer-dual", "trim-silence"),
        )
        self.counts()
        domain.write({"recording_mode": "do-not-record", "friendly_name": "A"})
        self.assertEqual(
            self.api.sent,
            [
                ("POST", path, {"friendly_name": "A"}),
                ("POST", f"{path}/Recording", {"mode": "do-not-record"}),
            ],
        )
        self.api.refuse("POST", f"{path}/Recording", "not this")
        self.refused(
            "already made 1 of",
            domain.write,
            {"recording_trim": "do-not-trim", "friendly_name": "B"},
        )

    def test_a_domain_is_created_whole_or_not(self):
        values = {
            "domain_name": "a.example.com",
            "recording_mode": "record-from-answer",
        }
        if PROVIDER == "twilio":
            self.env["voiceml.sip.domain"].create(values)
            self.assertEqual(len(self.api.sent), 1)
            return
        path = f"{DOMAINS}/{sid('SD', 1)}"
        self.api.refuse("POST", f"{path}/Recording", "not this")
        self.refused("not this$", self.env["voiceml.sip.domain"].create, values)
        self.assertEqual(self.api.sent[-1], ("DELETE", path, {}))
        self.assertFalse(self.api.items[DOMAINS])
        self.api.refusals.clear()
        domain = self.env["voiceml.sip.domain"].create(values)
        self.assertEqual(
            self.api.recording[f"{DOMAINS}/{domain.sid}"]["mode"], "record-from-answer"
        )

    def test_every_kind_is_declared(self):
        """Each kind names real fields, and is loaded after what it points at."""
        kinds = self.env["res.company"]._voiceml_sip_kinds()
        for number, name in enumerate(kinds):
            Kind = self.env[name]
            self.assertTrue(Kind._voiceml_prefix and Kind._voiceml_items, name)
            linked = [*Kind._voiceml_map, *filter(None, [Kind._voiceml_parent])]
            for field in linked:
                target = Kind._fields[field].comodel_name
                if target:
                    self.assertIn(target, kinds[:number], f"{name}.{field}")
        for provider in profile.PROFILES.values():
            self.assertIn("sip_devices", provider)
