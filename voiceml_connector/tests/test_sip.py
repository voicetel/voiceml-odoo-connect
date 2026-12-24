import logging
from ast import literal_eval
from datetime import datetime, timedelta
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import SQL, mute_logger

from ..models import voiceml_sync_mixin
from ..tools import profile
from .common import BASE_URL, PROVIDER, FakeApi, VoiceMLCase, sid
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

    def _stored(self, text):
        """The columns of this module's tables, and the messages, that hold ``text``."""
        self.env.flush_all()
        self.env.cr.execute(
            """
            SELECT table_name, column_name FROM information_schema.columns
             WHERE table_schema = current_schema()
               AND (table_name LIKE 'voiceml%%' OR table_name IN
                    ('mail_message', 'mail_tracking_value', 'ir_logging'))
               AND data_type IN ('character varying', 'text', 'jsonb')
            """
        )
        found = []
        for table, column in self.env.cr.fetchall():
            self.env.cr.execute(
                SQL(
                    "SELECT 1 FROM %s WHERE strpos(%s::text, %s) > 0 LIMIT 1",
                    SQL.identifier(table),
                    SQL.identifier(column),
                    text,
                )
            )
            if self.env.cr.fetchone():
                found.append((table, column))
        return found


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
                    "transfer_mode": "sip-only"
                    if PROVIDER == "voiceml"
                    else "enable-all",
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
        self.assertIn("SIP Domain. The provider failed to answer", self.load())
        self.assertEqual(len(self.domains), 1)
        self.api.refusals.clear()
        self.patch(voiceml_sync_mixin, "MAX_PAGES", 1)
        for number in range(3):
            self.api.add(DOMAINS, domain_name=f"d{number}.example.com")
        self.assertIn("SIP Domain. The provider's list does not end", self.load())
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
        self.counts()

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
        self.counts(changed=1)
        self.assertEqual(domains[0].friendly_name, "A")

    def test_checked_before_it_is_sent(self):
        Domain = self.env["voiceml.sip.domain"]
        for values in (
            {"domain_name": "Not A Host"},
            {"domain_name": "a.example.com\n"},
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
                target = getattr(Kind._fields[field], "comodel_name", None)
                if target:
                    self.assertIn(target, kinds[:number], f"{name}.{field}")
        for provider in profile.PROFILES.values():
            self.assertIn("sip_devices", provider)


@tagged("post_install", "-at_install")
class TestSipCredentials(SipCase):
    LISTS = "SIP/CredentialLists"

    def _list(self, name="Office"):
        item = self.env["voiceml.sip.credential.list"].create({"friendly_name": name})
        return item, f"{self.LISTS}/{item.sid}"

    def test_load(self):
        for number in range(3):
            there = self.api.add(self.LISTS, friendly_name=f"List {number}")
            for name in ("101", "102", "103"):
                self.api.add(f"{self.LISTS}/{there['sid']}/Credentials", username=name)
        self.counts(added=12)
        self.counts()
        lists = self.env["voiceml.sip.credential.list"].search([])
        self.assertEqual(lists.mapped("friendly_name"), ["List 0", "List 1", "List 2"])
        for item in lists:
            self.assertEqual(
                item.credential_ids.mapped("username"), ["101", "102", "103"]
            )
            self.assertEqual(item.credential_ids.company_id, self.company)
        self.api.items[self.LISTS].pop(lists[0].sid)  # with its credentials
        self.counts(removed=1)
        self.assertEqual(self.env["voiceml.sip.credential"].search_count([]), 6)

    def test_the_password_is_shown_once_and_kept_nowhere(self):
        # as an administrator and not as the superuser: a dialog that may not be
        # opened would lose a password the provider already has
        self.env = self.env(
            user=new_test_user(
                self.env,
                "vml_sip_boss",
                groups="base.group_user,voiceml_connector.group_voiceml_admin",
            )
        )
        item, path = self._list()
        action = item.action_new_credential()
        wizard = Form(self.env[action["res_model"]].with_context(**action["context"]))
        wizard.username = "101"
        with self.assertLogs(level="DEBUG") as logs:
            shown = wizard.save().action_create()
            logging.getLogger("test").debug("at least one line")
        credential = item.credential_ids
        self.assertEqual(credential.username, "101")
        sent = self.api.sent[-1]
        self.assertEqual(sent[:2], ("POST", f"{path}/Credentials"))
        password = sent[2]["password"]
        self.assertRegex(
            password, r"^(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])[a-zA-Z0-9]{20}$"
        )
        dialog = Form(self.env[shown["res_model"]].with_context(**shown["context"]))
        self.assertEqual((dialog.username, dialog.password), ("101", password))
        dialog.save()  # nothing in the dialog does; the password is not kept

        shown = credential.action_set_password()
        method, where, form = self.api.sent[-1]
        self.assertEqual(
            (method, where), ("POST", f"{path}/Credentials/{credential.sid}")
        )
        self.assertEqual(shown["context"]["default_password"], form["password"])
        self.assertNotEqual(form["password"], password)
        self.assertEqual(self._stored(password) + self._stored(form["password"]), [])
        self.assertTrue(self._stored(credential.sid), "the search does find things")
        self.assertNotIn(password, "\n".join(logs.output))
        self.counts()  # and a load does not bring it either

    def test_refused_password(self):
        item, path = self._list()
        self.api.refuse("POST", f"{path}/Credentials", "exists already in list")
        self.refused(
            "exists already",
            self.env["voiceml.sip.credential"].create,
            {"credential_list_id": item.id, "username": "101"},
        )
        self.assertFalse(item.credential_ids)

    def test_change_and_delete(self):
        item, path = self._list()
        credentials = self.env["voiceml.sip.credential"].create(
            [{"credential_list_id": item.id, "username": name} for name in "abc"]
        )
        self.api.sent.clear()
        item.friendly_name = "Reception"
        self.assertEqual(
            self.api.sent, [("POST", path, {"friendly_name": "Reception"})]
        )
        self.refused("new record", credentials[0].write, {"username": "z"})
        other, _path = self._list("Other")
        self.refused(
            "new record", credentials[0].write, {"credential_list_id": other.id}
        )
        self.api.sent.clear()
        gone = f"{path}/Credentials/{credentials[0].sid}"
        with Form(item) as form:
            form.credential_ids.remove(index=0)
        self.assertEqual(self.api.sent, [("DELETE", gone, {})])
        self.api.sent.clear()
        item.unlink()  # the provider deletes what is in it
        self.assertEqual(self.api.sent, [("DELETE", path, {})])
        self.assertFalse(credentials.exists())

    def test_user_names(self):
        item, _path = self._list()
        for name in ("a b", "a@b", "x" * 33, "a:b"):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.env["voiceml.sip.credential"].create(
                    {"credential_list_id": item.id, "username": name}
                )

    def test_a_name_that_is_a_number_is_the_caller_id(self):
        self.env["voiceml.caller.id"].create(
            {"phone": "+15005550006", "state": "validated"}
        )
        voiceml = PROVIDER == "voiceml"
        for name, expected in (
            ("+1 (500) 555-0006", "known"),
            ("5005550006", "known"),
            ("+15005550007", "unknown"),
            ("Floor 2", False),
            ("102", False),
            ("", False),
        ):
            item = self.env["voiceml.sip.credential.list"].new({"friendly_name": name})
            self.assertEqual(item.caller_id_state, voiceml and expected, name)


@tagged("post_install", "-at_install")
class TestSipIpLists(SipCase):
    LISTS = "SIP/IpAccessControlLists"

    def _save(self, *addresses):
        """A list entered with its addresses, as in the form."""
        form = Form(self.env["voiceml.sip.ip.list"])
        form.friendly_name = "PBX"
        for name, address, bits in addresses:
            with form.address_ids.new() as line:
                line.friendly_name = name
                line.ip_address = address
                line.cidr_prefix_length = bits
        return form.save()

    def test_load(self):
        there = self.api.add(self.LISTS, friendly_name="PBX")
        self.api.add(
            f"{self.LISTS}/{there['sid']}/IpAddresses",
            friendly_name="Edge",
            ip_address="192.0.2.0",
            cidr_prefix_length=24,
        )
        self.counts(added=2)
        self.counts()
        address = self.env["voiceml.sip.ip.list"].search([]).address_ids
        self.assertEqual(
            (address.ip_address, address.cidr_prefix_length), ("192.0.2.0", 24)
        )
        self.assertEqual(address.company_id, self.company)

    def test_an_address_without_a_description_is_loaded(self):
        there = self.api.add(self.LISTS, friendly_name="PBX")
        self.api.add(
            f"{self.LISTS}/{there['sid']}/IpAddresses",
            friendly_name=None,
            ip_address="192.0.2.7",
            cidr_prefix_length=32,
        )
        self.counts(added=2)
        address = self.env["voiceml.sip.ip.list"].search([]).address_ids
        self.assertEqual(
            (address.friendly_name, address.ip_address), ("192.0.2.7",) * 2
        )

    @mute_logger("odoo.sql_db")
    def test_what_odoo_cannot_store_stops_only_its_kind(self):
        there = self.api.add(self.LISTS, friendly_name="PBX")
        self.api.add(
            f"{self.LISTS}/{there['sid']}/IpAddresses",
            friendly_name="Edge",
            ip_address="192.0.2.0",
            cidr_prefix_length=24,
        )
        Lists = type(self.env["voiceml.sip.ip.list"])
        with patch.object(
            Lists, "_voiceml_load", side_effect=IntegrityError("null value")
        ):
            message = self.load()
        self.assertIn("Odoo could not store what the provider sent", message)
        self.assertFalse(self.env["voiceml.sip.ip.list"].search([]))
        # the next load, with nothing in the way, brings it in
        self.counts(added=2)

    def test_a_list_is_created_with_its_addresses(self):
        item = self._save(("A", "192.0.2.1", 32), ("B", "2001:db8::", 64))
        path = f"{self.LISTS}/{item.sid}"
        self.assertEqual(
            [sent[:2] for sent in self.api.sent],
            [("POST", self.LISTS)] + [("POST", f"{path}/IpAddresses")] * 2,
        )
        self.assertEqual(
            self.api.sent[1][2],
            {
                "friendly_name": "A",
                "ip_address": "192.0.2.1",
                "cidr_prefix_length": "32",
            },
        )
        self.assertEqual(
            set(item.address_ids.mapped("sid")),
            set(self.api.items[f"{path}/IpAddresses"]),
        )
        self.api.sent.clear()
        with Form(item) as form:
            with form.address_ids.edit(0) as line:
                line.cidr_prefix_length = 24
            form.address_ids.remove(1)
            with form.address_ids.new() as line:
                line.friendly_name, line.ip_address = "C", "192.0.2.9"
        self.assertCountEqual(
            [sent[0] for sent in self.api.sent], ["POST", "POST", "DELETE"]
        )
        self.assertIn({"cidr_prefix_length": "24"}, [sent[2] for sent in self.api.sent])

    def test_a_refused_address_takes_the_new_list_back(self):
        self.api.refuse("POST", f"{self.LISTS}/{sid('AL', 1)}/IpAddresses", "not this")
        self.refused("not this$", self._save, ("A", "192.0.2.1", 32))
        self.assertFalse(self.api.items[self.LISTS])
        self.assertFalse(self.env["voiceml.sip.ip.list"].search([]))

    def test_an_address_made_without_a_sid_takes_the_new_list_back(self):
        path = f"{self.LISTS}/{sid('AL', 1)}/IpAddresses"
        made = {"ip_address": "192.0.2.1", "cidr_prefix_length": 32, "sid": None}
        self.api.refusals["POST", path] = (201, made)
        self.refused("returned no SID", self._save, ("A", "192.0.2.1", 32))
        self.assertFalse(self.api.items[self.LISTS])
        self.assertIn(("DELETE", f"{self.LISTS}/{sid('AL', 1)}", {}), self.api.sent)
        # an answer the SDK cannot read at all: the list is taken back too
        self.api.sent.clear()
        self.api.refusals["POST", f"{self.LISTS}/{sid('AL', 2)}/IpAddresses"] = (
            201,
            {"message": "made"},
        )
        with self.assertRaises(Exception), self.env.cr.savepoint():  # noqa: B017
            self._save(("A", "192.0.2.1", 32))
        self.assertFalse(self.api.items[self.LISTS])
        self.assertIn(("DELETE", f"{self.LISTS}/{sid('AL', 2)}", {}), self.api.sent)

    def test_a_list_that_cannot_be_taken_back_says_to_load(self):
        self.api.refuse("POST", f"{self.LISTS}/{sid('AL', 1)}/IpAddresses", "not this")
        self.api.refuse("DELETE", f"{self.LISTS}/{sid('AL', 1)}", "busy", status=500)
        self.refused("Load the SIP configuration", self._save, ("A", "192.0.2.1", 32))
        self.assertTrue(self.api.items[self.LISTS], "left at the provider, and said so")

    def test_addresses_are_checked(self):
        for address, bits in (
            ("192.0.2", 32),
            ("example.com", 32),
            ("192.0.2.1", 33),
            ("0.0.0.0", 0),
            ("192.0.2.1/24", 32),
        ):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self._save(("A", address, bits))
        self.assertFalse(self.api.sent)


@tagged("post_install", "-at_install")
class TestSipMappings(SipCase):
    CALLS = "CredentialListMappings"
    REGISTER = "Auth/Registrations/CredentialListMappings"
    ADDRESSES = "IpAccessControlListMappings"
    AUTH_CALLS = "Auth/Calls/CredentialListMappings"
    AUTH_ADDRESSES = "Auth/Calls/IpAccessControlListMappings"

    def setUp(self):
        super().setUp()
        self.lists = self.env["voiceml.sip.credential.list"].create(
            [{"friendly_name": name} for name in ("One", "Two")]
        )
        self.ips = self.env["voiceml.sip.ip.list"].create({"friendly_name": "PBX"})
        self.domain = self.env["voiceml.sip.domain"].create(
            {"domain_name": "a.example.com"}
        )
        self.path = f"{DOMAINS}/{self.domain.sid}"
        self.api.sent.clear()

    def test_load(self):
        one, two = self.lists
        for surface, lists in (
            (self.CALLS, one | two),
            (self.REGISTER, two),
            (self.ADDRESSES, self.ips),
        ):
            for item in lists:
                self.api.items.setdefault(f"{self.path}/{surface}", {})[item.sid] = {
                    "sid": item.sid
                }
        # a list of the account that Odoo does not know yet
        new = self.api.add("SIP/CredentialLists", friendly_name="Three")
        self.api.items[f"{self.path}/{self.CALLS}"][new["sid"]] = {"sid": new["sid"]}
        self.load()
        three = self.env["voiceml.sip.credential.list"].search(
            [("sid", "=", new["sid"])]
        )
        self.assertEqual(self.domain.call_credential_list_ids, one | two | three)
        self.assertEqual(self.domain.register_credential_list_ids, two)
        self.assertEqual(self.domain.call_ip_list_ids, self.ips)
        self.assertFalse(self.api.sent)
        self.counts()
        del self.api.items[f"{self.path}/{self.CALLS}"][one.sid]
        self.counts(changed=1)
        self.assertEqual(self.domain.call_credential_list_ids, two | three)

    def test_change(self):
        one, two = self.lists
        with Form(self.domain) as form:
            form.call_credential_list_ids.add(one)
            form.register_credential_list_ids.add(one)
            form.call_ip_list_ids.add(self.ips)
        self.assertCountEqual(
            self.api.sent,
            [
                (
                    "POST",
                    f"{self.path}/{self.CALLS}",
                    {"credential_list_sid": one.sid},
                ),
                (
                    "POST",
                    f"{self.path}/{self.REGISTER}",
                    {"credential_list_sid": one.sid},
                ),
                (
                    "POST",
                    f"{self.path}/{self.ADDRESSES}",
                    {"ip_access_control_list_sid": self.ips.sid},
                ),
            ],
        )
        self.api.sent.clear()
        self.domain.call_credential_list_ids = two
        self.assertEqual(
            [sent[:2] for sent in self.api.sent],
            [
                ("POST", f"{self.path}/{self.CALLS}"),
                ("DELETE", f"{self.path}/{self.CALLS}/{one.sid}"),
                # calls are also admitted by Auth/Calls: taken away there too
                ("DELETE", f"{self.path}/{self.AUTH_CALLS}/{one.sid}"),
            ],
            "exactly that mapping, and registration is left alone",
        )
        self.counts()

    def test_calls_are_admitted_by_both_sets_of_mappings(self):
        one, two = self.lists
        other = self.env["voiceml.sip.ip.list"].create({"friendly_name": "Office"})
        self.api.sent.clear()
        # one list in each set, one in both; and an IP list in Auth/Calls only
        for surface, items in (
            (self.CALLS, one | two),
            (self.AUTH_CALLS, two),
            (self.AUTH_ADDRESSES, other),
        ):
            for item in items:
                self.api.items.setdefault(f"{self.path}/{surface}", {})[item.sid] = {
                    "sid": item.sid
                }
        self.api.items[f"{self.path}/{self.CALLS}"].pop(one.sid)
        self.api.items[f"{self.path}/{self.AUTH_CALLS}"][one.sid] = {"sid": one.sid}
        self.counts(changed=1)
        self.assertEqual(self.domain.call_credential_list_ids, one | two)
        self.assertEqual(self.domain.call_ip_list_ids, other)
        # taken away in Odoo: gone from whichever set held it
        self.domain.write({"call_credential_list_ids": [Command.unlink(two.id)]})
        self.domain.call_ip_list_ids = False
        self.assertNotIn(two.sid, self.api.items[f"{self.path}/{self.CALLS}"])
        self.assertNotIn(two.sid, self.api.items[f"{self.path}/{self.AUTH_CALLS}"])
        self.assertFalse(self.api.items[f"{self.path}/{self.AUTH_ADDRESSES}"])
        self.counts()
        self.assertEqual(self.domain.call_credential_list_ids, one)

    def test_created_with_its_lists(self):
        domain = self.env["voiceml.sip.domain"].create(
            {
                "domain_name": "b.example.com",
                "register_credential_list_ids": self.lists.ids,
            }
        )
        path = f"{DOMAINS}/{domain.sid}/{self.REGISTER}"
        self.assertEqual(set(self.api.items[path]), set(self.lists.mapped("sid")))

    def test_what_is_missing_is_said(self):
        one, _two = self.lists
        for values, state in (
            ({"sip_registration": True}, "no_list"),
            ({"register_credential_list_ids": one.ids}, "no_calls"),
            ({"call_credential_list_ids": one.ids}, False),
            ({"sip_registration": False}, "off"),
        ):
            self.domain.write(values)
            self.assertEqual(self.domain.registration_state, state)

    def test_lists_of_another_company(self):
        other = self.env["res.company"].create({"name": "Other"})
        theirs = (
            self.env["voiceml.sip.credential.list"]
            .with_context(voiceml_sync=True)
            .create({"friendly_name": "X", "company_id": other.id, "sid": "x"})
        )
        self.refused(
            "company",
            self.domain.write,
            {"call_credential_list_ids": theirs.ids},
        )
        self.assertFalse(self.api.sent)


@tagged("post_install", "-at_install")
class TestSipExtensions(SipCase):
    def setUp(self):
        super().setUp()
        self.boss = new_test_user(
            self.env,
            "vml_ext_boss",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        self.env = self.env(user=self.boss)
        self.domain = self.env["voiceml.sip.domain"].create(
            {"domain_name": "a.example.com", "sip_registration": True}
        )
        self.path = f"{DOMAINS}/{self.domain.sid}"
        self.api.sent.clear()

    def _new(self, name, user=None):
        """As in the dialog; what the password dialog is opened with."""
        action = self.env["voiceml.sip.credential"].action_new_extension()
        form = Form(self.env[action["res_model"]])
        self.assertEqual(form.domain_id, self.domain)
        form.username = name
        if user:
            form.user_id = user
        return form.save().action_create()["context"]

    @property
    def extensions(self):
        action = self.env.ref("voiceml_connector.action_voiceml_open_extensions").run()
        self.assertEqual(
            action["context"]["voiceml_registrations"], PROVIDER == "voiceml"
        )
        return self.env[action["res_model"]].search(literal_eval(action["domain"]))

    def test_route_calls_action(self):
        self.domain.action_push()
        update = next(
            item for item in self.api.sent if item[0] == "POST" and item[1] == self.path
        )
        self.assertEqual(update[2]["voice_url"], f"{BASE_URL}/voiceml/webhook/sip")
        self.assertEqual(update[2]["voice_method"], "POST")
        self.assertEqual(
            update[2]["voice_status_callback_url"],
            f"{BASE_URL}/voiceml/webhook/call-status",
        )
        self.assertEqual(update[2]["voice_status_callback_method"], "POST")
        self.assertEqual(self.domain.voice_url, f"{BASE_URL}/voiceml/webhook/sip")
        self.assertEqual(
            self.domain.status_callback_url, f"{BASE_URL}/voiceml/webhook/call-status"
        )

    def test_a_phone_for_a_user_in_one_step(self):
        shown = self._new("101", self.boss)
        made = self.domain.register_credential_list_ids
        self.assertEqual(
            [(method, path) for method, path, _form in self.api.sent],
            [
                ("POST", "SIP/CredentialLists"),
                ("POST", f"{self.path}/CredentialListMappings"),
                ("POST", f"{self.path}/Auth/Registrations/CredentialListMappings"),
                ("POST", f"SIP/CredentialLists/{made.sid}/Credentials"),
            ],
        )
        self.assertEqual(shown["default_password"], self.api.sent[-1][2]["password"])
        self.assertEqual(shown["default_server"], "a.example.com")
        self.assertFalse(self.domain.registration_state, "it can be rung, and calls")
        extension = self.extensions
        self.assertEqual((extension.username, extension.user_id), ("101", self.boss))
        self.assertEqual(self.boss.voiceml_extension_ids, extension)

        self.api.sent.clear()
        self._new("102")
        self.assertEqual(len(self.api.sent), 1, "the domain's list takes the next one")
        self.assertEqual(self.extensions.mapped("username"), ["101", "102"])
        mute = self.env["voiceml.sip.credential.list"].create({"friendly_name": "A"})
        self.domain.register_credential_list_ids += mute
        self.assertEqual(self.domain.registration_state, "no_calls")
        self._new("103")
        self.assertFalse(mute.credential_ids, "a list that can call comes first")

    def test_what_a_load_brings_and_leaves(self):
        """Credentials of a registration list are extensions; the user is kept."""
        there = self.api.add("SIP/CredentialLists", friendly_name="Phones")
        self.api.add(f"SIP/CredentialLists/{there['sid']}/Credentials", username="201")
        self.counts(added=2)
        self.assertFalse(self.extensions, "nobody registers with it yet")
        path = f"{self.path}/Auth/Registrations/CredentialListMappings"
        self.api.items[path] = {there["sid"]: {"sid": there["sid"]}}
        self.counts(changed=1)
        extension = self.extensions
        self.api.sent.clear()
        extension.user_id = self.boss
        self.assertFalse(self.api.sent, "whose phone it is, is Odoo's own business")
        there["friendly_name"] = "Desk phones"
        self.counts(changed=1)
        self.assertEqual(extension.user_id, self.boss)

    def test_refusals(self):
        self._new("101")
        for name, message in (
            ("101", "already has an extension"),
            ("6313530000", "at most 6 digits"),
            ("a b", "does not start with"),
            ("a?b", "does not start with"),
            ("+15551234567", "does not start with"),
        ):
            self.refused(message, self._new, name)
        self.domain.sip_registration = False
        wizard = self.env["voiceml.sip.extension.wizard"].create(
            {"domain_id": self.domain.id, "username": "103"}
        )
        self.refused("do not register", wizard.action_create)
        self.domain.sip_registration = True
        other = self.env["voiceml.sip.credential.list"].create({"friendly_name": "X"})
        wizard.credential_list_id = other
        self.refused("by that list", wizard.action_create)

    def test_a_bad_name_asks_the_provider_nothing(self):
        self.api.sent.clear()
        self.refused("does not start with", self._new, "john doe")
        self.assertFalse(self.api.sent)
        self.assertFalse(self.api.items.get("SIP/CredentialLists"))
        # a name Odoo would refuse still loads from the provider as it is
        there = self.api.add("SIP/CredentialLists", friendly_name="Old")
        self.api.add(f"SIP/CredentialLists/{there['sid']}/Credentials", username="a#1")
        self.counts(added=2)

    def test_a_refused_extension_leaves_no_list(self):
        self.api.refuse(
            "POST",
            f"{self.path}/Auth/Registrations/CredentialListMappings",
            "not this",
        )
        self.refused("not this", self._new, "101")
        self.assertFalse(self.api.items["SIP/CredentialLists"])

    def test_activation_code(self):
        self._new("101")
        extension = self.extensions
        self.assertEqual(extension.has_activation_codes, PROVIDER == "voiceml")
        self.api.sent.clear()
        if PROVIDER == "twilio":
            self.refused("VoiceTel only", extension.action_activation_code)
            self.assertFalse(self.api.sent)
            return
        action = extension.action_activation_code()
        list_sid = extension.credential_list_id.sid
        path = (
            f"SIP/CredentialLists/{list_sid}/Credentials/{extension.sid}/ProvisionCodes"
        )
        self.assertEqual(
            self.api.sent,
            [("POST", path, {"domain": "a.example.com"})],
        )
        self.assertEqual(action["res_model"], "voiceml.sip.activation.code")
        context = action["context"]
        self.assertEqual(context["default_username"], "101")
        self.assertEqual(context["default_server"], "a.example.com")
        self.assertRegex(
            context["default_code"], r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$"
        )
        self.assertEqual(context["default_expires_at"], "2027-01-21 10:00:00")
        dialog = Form(self.env[action["res_model"]].with_context(**context))
        self.assertEqual(
            (dialog.username, dialog.server, dialog.code),
            ("101", "a.example.com", context["default_code"]),
        )
        self.assertEqual(dialog.expires_at, datetime(2027, 1, 21, 10))
        dialog.save()
        self.assertEqual(self._stored(context["default_code"]), [])

        # Asking again makes a new code: a used or expired code is not reused.
        again = extension.action_activation_code()
        self.assertNotEqual(again["context"]["default_code"], context["default_code"])
        self.assertEqual(len(self.api.sent), 2)

    def test_activation_code_is_refused(self):
        self._new("101")
        extension = self.extensions
        if PROVIDER == "twilio":
            return
        path = (
            f"SIP/CredentialLists/{extension.credential_list_id.sid}"
            f"/Credentials/{extension.sid}/ProvisionCodes"
        )
        self.api.refuse("POST", path, "No such domain.")
        self.refused("No such domain", extension.action_activation_code)

        other = self.env["voiceml.sip.credential.list"].create({"friendly_name": "X"})
        loose = self.env["voiceml.sip.credential"].create(
            {"credential_list_id": other.id, "username": "201"}
        )
        self.refused("not on a domain", loose.action_activation_code)

    def test_activation_code_chooses_the_domain(self):
        self._new("101")
        extension = self.extensions
        if PROVIDER == "twilio":
            return
        second = self.env["voiceml.sip.domain"].create(
            {"domain_name": "b.example.com", "sip_registration": True}
        )
        second.register_credential_list_ids = [
            Command.link(extension.credential_list_id.id)
        ]
        self.api.sent.clear()
        action = extension.action_activation_code()
        self.assertEqual(action["res_model"], "voiceml.sip.activation.wizard")
        self.assertEqual(action["context"]["default_credential_id"], extension.id)
        wizard = Form(self.env[action["res_model"]].with_context(**action["context"]))
        self.assertEqual(wizard.domain_id, self.domain)
        wizard.domain_id = second
        shown = wizard.save().action_create()
        self.assertEqual(self.api.sent[-1][2], {"domain": "b.example.com"})
        self.assertEqual(shown["context"]["default_server"], "b.example.com")

        third = self.env["voiceml.sip.domain"].create(
            {"domain_name": "c.example.com", "sip_registration": True}
        )
        other = self.env["voiceml.sip.activation.wizard"].create(
            {"credential_id": extension.id, "domain_id": third.id}
        )
        self.refused(
            "do not register with this extension on that domain", other.action_create
        )

    def test_a_user_of_another_company(self):
        self._new("101")
        other = self.env["res.company"].sudo().create({"name": "Other"})
        user = new_test_user(
            self.env(su=True),
            "vml_ext_other",
            groups="base.group_user",
            company_id=other.id,
            company_ids=[other.id],
        )
        with self.assertRaises(ValidationError):
            self.extensions.user_id = user

    def test_who_is_registered(self):
        self._new("101")
        self._new("102")
        first, second = self.extensions
        self.assertFalse(first.registered or second.registered)
        self.api.registrations = [
            {
                "username": "101",
                "domain_sid": self.domain.sid,
                "status": "registered",
                "user_agent": "Yealink T54W",
                "last_registered": "Mon, 21 Dec 2026 14:00:00 -0500",
                "contacts": [{"contact": "sip:101@192.0.2.7", "registered": True}],
            },
            {"username": "102", "domain_sid": sid("SD", 99), "status": "registered"},
        ]
        found = self.extensions
        if PROVIDER == "twilio":  # does not say: not asked, not shown
            self.assertFalse(any(found.mapped("registered")))
            return
        self.assertEqual(found.mapped("registered"), [True, False])
        self.assertEqual(
            (first.device, first.last_registered),
            ("Yealink T54W", datetime(2026, 12, 21, 19)),
        )
        self.api.registrations[0].update(status="expired", last_registered="?")
        second.action_refresh_registrations()
        self.assertFalse(first.registered)
        self.assertEqual(first.last_registered, datetime(2026, 12, 21, 19))
        # the list opens without the provider; the button says what is wrong
        self.api.refuse("GET", "SIP/Registrations", status=500)
        self.assertEqual(len(self.extensions), 2)
        self.refused("failed to answer", second.action_refresh_registrations)


@tagged("post_install", "-at_install")
class TestSipTrunks(SipCase):
    def test_load(self):
        """All kinds, in one load, whatever points at what; from the right hosts."""
        domain = self.api.add(DOMAINS, domain_name="a.example.com")
        record = self.api.add(
            "v1/IpRecords", ip_address="192.0.2.1", cidr_prefix_length=32
        )
        self.api.add(
            "v1/SourceIpMappings",
            ip_record_sid=record["sid"],
            sip_domain_sid=domain["sid"],
        )
        policy = self.api.add("v1/ConnectionPolicies", friendly_name="Carrier")
        for number in range(3):  # two pages
            self.api.add(
                f"v1/ConnectionPolicies/{policy['sid']}/Targets",
                target=f"sip:gw{number}.example.com",
                priority=number,
                weight=5,
                enabled=number != 1,
            )
        trunk = self.api.add(
            "v1/ByocTrunks",
            friendly_name="Trunk",
            connection_policy_sid=policy["sid"],
            from_domain_sid=domain["sid"],
            cnam_lookup_enabled=True,
        )
        domain["byoc_trunk_sid"] = trunk["sid"]
        self.counts(added=8)
        self.counts()
        self.assertFalse(self.api.sent)
        here = self.env["voiceml.sip.domain"].search([])
        self.assertEqual(here.source_mapping_ids.ip_record_id.ip_address, "192.0.2.1")
        ip_record = here.source_mapping_ids.ip_record_id
        for address, bits in (
            ("192.0.2.1", 0),
            ("192.0.2.1", -1),
            ("192.0.2.1", 33),
            ("2001:db8::1", 129),
        ):
            with self.subTest(address=address, bits=bits):
                with (
                    self.assertRaisesRegex(ValidationError, "prefix length"),
                    self.env.cr.savepoint(),
                ):
                    ip_record.write({"ip_address": address, "cidr_prefix_length": bits})
        trunk = here.byoc_trunk_id
        self.assertEqual((trunk.friendly_name, trunk.from_domain_id), ("Trunk", here))
        self.assertEqual(
            trunk.policy_id.target_ids.mapped("enabled"), [True, False, True]
        )
        hosts = profile.get(self.env, PROVIDER)
        self.assertEqual(
            self.api.hosts, {(False, hosts["api_host"]), (True, hosts["voice_host"])}
        )

    def test_another_api_host_serves_everything(self):
        self.company.voiceml_api_host = "api.example.com"
        self.load()
        self.assertEqual({host for _voice, host in self.api.hosts}, {"api.example.com"})

    def test_ip_records(self):
        domain = self.env["voiceml.sip.domain"].create({"domain_name": "a.example.com"})
        record = self.env["voiceml.sip.ip.record"].create(
            {
                "ip_address": "192.0.2.1",
                "mapping_ids": [Command.create({"domain_id": domain.id})],
            }
        )
        self.assertEqual(
            self.api.sent[-1],
            (
                "POST",
                "v1/SourceIpMappings",
                {"ip_record_sid": record.sid, "sip_domain_sid": domain.sid},
            ),
        )
        self.assertEqual(domain.source_mapping_ids, record.mapping_ids)
        self.refused("new record", record.write, {"ip_address": "192.0.2.2"})
        other = self.env["voiceml.sip.domain"].create({"domain_name": "b.example.com"})
        record.mapping_ids.domain_id = other
        self.assertEqual(self.api.sent[-1][2], {"sip_domain_sid": other.sid})
        # VoiceML assigns addresses itself, and refuses them here
        self.api.refuse("POST", "v1/IpRecords", "Not authorized", status=403)
        self.refused(
            "has not assigned 192.0.2.9",
            self.env["voiceml.sip.ip.record"].create,
            {"ip_address": "192.0.2.9"},
        )

    def test_connection_policies(self):
        policy = self.env["voiceml.connection.policy"].create(
            {
                "friendly_name": "Carrier",
                "target_ids": [
                    Command.create({"target": "sip:a.example.com"}),
                    Command.create({"target": "sip:b@example.com", "priority": 1}),
                ],
            }
        )
        path = f"v1/ConnectionPolicies/{policy.sid}"
        self.assertEqual(
            [sent[:2] for sent in self.api.sent],
            [("POST", "v1/ConnectionPolicies")] + [("POST", f"{path}/Targets")] * 2,
        )
        self.assertEqual(policy.target_ids.sorted()[0].target, "sip:b@example.com")
        target = policy.target_ids[0]
        self.api.sent.clear()
        target.enabled = False
        self.assertEqual(
            self.api.sent,
            [("POST", f"{path}/Targets/{target.sid}", {"enabled": False})],
        )
        for values in (
            {"target": "https://a.example.com"},
            {"target": "sip:"},
            {"weight": 0},
            {"priority": -1},
        ):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                target.write(values)

    def test_trunks(self):
        policy = self.env["voiceml.connection.policy"].create({"friendly_name": "C"})
        trunk = self.env["voiceml.byoc.trunk"].create(
            {"friendly_name": "T", "policy_id": policy.id}
        )
        self.assertEqual(
            self.api.sent[-1][2]["connection_policy_sid"],
            policy.sid,
        )
        with Form(
            self.env["voiceml.sip.domain"].create({"domain_name": "a.example.com"})
        ) as form:
            form.byoc_trunk_id = trunk
        self.assertEqual(self.api.sent[-1][2], {"byoc_trunk_sid": trunk.sid})
        domain = form.record
        trunk.write({"policy_id": False, "from_domain_id": domain.id})
        self.assertEqual(
            self.api.sent[-1][2],
            {"connection_policy_sid": "", "from_domain_sid": domain.sid},
        )
        domain.byoc_trunk_id = False
        self.assertEqual(self.api.sent[-1][2], {"byoc_trunk_sid": ""})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            trunk.voice_url = "ftp://example.com"
        self.counts()

    def test_a_load_replaces_what_a_trunk_points_at(self):
        """The old policy and domain are gone before the trunk is loaded."""
        policy = self.api.add("v1/ConnectionPolicies", friendly_name="Old")
        domain = self.api.add(DOMAINS, domain_name="old.example.com")
        trunk = self.api.add(
            "v1/ByocTrunks",
            friendly_name="Trunk",
            connection_policy_sid=policy["sid"],
            from_domain_sid=domain["sid"],
        )
        self.counts(added=3)
        del self.api.items["v1/ConnectionPolicies"][policy["sid"]]
        del self.api.items[DOMAINS][domain["sid"]]
        policy = self.api.add("v1/ConnectionPolicies", friendly_name="New")
        trunk.update(connection_policy_sid=policy["sid"], from_domain_sid=None)
        self.counts(added=1, changed=1, removed=2)
        here = self.env["voiceml.byoc.trunk"].search([])
        self.assertEqual(here.sid, trunk["sid"])
        self.assertEqual(here.policy_id.friendly_name, "New")
        self.assertFalse(here.from_domain_id)
        self.counts()
        self.assertFalse(self.api.sent, "a load sends nothing")

    def test_a_domain_is_created_with_its_trunk(self):
        trunk = self.env["voiceml.byoc.trunk"].create({"friendly_name": "T"})
        self.api.sent.clear()
        with Form(self.env["voiceml.sip.domain"]) as form:
            form.domain_name = "a.example.com"
            form.byoc_trunk_id = trunk
        self.assertEqual([sent[:2] for sent in self.api.sent], [("POST", DOMAINS)])
        self.assertEqual(self.api.sent[0][2]["byoc_trunk_sid"], trunk.sid)
        self.assertEqual(form.record.byoc_trunk_id, trunk)
        self.counts()


@tagged("post_install", "-at_install")
class TestSipSync(SipCase):
    def _lines(self, company=None):
        company = company or self.company
        lines = self.env["voiceml.sip.sync"].search([("company_id", "=", company.id)])
        return {line.kind: line for line in lines}

    def _cron(self):
        self.env["res.company"]._cron_voiceml_load_sip()

    def test_a_failing_kind_does_not_stop_the_others(self):
        self.api.add(DOMAINS, domain_name="a.example.com")
        self.api.add("SIP/CredentialLists", friendly_name="Office")
        self.counts(added=2)
        self.api.add(DOMAINS, domain_name="b.example.com")
        self.api.add("SIP/CredentialLists", friendly_name="Home")
        self.api.refuse("GET", DOMAINS, status=500)
        action = self.company.action_voiceml_load_sip()
        self.assertEqual(
            (action["params"]["type"], action["params"]["sticky"]), ("warning", True)
        )
        self.assertIn("1 added", action["params"]["message"])
        lines = self._lines()
        self.assertEqual(
            list(lines), self.company._voiceml_sip_kinds(), "in the order they load"
        )
        domains = lines["voiceml.sip.domain"]
        self.assertEqual(domains.name, "SIP Domain")
        self.assertIn("failed to answer", domains.error)
        self.assertEqual(domains.added, 0)
        lists = lines["voiceml.sip.credential.list"]
        self.assertEqual((lists.added, lists.error), (1, False))
        self.api.refusals.clear()
        self.counts(added=1)
        self.assertFalse(domains.error)

    def test_an_account_that_cannot_be_asked(self):
        self.api.refuse("GET", "SIP/CredentialLists", status=401)
        self.refused("rejected the Account SID", self.load)
        self.assertFalse(self._lines(), "nothing was loaded, nothing is reported")
        self.company.voiceml_sip_sync = "hourly"
        self._cron()
        errors = [line.error for line in self._lines().values()]
        self.assertTrue(all("rejected the Account SID" in error for error in errors))
        self.assertEqual(len(errors), len(self.company._voiceml_sip_kinds()))
        self.assertFalse(self.company.voiceml_sip_synced_at)

    def test_schedule(self):
        domain = self.api.add(DOMAINS, domain_name="a.example.com")
        self._cron()
        self.assertFalse(self.api.hosts, "off until it is switched on")
        other = self.env["res.company"].create(
            {
                "name": "Other",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": "AC" + "b" * 32,
                "voiceml_sip_sync": "hourly",  # but it has no key
            }
        )
        self.company.voiceml_sip_sync = "daily"
        self._cron()
        Domain = self.env["voiceml.sip.domain"]
        self.assertEqual(Domain.search([]).sid, domain["sid"])
        self.assertIn("API key first", self._lines(other)["voiceml.sip.domain"].error)
        domain["friendly_name"] = "Changed there"
        self._cron()
        self.assertFalse(Domain.search([]).friendly_name, "once a day")
        self.company.voiceml_sip_synced_at -= timedelta(days=1)
        self._cron()
        self.assertEqual(Domain.search([]).friendly_name, "Changed there")
        self.api.items[DOMAINS].clear()
        self.company.voiceml_sip_sync = "hourly"
        self._cron()
        self.assertFalse(Domain.search([]))
        self.assertEqual(self._lines()["voiceml.sip.domain"].removed, 1)

    def test_whatever_goes_wrong_stays_with_its_company(self):
        self.api.add(DOMAINS, domain_name="a.example.com")
        first = self.env["res.company"].create(
            {
                "name": "Another",
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": "AC" + "b" * 32,
                "voiceml_api_key": "k",
                "voiceml_sip_sync": "hourly",
            }
        )
        self.company.voiceml_sip_sync = "hourly"
        Company = type(self.env["res.company"])
        load = Company._voiceml_load_sip

        def broken(company):
            if company == first:
                raise KeyError("page")
            return load(company)

        with (
            patch.object(Company, "_voiceml_load_sip", broken),
            self.assertLogs("odoo.addons.voiceml_connector", "ERROR"),
        ):
            self._cron()
        self.assertEqual(
            {line.error for line in self._lines(first).values()},
            {"Something went wrong; the server's log says what."},
        )
        self.assertFalse(first.voiceml_sip_synced_at)
        self.assertTrue(self.company.voiceml_sip_synced_at)
        self.assertEqual(len(self.env["voiceml.sip.domain"].search([])), 1)

    def test_sync_account_loads_it_too(self):
        self.api.add(DOMAINS, domain_name="a.example.com")
        numbers = FakeApi()

        def both(request):
            sip = "/SIP/" in request.url.path or request.url.path.startswith("/v1/")
            return (self.api if sip else numbers)(request)

        with self.mock_api(both):
            message = self.company.action_voiceml_sync()["params"]["message"]
        self.assertIn("SIP configuration loaded: 1 added", message)
        self.api.refuse("GET", "SIP/CredentialLists", status=401)
        with self.mock_api(both):
            action = self.company.action_voiceml_sync()
        self.assertIn("rejected the Account SID", action["params"]["message"])
        self.assertTrue(action["params"]["sticky"])
