import httpx

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import BASE_URL, VoiceMLCase, json_response, sid

ACCOUNT = "/2010-04-01/Accounts/AC0123456789abcdef0123456789abcdef"


def sip_api(domains=(), lists=(), credentials=()):
    """A tiny stand-in for the /SIP REST surface."""

    def handler(request):
        path = request.url.path.removeprefix(ACCOUNT)
        if path == "/IncomingPhoneNumbers.json":
            return json_response({"incoming_phone_numbers": [], "next_page_uri": None})
        if path == "/OutgoingCallerIds.json":
            return json_response({"outgoing_caller_ids": [], "next_page_uri": None})
        if path == "/SIP/Domains.json":
            return json_response({"domains": list(domains), "next_page_uri": None})
        if path == "/SIP/CredentialLists.json":
            return json_response(
                {"credential_lists": list(lists), "next_page_uri": None}
            )
        if path.endswith("/Credentials.json"):
            return json_response(
                {"credentials": list(credentials), "next_page_uri": None}
            )
        if "/Credentials/" in path and request.method == "POST":
            return json_response({"sid": path.split("/")[-1].removesuffix(".json")})
        return json_response({"message": f"unexpected {request.method} {path}"}, 500)

    return handler


@tagged("post_install", "-at_install")
class TestSip(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            "vml_sip_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        cls.domain = cls.env["voiceml.sip.domain"].create(
            {"sid": sid("SD", 1), "domain_name": "sip.example.com"}
        )
        cls.list = cls.env["voiceml.sip.credential.list"].create(
            {"sid": sid("CL", 1), "friendly_name": "Users"}
        )

    def test_sip_sync(self):
        api = sip_api(
            domains=[
                {
                    "sid": sid("SD", 2),
                    "domain_name": "sync.example.com",
                    "friendly_name": "Main",
                },
                {"sid": "bad", "domain_name": "sync.example.org"},
            ],
            lists=[{"sid": sid("CL", 2), "friendly_name": "Users"}],
            credentials=[
                {"sid": sid("CR", 1), "username": "101"},
                {"sid": sid("CR", 2), "username": "102"},
            ],
        )
        with self.mock_api(api):
            result = self.company.action_voiceml_sync()
        self.assertIn("1 domains, 1 lists, 2 credentials", result["params"]["message"])
        domains = self.env["voiceml.sip.domain"].search(
            [("company_id", "=", self.company.id)]
        )
        self.assertIn("sync.example.com", domains.mapped("domain_name"))
        self.assertNotIn(
            "sync.example.org", domains.mapped("domain_name"), "a bad SID is skipped"
        )
        lists = self.env["voiceml.sip.credential.list"].search(
            [("company_id", "=", self.company.id)]
        )
        self.assertEqual(set(lists.mapped("friendly_name")), {"Users"})
        credentials = self.env["voiceml.sip.credential"].search(
            [("company_id", "=", self.company.id)]
        )
        self.assertEqual(set(credentials.mapped("username")), {"101", "102"})
        # a credential removed from the account is removed locally
        api = sip_api(
            domains=[
                {
                    "sid": sid("SD", 2),
                    "domain_name": "sync.example.com",
                    "friendly_name": "Main",
                }
            ],
            lists=[{"sid": sid("CL", 2), "friendly_name": "Users"}],
            credentials=[{"sid": sid("CR", 1), "username": "101"}],
        )
        with self.mock_api(api):
            self.company.action_voiceml_sync()
        self.assertEqual(
            self.env["voiceml.sip.credential"].search_count(
                [("company_id", "=", self.company.id)]
            ),
            1,
        )

    def test_domain_push(self):
        updates = []

        def handler(request):
            updates.append(dict(httpx.QueryParams(request.content.decode())))
            return json_response(
                {"sid": self.domain.sid, "domain_name": "sip.example.com"}
            )

        with self.mock_api(handler):
            self.domain.action_push()
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["VoiceUrl"], f"{BASE_URL}/voiceml/webhook/sip")
        self.assertEqual(updates[0]["VoiceMethod"], "POST")
        # renaming the domain renames it at the provider and leaves its routing
        # alone; a sync-driven write pushes nothing
        with self.mock_api(handler):
            self.domain.write({"friendly_name": "Main"})
        self.assertEqual(len(updates), 2)
        self.assertEqual(updates[1], {"FriendlyName": "Main"})
        with self.mock_api(handler):
            self.domain.with_context(voiceml_sync=True).write({"friendly_name": "X"})
        self.assertEqual(len(updates), 2)

    def test_rotate_password(self):
        credential = self.env["voiceml.sip.credential"].create(
            {
                "sid": sid("CR", 9),
                "username": "101",
                "credential_list_id": self.list.id,
                "domain_id": self.domain.id,
                "user_id": self.user.id,
                "password": "old",
            }
        )
        updates = []

        def handler(request):
            updates.append(dict(httpx.QueryParams(request.content.decode())))
            return json_response({"sid": sid("CR", 9), "username": "101"})

        with self.mock_api(handler):
            credential.action_rotate_password()
        self.assertEqual(len(updates), 1)
        self.assertIn("Password", updates[0])
        self.assertNotEqual(credential.sudo().password, "old")
        self.assertEqual(
            self.user.with_user(self.user).voiceml_webphone(),
            {
                "username": "101",
                "password": credential.sudo().password,
                "domain": "sip.example.com",
                "wss_url": (
                    "wss://sip.example.com:8443"
                    if self.company.voiceml_provider == "voiceml"
                    else "wss://sip.example.com"
                ),
            },
        )

    def test_webphone_is_scoped_to_the_owner(self):
        credential = self.env["voiceml.sip.credential"].create(
            {
                "sid": sid("CR", 10),
                "username": "201",
                "credential_list_id": self.list.id,
                "domain_id": self.domain.id,
                "user_id": self.user.id,
                "password": "secret",
            }
        )
        other = new_test_user(self.env, "vml_sip_other", groups="base.group_user")
        self.assertEqual(
            self.user.with_user(self.user).voiceml_webphone()["username"], "201"
        )
        self.assertEqual(
            self.user.with_user(other).voiceml_webphone(),
            {},
            "only the owner gets a config",
        )
        with self.assertRaises(AccessError):
            _password = credential.with_user(other).password

    def test_validation(self):
        with self.assertRaises(ValidationError):
            self.env["voiceml.sip.domain"].create({"domain_name": "no spaces allowed"})
        with self.assertRaises(ValidationError):
            self.env["voiceml.sip.credential"].create(
                {
                    "username": "has spaces",
                    "credential_list_id": self.list.id,
                }
            )
        self.env["voiceml.sip.credential"].create(
            {
                "sid": sid("CR", 11),
                "username": "301",
                "credential_list_id": self.list.id,
                "user_id": self.user.id,
            }
        )
        with self.assertRaisesRegex(ValidationError, "already has an extension"):
            self.env["voiceml.sip.credential"].create(
                {
                    "sid": sid("CR", 12),
                    "username": "302",
                    "credential_list_id": self.list.id,
                    "user_id": self.user.id,
                }
            )

    def test_sync_skips_invalid_records(self):
        api = sip_api(
            domains=[
                {"sid": sid("SD", 2), "domain_name": "sync.example.com"},
                {"sid": sid("SD", 3), "domain_name": "Upper.example.com"},
            ],
            lists=[{"sid": sid("CL", 2), "friendly_name": "Users"}],
            credentials=[
                {"sid": sid("CR", 1), "username": "101"},
                {"sid": sid("CR", 2), "username": "+15005550006@x"},
                {"sid": sid("CR", 3), "username": "102"},
            ],
        )
        with (
            self.mock_api(api),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING") as logs,
        ):
            result = self.company.action_voiceml_sync()
        message = result["params"]["message"]
        self.assertIn("1 domains, 1 lists, 2 credentials", message)
        self.assertIn("Skipped 2 SIP records", message)
        self.assertTrue(result["params"]["sticky"])
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn("+15005550006@x", "".join(logs.output))
        credentials = self.env["voiceml.sip.credential"].search(
            [("company_id", "=", self.company.id)]
        )
        self.assertEqual(set(credentials.mapped("username")), {"101", "102"})
        self.assertFalse(
            self.env["voiceml.sip.domain"].search(
                [("domain_name", "=", "Upper.example.com")]
            )
        )

    def test_sync_failure_changes_nothing(self):
        good = sip_api(domains=[{"sid": sid("SD", 2), "domain_name": "a.example.com"}])

        def handler(request):
            if request.url.path.endswith("/SIP/CredentialLists.json"):
                return json_response({"message": "no", "code": 20003}, 403)
            return good(request)

        with (
            self.mock_api(handler),
            self.assertLogs("odoo.addons.voiceml_connector", "WARNING"),
        ):
            result = self.company.action_voiceml_sync()
        self.assertIn("were not synced", result["params"]["message"])
        self.assertTrue(result["params"]["sticky"])
        domains = self.env["voiceml.sip.domain"].search(
            [("company_id", "=", self.company.id)]
        )
        self.assertEqual(
            domains, self.domain, "the domain half of a failed sync is undone"
        )

    def test_plain_user_cannot_change_the_provider(self):
        credential = self.env["voiceml.sip.credential"].create(
            {
                "sid": sid("CR", 13),
                "username": "401",
                "credential_list_id": self.list.id,
                "domain_id": self.domain.id,
                "password": "old",
            }
        )
        with self.mock_api(sip_api()) as requests:
            with self.assertRaises(AccessError):
                credential.with_user(self.user).action_rotate_password()
            with self.assertRaises(AccessError):
                self.domain.with_user(self.user).action_push()
        self.assertFalse(requests, "the provider is not called")
        self.assertEqual(credential.password, "old")

    def test_remap_is_validated_and_clears_the_password(self):
        admin = new_test_user(
            self.env,
            "vml_sip_admin",
            groups="base.group_user,voiceml_connector.group_voiceml_admin",
        )
        Credential = self.env["voiceml.sip.credential"]
        owned = Credential.create(
            {
                "sid": sid("CR", 14),
                "username": "501",
                "credential_list_id": self.list.id,
                "domain_id": self.domain.id,
                "user_id": self.user.id,
                "password": "secret",
            }
        )
        spare = Credential.create(
            {
                "sid": sid("CR", 15),
                "username": "502",
                "credential_list_id": self.list.id,
                "domain_id": self.domain.id,
            }
        )
        # an administrator takes the extension over: its password does not follow
        owned.with_user(admin).write({"user_id": admin.id})
        self.assertFalse(owned.password)
        self.assertEqual(admin.with_user(admin).voiceml_webphone(), {})

        def handler(request):
            return json_response({"sid": owned.sid, "username": "501"})

        with self.mock_api(handler):
            owned.with_user(admin).action_rotate_password()
        self.assertEqual(admin.with_user(admin).voiceml_webphone()["username"], "501")
        # writing the same user again keeps the password
        owned.with_user(admin).write({"user_id": admin.id})
        self.assertTrue(owned.password)
        with self.assertRaisesRegex(ValidationError, "already has an extension"):
            spare.write({"user_id": admin.id})
