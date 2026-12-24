import time
from datetime import datetime, timedelta
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from psycopg2 import IntegrityError
from psycopg2.errors import UniqueViolation

from odoo import Command, fields
from odoo.exceptions import ConcurrencyError, LockError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import mute_logger

from ..controllers.main import VoiceMLWebhooks
from ..tools.media import MediaRetry
from .common import BASE_URL, PROVIDER, VoiceMLHttpCase, json_response, sid

CALLER = "+15005550100"
LINE = "+15005550006"


@tagged("post_install", "-at_install")
class TestWebhooks(VoiceMLHttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            "vml_agent",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
            voiceml_ring_timeout=25,
            voiceml_greeting="Leave a message for Ann.",
        )
        cls.number = cls.env["voiceml.number"].create(
            {"phone": LINE, "sid": sid("PN", 1), "user_id": cls.user.id}
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Caller Co", "phone": CALLER}
        )

    def call(self, path, query="", **params):
        response = self.post(path, params, query)
        self.assertEqual(response.status_code, 200, response.text)
        root = ET.fromstring(response.content)
        self.assertEqual(root.tag, "Response")
        return root

    def inbound(self, n=1, to=LINE):
        return self.call(
            "/voiceml/webhook/number",
            CallSid=sid("CA", n),
            From=CALLER,
            To=to,
            Direction="inbound",
        )

    def _sip_caller(self):
        caller = self.env["voiceml.caller.id"].create(
            {"phone": CALLER, "kind": "external"}
        )
        caller.write({"state": "validated", "is_default": True})
        return caller

    def setUp(self):
        super().setUp()
        self.sip_domains = {}
        # what the provider says of a domain's IP access lists for calls
        self.sip_ip_lists = []
        # the same, on one of the two endpoints only: "calls" or "domain"
        self.sip_ip_lists_on = None
        self.sip_ip_error = False
        # an answer without the expected member, as from another API version
        self.sip_ip_shape = True
        # the account's IP records with a domain (source IP mappings)
        self.sip_source_mappings = []

    def _sip_provider(self, request):
        path = request.url.path
        if self.sip_ip_error:
            return json_response({"message": "unavailable", "code": 20500}, 500)
        if path.endswith("/v1/SourceIpMappings"):
            return json_response(
                {
                    "source_ip_mappings": self.sip_source_mappings,
                    "meta": {"next_page_url": None},
                }
            )
        if "IpAccessControlListMappings" not in path:
            return json_response({"message": "not found", "code": 20404}, 404)
        calls = "/Auth/Calls/" in path
        key = "contents" if calls else "ip_access_control_list_mappings"
        if not self.sip_ip_shape:
            key = "mappings"
        on = self.sip_ip_lists_on
        lists = (
            self.sip_ip_lists if on in (None, "calls" if calls else "domain") else []
        )
        return json_response({key: lists, "next_page_uri": None})

    def sip_call(self, **params):
        """A call placed from an extension, into the domain the provider names."""
        user = (params.get("From") or "").removeprefix("sip:").split("@")[0]
        domain = self.sip_domains.get(user)
        if domain and "SipDomainSid" not in params:
            params["SipDomainSid"] = domain.sid
        with self.mock_api(self._sip_provider):
            return self.call("/voiceml/webhook/sip", **params)

    def _sip_extension(
        self,
        username,
        user=None,
        registered=True,
        company=None,
        domain=None,
        credential_list=None,
    ):
        company = company or self.env.company
        if domain is None:
            domain = (
                self.env["voiceml.sip.domain"]
                .with_context(voiceml_sync=True)
                .create(
                    {
                        "domain_name": "sip.example.com",
                        "sip_registration": True,
                        "company_id": company.id,
                    }
                )
            )
        if not domain.sid:
            domain.with_context(voiceml_sync=True).sid = sid("SD", 500 + domain.id)
        # the domain the provider names for this extension's calls
        self.sip_domains[username] = domain
        if credential_list is None:
            credential_list = (
                self.env["voiceml.sip.credential.list"]
                .with_context(voiceml_sync=True)
                .create({"friendly_name": "SIP origin", "company_id": company.id})
            )
        domain.with_context(voiceml_sync=True).write(
            {
                "register_credential_list_ids": [(6, 0, credential_list.ids)],
                "call_credential_list_ids": [(6, 0, credential_list.ids)],
            }
        )
        credential = (
            self.env["voiceml.sip.credential"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "credential_list_id": credential_list.id,
                    "username": username,
                    "user_id": user.id if user else False,
                }
            )
        )
        credential.with_context(voiceml_sync=True).registered = registered
        return credential

    def test_retryable_webhook_exception_rolls_back_writes(self):
        app = self.env["voiceml.app"].create(
            {"name": "Rollback", "app_type": "markup", "markup": "<Response/>"}
        )
        original = VoiceMLWebhooks._run_app
        calls = []

        def handler(controller, env, app, params):
            if not calls:
                calls.append(True)
                env["res.partner"].sudo().create({"name": "partial webhook write"})
                raise MediaRetry("later")
            return original(controller, env, app, params)

        url = f"/voiceml/webhook/app/{app.id}"
        with patch.object(VoiceMLWebhooks, "_run_app", handler):
            first = self.post(url, {"From": CALLER})
            self.assertEqual(first.status_code, 503)
            self.assertFalse(
                self.env["res.partner"].search([("name", "=", "partial webhook write")])
            )
            second = self.post(url, {"From": CALLER})
            self.assertEqual(second.status_code, 200)
            self.assertFalse(
                self.env["res.partner"].search([("name", "=", "partial webhook write")])
            )

    def test_app_retryable_failure_returns_503(self):
        app = self.env["voiceml.app"].create(
            {"name": "Retry", "app_type": "markup", "markup": "<Response/>"}
        )
        for exc in (MediaRetry("later"), LockError("busy")):
            with self.subTest(exc=type(exc).__name__):
                with patch.object(VoiceMLWebhooks, "_run_app", side_effect=exc):
                    response = self.post(
                        f"/voiceml/webhook/app/{app.id}", {"From": CALLER}
                    )
                self.assertEqual(response.status_code, 503)

    def test_oversized_webhook_body_is_rejected_before_signature(self):
        body = "AccountSid=" + "x" * (64 * 1024)
        for path in ("/voiceml/webhook/sms", "/voiceml/webhook/number"):
            with self.subTest(path=path):
                response = self.url_open(
                    path,
                    data=body,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                self.assertEqual(response.status_code, 413)

    def test_signature_required(self):
        params = {"CallSid": sid("CA", 1), "From": CALLER, "To": LINE}
        for signature in ("", "bad", None):
            response = self.post(
                "/voiceml/webhook/number", params, signature=signature or ""
            )
            self.assertEqual((response.status_code, response.text), (403, ""))
        response = self.post("/voiceml/webhook/number", params, key="wrong-key")
        self.assertEqual(response.status_code, 403)
        response = self.post(
            "/voiceml/webhook/number", {**params, "AccountSid": "AC" + "f" * 32}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.url_open("/voiceml/webhook/number").status_code, 405)
        self.assertFalse(self.env["voiceml.call"].search([]))

    def test_plain_http_base_url_refused(self):
        self.env["ir.config_parameter"].set_param(
            "web.base.url", "http://odoo.example.com"
        )
        response = self.post("/voiceml/webhook/number", {"CallSid": sid("CA", 1)})
        self.assertEqual(response.status_code, 403)

    def test_public_mms_token_rejects_malformed_tokens(self):
        sms_uuid = "a" * 32
        attachment_id = 999999
        path = f"/voiceml/media/{self.company.id}/{sms_uuid}/{attachment_id}"
        expires = int(time.time()) + 600
        valid = self.company._voiceml_mms_token(sms_uuid, attachment_id, expires)
        self.assertTrue(
            self.company._voiceml_mms_token_valid(
                sms_uuid, attachment_id, expires, valid
            )
        )
        tokens = (
            "é" * 64,
            valid.upper(),
            valid + "0",
            valid[:-1],
            valid[:-1] + "g",
            "",
        )
        for token in tokens:
            self.assertFalse(
                self.company._voiceml_mms_token_valid(
                    sms_uuid, attachment_id, expires, token
                )
            )
            for method in ("GET", "HEAD"):
                response = self.url_open(
                    path,
                    method=method,
                    params={"expires": expires, "token": token},
                )
                self.assertEqual(response.status_code, 404, (method, token[:8]))
        for method in ("GET", "HEAD"):
            missing = self.url_open(path, method=method, params={"expires": expires})
            self.assertEqual(missing.status_code, 404)

    def test_sip_origin_phone_and_contact_log(self):
        caller = self._sip_caller()
        self.user.sudo().voiceml_caller_id_id = caller
        self._sip_extension("101", user=self.user)
        self.company.sudo().voiceml_browser_recording = "always"
        destination = "+15005550999"
        root = self.sip_call(
            CallSid=sid("CA", 20),
            From="sip:101@sip.example.com",
            To=destination,
        )
        (dial,) = root
        (number,) = dial
        self.assertEqual(number.text, destination)
        self.assertEqual(
            number.get("statusCallback"), f"{BASE_URL}/voiceml/webhook/call-status"
        )
        self.assertEqual(dial.get("callerId"), CALLER)
        self.assertEqual(dial.get("record"), "record-from-answer")
        self.assertEqual(
            dial.get("recordingStatusCallback"), f"{BASE_URL}/voiceml/webhook/recording"
        )
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 20))])
        self.assertEqual(
            (call.direction, call.user_id, call.from_number, call.to_number),
            ("outbound", self.user, CALLER, destination),
        )
        self.assertEqual(call.partner_id.phone, destination)
        self.post(
            "/voiceml/webhook/call-status",
            {
                "CallSid": sid("CA", 21),
                "ParentCallSid": sid("CA", 20),
                "CallStatus": "completed",
                "CallDuration": "9",
            },
        )
        self.assertEqual((call.status, call.duration), ("completed", 9))

    def test_sip_origin_extension_and_colleague(self):
        caller = self._sip_caller()
        self.user.sudo().voiceml_caller_id_id = caller
        self.company.write(
            {
                "voiceml_phone_enabled": True,
                "voiceml_signing_key_sid": "SK" + "2" * 32,
                "voiceml_signing_key_secret": "test-signing-secret",
                "voiceml_phone_app_sid": "AP" + "3" * 32,
            }
        )
        domain = (
            self.env["voiceml.sip.domain"]
            .with_context(voiceml_sync=True)
            .create({"domain_name": "sip.example.com", "sip_registration": True})
        )
        credential_list = (
            self.env["voiceml.sip.credential.list"]
            .with_context(voiceml_sync=True)
            .create({"friendly_name": "SIP origin"})
        )
        self._sip_extension(
            "101", user=self.user, domain=domain, credential_list=credential_list
        )
        target = new_test_user(
            self.env,
            "vml_sip_target",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550201",
            voiceml_screen=False,
        )
        target.sudo().voiceml_ring_browser = True
        target_extension = self._sip_extension(
            "102", user=target, domain=domain, credential_list=credential_list
        )
        target.sudo().voiceml_extension_id = target_extension.id
        root = self.sip_call(
            CallSid=sid("CA", 22),
            From="sip:101@sip.example.com",
            To="sip:102@sip.example.com",
        )
        (dial,) = root
        self.assertEqual(
            [leg.tag for leg in dial], ["Client", "Sip", "Number"], ET.tostring(root)
        )
        self.assertEqual(dial[1].text, "sip:102@sip.example.com")
        self.assertEqual(
            dial.get("action"), f"{BASE_URL}/voiceml/webhook/dial/{target.id}"
        )
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 22))])
        self.assertEqual(
            (call.direction, call.user_id, call.peer_user_id),
            ("outbound", self.user, target),
        )
        self.assertEqual(call.partner_id, target.partner_id)
        identity = target._voiceml_phone_identity(self.company)
        root = self.sip_call(
            CallSid=sid("CA", 23),
            From="sip:101@sip.example.com",
            To=f"client:{identity}",
        )
        (dial,) = root
        self.assertEqual(
            [leg.tag for leg in dial], ["Client", "Sip", "Number"], ET.tostring(root)
        )
        unassigned = self._sip_extension(
            "103", domain=domain, credential_list=credential_list
        )
        root = self.sip_call(
            CallSid=sid("CA", 24),
            From="sip:101@sip.example.com",
            To=f"sip:{unassigned.username}@sip.example.com",
        )
        (dial,) = root
        self.assertEqual(
            [(leg.tag, leg.text) for leg in dial],
            [("Sip", "sip:103@sip.example.com")],
        )
        self.assertEqual(dial.get("action"), f"{BASE_URL}/voiceml/webhook/call-status")
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 24))])
        self.assertFalse(call.peer_user_id)

    def test_sip_origin_refusals(self):
        self._sip_caller()
        known = self._sip_extension("101", user=self.user)
        self.assertTrue(known.registered)
        cases = [
            ("sip:999@sip.example.com", "+15005550999"),
            ("not-a-uri", "+15005550999"),
            ("sip:101@sip.example.com", "not-a-number"),
        ]
        for index, (origin, destination) in enumerate(cases, start=30):
            root = self.sip_call(
                CallSid=sid("CA", index),
                From=origin,
                To=destination,
            )
            self.assertEqual([element.tag for element in root], ["Hangup"])
            self.assertFalse(
                self.env["voiceml.call"].search([("sid", "=", sid("CA", index))])
            )
        unregistered = self._sip_extension("102", user=self.user, registered=False)
        root = self.sip_call(
            CallSid=sid("CA", 40),
            From=f"sip:{unregistered.username}@sip.example.com",
            To="+15005550999",
        )
        if PROVIDER == "voiceml":
            # the provider says who is registered: an unregistered extension is refused
            self.assertEqual([element.tag for element in root], ["Hangup"])
        else:
            # Twilio does not say; it authenticated the caller by its credentials
            self.assertEqual([element.tag for element in root], ["Dial"])
        # an IP access list at the provider lets in callers it has not
        # authenticated, also one Odoo has not loaded, on both providers: a
        # registered extension is refused too
        caller = known if PROVIDER == "voiceml" else unregistered
        self.sip_ip_lists = [{"sid": "AL" + "1" * 32, "friendly_name": "Office"}]
        root = self.sip_call(
            CallSid=sid("CA", 42),
            From=f"sip:{caller.username}@sip.example.com",
            To="+15005550999",
        )
        self.assertEqual([element.tag for element in root], ["Hangup"])
        self.assertFalse(self.env["voiceml.call"].search([("sid", "=", sid("CA", 42))]))
        # a provider that cannot say refuses the call too
        self.sip_ip_lists = []
        self.sip_ip_error = True
        with self.assertLogs(
            "odoo.addons.voiceml_connector.models.voiceml_sip_credential", "WARNING"
        ):
            root = self.sip_call(
                CallSid=sid("CA", 43),
                From=f"sip:{caller.username}@sip.example.com",
                To="+15005550999",
            )
        self.assertEqual([element.tag for element in root], ["Hangup"])
        self.sip_ip_error = False
        # a list on either endpoint is enough to refuse
        self.sip_ip_lists = [{"sid": "AL" + "2" * 32, "friendly_name": "PBX"}]
        for index, on in enumerate(("calls", "domain"), start=45):
            self.sip_ip_lists_on = on
            root = self.sip_call(
                CallSid=sid("CA", index),
                From=f"sip:{caller.username}@sip.example.com",
                To="+15005550999",
            )
            self.assertEqual([element.tag for element in root], ["Hangup"], on)
        self.sip_ip_lists, self.sip_ip_lists_on = [], None
        # an IP record whose calls go to this domain lets in any name too; one
        # for another domain does not
        domain = self.sip_domains[caller.username]
        record = {"sid": "IB" + "3" * 32, "ip_record_sid": "IL" + "3" * 32}
        self.sip_source_mappings = [{**record, "sip_domain_sid": domain.sid}]
        root = self.sip_call(
            CallSid=sid("CA", 47),
            From=f"sip:{caller.username}@sip.example.com",
            To="+15005550999",
        )
        self.assertEqual([element.tag for element in root], ["Hangup"])
        self.sip_source_mappings = [{**record, "sip_domain_sid": sid("SD", 499)}]
        # an answer that names no list member says nothing: refused, and logged
        self.sip_ip_shape = False
        with self.assertLogs(
            "odoo.addons.voiceml_connector.models.voiceml_sip_credential", "WARNING"
        ):
            root = self.sip_call(
                CallSid=sid("CA", 48),
                From=f"sip:{caller.username}@sip.example.com",
                To="+15005550999",
            )
        self.assertEqual([element.tag for element in root], ["Hangup"])
        self.sip_ip_shape = True
        # without a list, the registered extension's call goes through
        root = self.sip_call(
            CallSid=sid("CA", 44),
            From=f"sip:{caller.username}@sip.example.com",
            To="+15005550999",
        )
        self.assertEqual([element.tag for element in root], ["Dial"])
        unassigned = self._sip_extension("103", registered=True)
        root = self.sip_call(
            CallSid=sid("CA", 41),
            From=f"sip:{unassigned.username}@sip.example.com",
            To="+15005550999",
        )
        self.assertEqual([element.tag for element in root], ["Hangup"])
        self.assertFalse(unassigned.user_id)

    def test_sip_origin_is_the_domain_the_provider_names(self):
        self._sip_caller()
        known = self._sip_extension("101", user=self.user)
        home = self.sip_domains["101"]
        # another domain of the company, which the caller cannot use
        office = (
            self.env["voiceml.sip.domain"]
            .with_context(voiceml_sync=True)
            .create(
                {
                    "domain_name": "office.example.com",
                    "sip_registration": True,
                    "sid": sid("SD", 499),
                }
            )
        )
        refused = [
            # the caller wrote the host of a domain it did not call into
            {"From": "sip:101@sip.example.com", "SipDomainSid": office.sid},
            # no domain named, or one that is not the company's
            {"From": "sip:101@sip.example.com", "SipDomainSid": ""},
            {"From": "sip:101@sip.example.com", "SipDomainSid": sid("SD", 498)},
            {"From": "sip:101@sip.example.com", "SipDomainSid": home.sid + "\n"},
        ]
        for index, extra in enumerate(refused, start=60):
            root = self.sip_call(CallSid=sid("CA", index), To="+15005550999", **extra)
            self.assertEqual([element.tag for element in root], ["Hangup"], extra)
            self.assertFalse(
                self.env["voiceml.call"].search([("sid", "=", sid("CA", index))])
            )
        # the host in From does not decide: the provider may name a regional edge
        root = self.sip_call(
            CallSid=sid("CA", 66),
            From="sip:101@sip.us1.example.com",
            SipDomainSid=home.sid,
            To="+15005550999",
        )
        self.assertEqual([element.tag for element in root], ["Dial"])
        self.assertEqual(
            self.env["voiceml.call"].search([("sid", "=", sid("CA", 66))]).user_id,
            known.user_id,
        )

    def test_sip_origin_with_one_user_name_in_two_lists_is_refused(self):
        self._sip_caller()
        first = self._sip_extension("101", user=self.user)
        domain = self.sip_domains["101"]
        other = new_test_user(
            self.env,
            "vml_sip_twin",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        second_list = (
            self.env["voiceml.sip.credential.list"]
            .with_context(voiceml_sync=True)
            .create({"friendly_name": "Second"})
        )
        self._sip_extension(
            "101", user=other, domain=domain, credential_list=second_list
        )
        domain.with_context(voiceml_sync=True).write(
            {
                "register_credential_list_ids": [
                    (6, 0, (first.credential_list_id | second_list).ids)
                ],
                "call_credential_list_ids": [
                    (6, 0, (first.credential_list_id | second_list).ids)
                ],
            }
        )
        # which of the two authenticated is unknown: neither user gets the call
        root = self.sip_call(
            CallSid=sid("CA", 67), From="sip:101@sip.example.com", To="+15005550999"
        )
        self.assertEqual([element.tag for element in root], ["Hangup"])
        self.assertFalse(self.env["voiceml.call"].search([("sid", "=", sid("CA", 67))]))

    def test_number_to_user(self):
        root = self.inbound()
        (dial,) = root
        self.assertEqual(dial.tag, "Dial")
        self.assertEqual(dial.get("timeout"), "25")
        self.assertEqual(
            dial.get("action"), f"{BASE_URL}/voiceml/webhook/dial/{self.user.id}"
        )
        (number,) = dial
        self.assertEqual(number.text, "+15005550200")
        self.assertEqual(
            number.get("url"), f"{BASE_URL}/voiceml/webhook/screen/{self.user.id}"
        )
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertEqual(
            (call.direction, call.user_id, call.partner_id),
            ("inbound", self.user, self.partner),
        )
        self.inbound()  # a retried webhook does not log twice
        self.assertEqual(self.env["voiceml.call"].search_count([]), 1)

    def test_number_without_screening(self):
        self.user.voiceml_screen = False
        self.assertIsNone(self.inbound()[0][0].get("url"))

    def test_number_records_calls(self):
        self.number.with_context(voiceml_sync=True).record_calls = True
        (dial,) = self.inbound()
        self.assertEqual(dial.get("record"), "record-from-answer")
        self.assertEqual(
            dial.get("recordingStatusCallback"), f"{BASE_URL}/voiceml/webhook/recording"
        )
        self.number.with_context(voiceml_sync=True).record_calls = False
        self.assertIsNone(self.inbound(2)[0].get("record"))

    def test_call_record_requires_a_target_and_legacy_calls_still_route(self):
        with self.assertRaisesRegex(ValidationError, "target model"):
            self.number.call_record = True
        self.number.write(
            {
                "target_model_id": self.env["ir.model"]._get_id("res.partner"),
                "call_record": True,
            }
        )
        with self.assertRaisesRegex(ValidationError, "target model"):
            self.number.target_model_id = False
        # Simulate the FK being set null when the target model is uninstalled.
        self.number.flush_recordset()
        self.env.cr.execute(
            "UPDATE voiceml_number SET target_model_id = NULL WHERE id = %s",
            [self.number.id],
        )
        self.number.invalidate_recordset(["target_model_id"])
        with self.assertLogs(VoiceMLWebhooks.__module__, level="WARNING") as log:
            (dial,) = self.inbound()
        self.assertIn("missing target model", log.output[0])
        self.assertEqual(dial.tag, "Dial")
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertTrue(call)
        self.assertFalse(call.record_model_id)

    def test_number_cannot_route_to_another_company_queue(self):
        other = self.env["res.company"].create({"name": "Other routing company"})
        queue = (
            self.env["voiceml.queue"]
            .sudo()
            .create({"name": "Foreign", "company_id": other.id})
        )
        with self.assertRaises(UserError):
            self.number.sudo().with_context(voiceml_sync=True).write(
                {"queue_id": queue.id, "user_id": False}
            )

    def test_call_record_autocreated(self):
        self.number.with_context(voiceml_sync=True).write(
            {
                "target_model_id": self.env["ir.model"]._get("res.partner").id,
                "call_record": True,
            }
        )
        self.inbound()  # a known caller: the record links the existing contact
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        record = self.env["res.partner"].browse(call.record_res_id)
        self.assertEqual(
            (record.name, record.parent_id), ("Call from Caller Co", self.partner)
        )
        # an unknown caller: a contact is made, then the record links it
        self.call(
            "/voiceml/webhook/number",
            CallSid=sid("CA", 2),
            From="+15005550999",
            To=LINE,
            Direction="inbound",
        )
        second = self.env["voiceml.call"].search([("sid", "=", sid("CA", 2))])
        self.assertEqual(second.partner_id.phone, "+15005550999")
        self.assertEqual(
            self.env["res.partner"].browse(second.record_res_id).parent_id,
            second.partner_id,
        )
        # the switch off creates nothing
        self.number.with_context(voiceml_sync=True).call_record = False
        self.call(
            "/voiceml/webhook/number",
            CallSid=sid("CA", 3),
            From="+15005550998",
            To=LINE,
            Direction="inbound",
        )
        third = self.env["voiceml.call"].search([("sid", "=", sid("CA", 3))])
        self.assertFalse(third.record_res_id)

    def test_ring_group(self):
        second = new_test_user(
            self.env,
            "vml_ring2",
            groups="base.group_user",
            voiceml_phone="+15005550201",
        )
        self.number.with_context(voiceml_sync=True).write(
            {
                "user_id": False,
                "ring_user_ids": [Command.set([self.user.id, second.id])],
                "ring_timeout": 30,
            }
        )
        (dial,) = self.inbound()
        self.assertEqual(
            (dial.tag, dial.get("timeout"), dial.get("action")),
            ("Dial", "30", f"{BASE_URL}/voiceml/webhook/ring/dial/{self.number.id}"),
        )
        self.assertEqual([leg.text for leg in dial], ["+15005550200", "+15005550201"])
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertEqual(call.ring_user_ids, self.user | second)
        self.assertFalse(call.user_id, "who answers is not known; nobody is guessed")
        self.assertEqual(
            self.env["voiceml.call"].with_user(self.user).search([]),
            call,
            "a member sees the group's call",
        )
        # nobody answers: the group voicemail
        self.number.with_context(voiceml_sync=True).ring_greeting = "All busy."
        path = f"/voiceml/webhook/ring/dial/{self.number.id}"
        say, record = self.call(path, CallSid=sid("CA", 1), DialCallStatus="no-answer")
        self.assertEqual(
            (say.tag, say.text, record.tag), ("Say", "All busy.", "Record")
        )
        self.assertEqual(
            self.call(
                path,
                CallSid=sid("CA", 1),
                DialCallStatus="completed",
                DialBridged="true",
            )[0].tag,
            "Hangup",
        )
        # a voicemail left for the group tells every member
        self.post(
            "/voiceml/webhook/voicemail",
            {
                "CallSid": sid("CA", 1),
                "RecordingSid": sid("RE", 7),
                "RecordingStatus": "completed",
            },
        )
        notices = self.env["mail.message"].search([("subject", "=", "New voicemail")])
        self.assertEqual(len(notices), 1)
        self.assertEqual(
            set(notices.partner_ids.ids),
            set((self.user.partner_id | second.partner_id).ids),
        )
        # the members are those the call rang, not the group as it is today
        self.number.with_context(voiceml_sync=True).ring_user_ids = [
            Command.unlink(second.id)
        ]
        self.assertEqual(call._voiceml_voicemail_targets(), self.user | second)
        # a group with no reachable member goes straight to voicemail
        empty = new_test_user(self.env, "vml_ring_none", groups="base.group_user")
        self.number.with_context(voiceml_sync=True).ring_user_ids = [
            Command.set([empty.id])
        ]
        self.assertEqual([e.tag for e in self.inbound(2)], ["Say", "Record"])

    def test_ring_group_voicemail_reaches_members_who_were_not_rung(self):
        later = fields.Datetime.now() + timedelta(hours=1)
        away = new_test_user(
            self.env,
            "vml_ring_away",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550202",
        )
        away.voiceml_dnd_until = later
        self.number.with_context(voiceml_sync=True).write(
            {"user_id": False, "ring_user_ids": [Command.set([self.user.id, away.id])]}
        )
        (dial,) = self.inbound()
        self.assertEqual([leg.text for leg in dial], ["+15005550200"], "DND not rung")
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertEqual(call.ring_user_ids, self.user | away)
        self.assertEqual(self.env["voiceml.call"].with_user(away).search([]), call)
        # everyone in Do Not Disturb: the group greeting, and every member is told
        self.user.voiceml_dnd_until = later
        self.assertEqual([e.tag for e in self.inbound(2)], ["Say", "Record"])
        self.post(
            "/voiceml/webhook/voicemail",
            {
                "CallSid": sid("CA", 2),
                "RecordingSid": sid("RE", 8),
                "RecordingStatus": "completed",
            },
        )
        notice = self.env["mail.message"].search([("subject", "=", "New voicemail")])
        self.assertEqual(
            set(notice.partner_ids.ids),
            set((self.user.partner_id | away.partner_id).ids),
        )

    def test_a_full_ring_group_stays_within_ten_dial_legs(self):
        self.company.write(
            {
                "voiceml_phone_enabled": True,
                "voiceml_signing_key_sid": "SK" + "2" * 32,
                "voiceml_signing_key_secret": "test-signing-secret",
                "voiceml_phone_app_sid": "AP" + "3" * 32,
            }
        )
        members = self.env["res.users"]
        for index in range(10):
            member = new_test_user(
                self.env,
                f"vml_ring_full_{index}",
                groups="base.group_user,voiceml_connector.group_voiceml_user",
                voiceml_phone=f"+150055503{index:02d}",
            )
            member.voiceml_ring_browser = True
            members |= member
        self.number.with_context(voiceml_sync=True).write(
            {"user_id": False, "ring_user_ids": [Command.set(members.ids)]}
        )
        (dial,) = self.inbound()
        # both providers refuse an eleventh noun: one leg for each member
        self.assertEqual(len(dial), 10)
        self.assertEqual({leg.tag for leg in dial}, {"Client"})

    def test_call_status_as_a_dial_action_hangs_up(self):
        """The <Dial action> of SIP numbers and extensions answers TwiML.

        An empty answer would be a document error (12100) and make the provider
        play its application error to a caller still on the line.
        """
        path = "/voiceml/webhook/call-status"
        self.inbound()
        for status in ("no-answer", "busy", "failed", "completed"):
            response = self.post(
                path,
                {
                    "CallSid": sid("CA", 1),
                    "CallStatus": "in-progress",
                    "DialCallStatus": status,
                },
            )
            self.assertEqual(response.status_code, 200, status)
            self.assertEqual(
                [e.tag for e in ET.fromstring(response.content)], ["Hangup"]
            )
        # a status callback alone is answered with nothing
        response = self.post(path, {"CallSid": sid("CA", 1), "CallStatus": "completed"})
        self.assertEqual(response.status_code, 204)

    def test_missed_call_notification(self):
        self.inbound()  # log the call, so the missed notice names the caller
        path = f"/voiceml/webhook/dial/{self.user.id}"

        def missed_notices(user):
            return self.env["mail.message"].search(
                [
                    ("partner_ids", "in", user.partner_id.ids),
                    ("subject", "=", "Missed call"),
                ]
            )

        # Retries of every missed status produce one notice for this call.
        for status in ("no-answer", "busy", "failed", "no-answer", "failed"):
            root = self.call(path, CallSid=sid("CA", 1), DialCallStatus=status)
            self.assertIsNotNone(root.find("Record"))
        self.assertEqual(len(missed_notices(self.user)), 1)
        self.assertIn("Caller Co", missed_notices(self.user).body)
        # a declined screening is not a miss, and a bridged call neither
        self.call(
            path, CallSid=sid("CA", 1), DialCallStatus="completed", DialBridged="false"
        )
        self.call(
            path, CallSid=sid("CA", 1), DialCallStatus="completed", DialBridged="true"
        )
        self.assertEqual(len(missed_notices(self.user)), 1)

        # Unknown and deleted calls never notify anyone.
        self.call(path, CallSid=sid("CA", 99), DialCallStatus="no-answer")
        self.call(path, CallSid="", DialCallStatus="no-answer")
        self.inbound(4)
        self.env["voiceml.call"].search([("sid", "=", sid("CA", 4))]).unlink()
        self.call(path, CallSid=sid("CA", 4), DialCallStatus="failed")
        self.assertEqual(len(missed_notices(self.user)), 1)

        # A call routed to another user does not notify the callback user.
        other = new_test_user(
            self.env,
            "vml_missed_other",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550299",
        )
        self.inbound(5)
        self.call(
            f"/voiceml/webhook/dial/{other.id}",
            CallSid=sid("CA", 5),
            DialCallStatus="no-answer",
        )
        self.assertEqual(len(missed_notices(other)), 0)
        self.assertEqual(len(missed_notices(self.user)), 1)
        # The intended user is notified, and a different call notifies again.
        self.call(path, CallSid=sid("CA", 5), DialCallStatus="busy")
        self.assertEqual(len(missed_notices(self.user)), 2)

        # Another genuinely different call notifies again.
        self.inbound(6)
        self.call(path, CallSid=sid("CA", 6), DialCallStatus="no-answer")
        self.call(path, CallSid=sid("CA", 6), DialCallStatus="failed")
        self.assertEqual(len(missed_notices(self.user)), 3)

    def test_business_hours_default_to_the_companys_timezone(self):
        Number = self.env["voiceml.number"].with_context(voiceml_sync=True)
        self.company.partner_id.tz = "Europe/Brussels"
        made = Number.create({"phone": "+15005550077", "sid": sid("PN", 77)})
        self.assertEqual(made.business_hours_tz, "Europe/Brussels")
        self.company.partner_id.tz = False
        made = Number.create({"phone": "+15005550078", "sid": sid("PN", 78)})
        self.assertEqual(made.business_hours_tz, "UTC")

    def test_business_hours_closed(self):
        self.number.with_context(voiceml_sync=True).write(
            {
                "business_hours": True,
                "business_hours_tz": "UTC",
                "open_fri": 9.0,
                "close_fri": 17.0,
            }
        )
        fixed = datetime(2026, 12, 11, 20, 0, tzinfo=ZoneInfo("UTC"))
        with patch(
            "odoo.addons.voiceml_connector.models.voiceml_number.datetime"
        ) as clock:
            clock.now.return_value = fixed
            say, hangup = self.inbound()
            self.assertEqual(
                (say.tag, say.text, hangup.tag),
                (
                    "Say",
                    "We are closed right now. Please call back during business hours.",
                    "Hangup",
                ),
            )
            self.number.with_context(voiceml_sync=True).closed_action = "voicemail"
            root = self.inbound(2)
        self.assertEqual(
            [e.tag for e in root], ["Say", "Record"], "closed -> voicemail"
        )
        # inside the window the user is dialled again
        fixed = datetime(2026, 12, 11, 12, 0, tzinfo=ZoneInfo("UTC"))
        with patch(
            "odoo.addons.voiceml_connector.models.voiceml_number.datetime"
        ) as clock:
            clock.now.return_value = fixed
            self.assertEqual(self.inbound(3)[0].tag, "Dial")

    def test_holiday_hours(self):
        """A holiday replaces the weekday's hours on the inbound route."""
        self.number.with_context(voiceml_sync=True).write(
            {"business_hours": True, "business_hours_tz": "UTC"}
        )
        # 2026-12-11 is a Friday, open 9 to 17; the holiday is open 13 to 14
        self.env["voiceml.holiday"].create(
            {
                "number_id": self.number.id,
                "name": "Staff party",
                "date": "2026-12-11",
                "open": 13.0,
                "close": 14.0,
            }
        )
        for hour, expected in (
            (12, ["Say", "Hangup"]),
            (13, ["Dial"]),
            (15, ["Say", "Hangup"]),
        ):
            fixed = datetime(2026, 12, 11, hour, 0, tzinfo=ZoneInfo("UTC"))
            with patch(
                "odoo.addons.voiceml_connector.models.voiceml_number.datetime"
            ) as clock:
                clock.now.return_value = fixed
                self.assertEqual([e.tag for e in self.inbound(hour)], expected)

    def test_closed_message_for_a_user_without_phone(self):
        """The schedule comes first: a closed number plays its message."""
        self.user.voiceml_phone = False
        self.number.with_context(voiceml_sync=True).write(
            {"business_hours": True, "open_fri": 9.0, "close_fri": 17.0}
        )
        fixed = datetime(2026, 12, 11, 20, 0, tzinfo=ZoneInfo("UTC"))
        with patch(
            "odoo.addons.voiceml_connector.models.voiceml_number.datetime"
        ) as clock:
            clock.now.return_value = fixed
            self.assertEqual([e.tag for e in self.inbound()], ["Say", "Hangup"])
            clock.now.return_value = fixed.replace(hour=12)
            say, record = self.inbound(2)
        self.assertEqual((say.text, record.tag), ("Leave a message for Ann.", "Record"))

    def _menu(self, **option):
        menu = self.env["voiceml.menu"].create(
            {
                "name": "Main",
                "option_ids": [Command.create({"digit": "1", "label": "x", **option})],
            }
        )
        self.number.with_context(voiceml_sync=True).write(
            {"user_id": False, "menu_id": menu.id}
        )
        return menu

    def test_menu_user_owns_the_call(self):
        """A caller a menu sends to a user is that user's call and voicemail."""
        menu = self._menu(user_id=self.user.id)
        self.inbound()
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertFalse(call.user_id)
        (dial,) = self.call(
            f"/voiceml/webhook/menu/{menu.id}", CallSid=sid("CA", 1), Digits="1"
        )
        self.assertEqual(dial.tag, "Dial")
        self.assertEqual(call.user_id, self.user)
        self.assertEqual(self.env["voiceml.call"].with_user(self.user).search([]), call)
        self.call(
            f"/voiceml/webhook/dial/{self.user.id}",
            CallSid=sid("CA", 1),
            DialCallStatus="no-answer",
        )
        self.post(
            "/voiceml/webhook/voicemail",
            {
                "CallSid": sid("CA", 1),
                "RecordingSid": sid("RE", 7),
                "RecordingStatus": "completed",
            },
        )
        for subject in ("Missed call", "New voicemail"):
            notice = self.env["mail.message"].search([("subject", "=", subject)])
            self.assertEqual(notice.partner_ids, self.user.partner_id, subject)

    def test_a_silent_caller_hears_the_menu_again_then_goodbye(self):
        menu = self._menu(action="hangup")
        silent = f"{BASE_URL}/voiceml/webhook/menu/{menu.id}/silent"
        root = self.inbound()
        self.assertEqual([element.tag for element in root], ["Gather", "Redirect"])
        self.assertEqual(root[1].text, f"{silent}/1")
        for attempt in (1, 2):
            root = self.call(
                f"/voiceml/webhook/menu/{menu.id}/silent/{attempt}",
                CallSid=sid("CA", 1),
            )
            self.assertEqual([element.tag for element in root], ["Gather", "Redirect"])
            self.assertEqual(root[1].text, f"{silent}/{attempt + 1}")
            self.assertNotIn("not a valid", root[0][0].text, "silence is no mistake")
        root = self.call(
            f"/voiceml/webhook/menu/{menu.id}/silent/3", CallSid=sid("CA", 1)
        )
        self.assertEqual([element.tag for element in root], ["Say", "Hangup"])
        # a key still routes, whenever it comes
        root = self.call(
            f"/voiceml/webhook/menu/{menu.id}", CallSid=sid("CA", 1), Digits="1"
        )
        self.assertEqual([element.tag for element in root], ["Hangup"])

    @mute_logger("odoo.sql_db")
    def test_an_option_never_leads_nowhere(self):
        menu = self._menu(user_id=self.user.id)
        more = self.env["voiceml.menu"].create({"name": "More"})
        self.env["voiceml.menu.option"].create(
            {"menu_id": menu.id, "digit": "2", "label": "More", "submenu_id": more.id}
        )
        # a menu an option opens stays
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            more.unlink()
        # the option's user is gone (deleted, the link set to null)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE voiceml_menu_option SET user_id = NULL WHERE menu_id = %s "
            "AND digit = '1'",
            (menu.id,),
        )
        self.env.invalidate_all()
        (gather, _again) = self.inbound()
        self.assertNotIn("Press 1", gather[0].text)
        self.assertIn("Press 2 for More.", gather[0].text)
        (gather, _again) = self.call(
            f"/voiceml/webhook/menu/{menu.id}", CallSid=sid("CA", 1), Digits="1"
        )
        self.assertEqual(gather.tag, "Gather")
        self.assertTrue(gather[0].text.startswith(menu.invalid))

    def test_a_menu_or_app_keeps_the_company_of_its_numbers(self):
        menu = self._menu(action="hangup")
        far = self.env["res.company"].create({"name": "Far"})
        with self.assertRaises(UserError), self.cr.savepoint():
            menu.company_id = far
        foreign = self.env["voiceml.menu"].create(
            {"name": "Far menu", "company_id": far.id}
        )
        with self.assertRaises(UserError), self.cr.savepoint():
            self.number.with_context(voiceml_sync=True).menu_id = foreign
        app = self.env["voiceml.app"].create(
            {"name": "Hello", "markup": "<Response><Say>Hi</Say></Response>"}
        )
        self.number.with_context(voiceml_sync=True).write(
            {"menu_id": False, "app_id": app.id}
        )
        with self.assertRaises(UserError), self.cr.savepoint():
            app.company_id = far

    def test_menu_survives_bad_data(self):
        menu = self._menu(phone="+15005550999")
        # data no constraint lets in any more: a doubled key, a foreign submenu
        self.env.cr.execute(
            "ALTER TABLE voiceml_menu_option "
            "DROP CONSTRAINT IF EXISTS voiceml_menu_option_digit_uniq"
        )
        far = self.env["res.company"].create({"name": "Far"})
        foreign = self.env["voiceml.menu"].create({"name": "Far menu"})
        self.env["voiceml.menu.option"].create(
            [
                {"menu_id": menu.id, "digit": "2", "label": "y", "action": "hangup"},
                {
                    "menu_id": menu.id,
                    "digit": "3",
                    "label": "z",
                    "submenu_id": foreign.id,
                },
            ]
        )
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE voiceml_menu_option SET digit = '1' WHERE menu_id = %s "
            "AND digit = '2'",
            (menu.id,),
        )
        self.env.cr.execute(
            "UPDATE voiceml_menu SET company_id = %s WHERE id = %s",
            (far.id, foreign.id),
        )
        self.env.invalidate_all()
        path = f"/voiceml/webhook/menu/{menu.id}"
        (dial,) = self.call(path, CallSid=sid("CA", 1), Digits="1")
        self.assertEqual((dial.tag, dial[0].text), ("Dial", "+15005550999"))
        say, hangup = self.call(path, CallSid=sid("CA", 1), Digits="3")
        self.assertEqual(
            (say.text, hangup.tag), ("Sorry, this option is not available.", "Hangup")
        )

    def test_call_record_for_apps_and_agents(self):
        """Create a Record From Calls works whatever the number routes to."""
        app = self.env["voiceml.app"].create(
            {
                "name": "Hi",
                "app_type": "markup",
                "markup": "<Response><Hangup/></Response>",
            }
        )
        agent = self.env["voiceml.agent"].create({"name": "Support"})
        self.company.voiceml_relay_url = "wss://relay.example.com"
        target = {
            "target_model_id": self.env["ir.model"]._get("res.partner").id,
            "call_record": True,
        }
        routes = (({"app_id": app.id}, "Hangup"), ({"agent_id": agent.id}, "Connect"))
        for n, (route, tag) in enumerate(routes, start=1):
            self.number.with_context(voiceml_sync=True).write(
                {"user_id": False, "app_id": False, **route, **target}
            )
            self.assertEqual(self.inbound(n)[0].tag, tag)
            call = self.env["voiceml.call"].search([("sid", "=", sid("CA", n))])
            record = self.env["res.partner"].browse(call.record_res_id)
            self.assertEqual(
                (call.record_model_id.model, record.name, record.parent_id),
                ("res.partner", "Call from Caller Co", self.partner),
                route,
            )
        self.assertEqual(call.agent_id, agent)
        # without the switch an app call makes no record
        self.number.with_context(voiceml_sync=True).write(
            {"agent_id": False, "app_id": app.id, "call_record": False}
        )
        self.inbound(3)
        self.assertFalse(
            self.env["voiceml.call"].search([("sid", "=", sid("CA", 3))]).record_res_id
        )

    def test_log_keeps_what_a_later_request_knows(self):
        """A status callback that logs the call first loses nothing."""
        path = "/voiceml/webhook/call-status"
        self.post(
            path,
            {
                "CallSid": sid("CA", 1),
                "CallStatus": "ringing",
                "Direction": "inbound",
                "To": LINE,
            },
        )
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertFalse(call.user_id or call.partner_id)
        self.inbound()
        self.assertEqual((call.user_id, call.status), (self.user, "ringing"))
        other = new_test_user(self.env, "vml_later", groups="base.group_user")
        Call = self.env["voiceml.call"]
        again = Call._voiceml_log(
            self.company,
            sid("CA", 1),
            "inbound",
            CALLER,
            LINE,
            user_id=other.id,
            partner_id=self.partner.id,
        )
        self.assertEqual(
            (again, call.user_id, call.partner_id),
            (call, self.user, self.partner),
            "what is known stays; what is missing is filled",
        )
        # the lookup missed a call logged meanwhile: the SID is still logged once
        raced = Call._voiceml_log(
            self.company, sid("CA", 1), "inbound", CALLER, LINE, call=Call.browse()
        )
        self.assertEqual(raced, call)
        self.assertEqual(Call.search_count([("sid", "=", sid("CA", 1))]), 1)

    def test_a_call_logged_by_a_concurrent_request_runs_the_request_again(self):
        """The SID is taken, by a row this transaction cannot see yet.

        A concurrent request logged it and committed after this transaction
        began (REPEATABLE READ): only a fresh transaction sees it, so a webhook
        that has asked nothing of the provider yet runs again.
        """
        Call = self.env["voiceml.call"]

        def taken_elsewhere(self, vals_list):
            raise UniqueViolation()

        with patch.object(type(Call), "create", taken_elsewhere):
            with self.assertRaises(ConcurrencyError):
                Call._voiceml_log(
                    self.company, sid("CA", 7), "inbound", CALLER, LINE, retry=True
                )
            # elsewhere, nothing is dropped silently
            with self.assertLogs(
                "odoo.addons.voiceml_connector.models.voiceml_call", "WARNING"
            ):
                logged = Call._voiceml_log(
                    self.company, sid("CA", 7), "inbound", CALLER, LINE
                )
        self.assertFalse(logged)

    def test_strict_numbers_in_requests(self):
        """Digits of other scripts pass str.isdigit; they are not numbers."""
        caller_id = self.env["voiceml.caller.id"].create({"phone": "+15005550300"})
        caller_id.sudo().state = "pending"
        response = self.post(
            "/voiceml/webhook/caller-id",
            {"VerificationStatus": "failed"},
            "caller_id=%C2%B2",
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(caller_id.state, "pending")
        self.inbound()
        response = self.post(
            "/voiceml/webhook/call-status",
            {"CallSid": sid("CA", 1), "CallStatus": "completed", "CallDuration": "²"},
        )
        self.assertEqual(response.status_code, 204)
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertEqual((call.status, call.duration), ("completed", 0))

    def test_long_transcription_is_kept(self):
        self.inbound()
        text = "word " * 2400  # 12,000 characters: longer than any other field
        self.post(
            "/voiceml/webhook/transcription",
            {
                "CallSid": sid("CA", 1),
                "TranscriptionStatus": "completed",
                "TranscriptionText": text + "x" * 20000,
                "From": CALLER + "9" * 2000,
            },
        )
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertEqual(len(call.voicemail_transcript), 20000)
        self.assertTrue(call.voicemail_transcript.startswith(text))

    def test_user_without_phone_goes_to_voicemail(self):
        self.user.voiceml_phone = False
        say, record = self.inbound()
        self.assertEqual(say.text, "Leave a message for Ann.")
        self.assertEqual(record.get("action"), f"{BASE_URL}/voiceml/webhook/voicemail")

    def test_voicemail_transcription(self):
        self.company.voiceml_transcribe_voicemail = True
        self.user.voiceml_phone = False
        say, record = self.inbound()
        self.assertEqual(record.get("transcribe"), "true")
        self.assertEqual(
            record.get("transcribeCallback"),
            f"{BASE_URL}/voiceml/webhook/transcription",
        )
        self.company.voiceml_transcribe_voicemail = False
        self.assertIsNone(self.inbound(2)[1].get("transcribe"))
        # a failed transcription is dropped; the completed one is stored once
        for status, text in (("failed", "never"), ("completed", "Please call me back")):
            self.post(
                "/voiceml/webhook/transcription",
                {
                    "CallSid": sid("CA", 1),
                    "TranscriptionStatus": status,
                    "TranscriptionText": text,
                },
            )
        call = self.env["voiceml.call"].search([("sid", "=", sid("CA", 1))])
        self.assertEqual(call.voicemail_transcript, "Please call me back")
        self.post(
            "/voiceml/webhook/transcription",
            {
                "CallSid": sid("CA", 1),
                "TranscriptionStatus": "completed",
                "TranscriptionText": "ignored",
            },
        )
        self.assertEqual(call.voicemail_transcript, "Please call me back")
        bad = self.post(
            "/voiceml/webhook/transcription",
            {
                "CallSid": sid("CA", 1),
                "TranscriptionStatus": "completed",
                "TranscriptionText": "x",
            },
            signature="bad",
        )
        self.assertEqual(bad.status_code, 403)

    def test_unrouted_and_unknown_numbers(self):
        self.number.with_context(voiceml_sync=True).user_id = False
        for root in (self.inbound(), self.inbound(2, to="+15005550999")):
            self.assertEqual([el.tag for el in root], ["Say", "Hangup"])

    def test_screening(self):
        self.inbound()
        path = f"/voiceml/webhook/screen/{self.user.id}"
        gather, hangup = self.call(
            path, CallSid=sid("CA", 2), ParentCallSid=sid("CA", 1)
        )
        self.assertEqual(
            (gather.tag, hangup.tag, gather.get("numDigits")), ("Gather", "Hangup", "1")
        )
        self.assertIn("Caller Co", gather[0].text)
        self.assertEqual(
            len(self.call(path, CallSid=sid("CA", 2), Digits="1")),
            0,
            "accepted: connect",
        )
        for digits in ("2", "", "#"):
            self.assertEqual(
                [e.tag for e in self.call(path, CallSid=sid("CA", 2), Digits=digits)],
                ["Hangup"],
            )

    def test_dial_outcomes(self):
        path = f"/voiceml/webhook/dial/{self.user.id}"
        for status in ("no-answer", "busy", "failed"):
            say, record = self.call(path, CallSid=sid("CA", 1), DialCallStatus=status)
            self.assertEqual(
                (say.tag, record.tag, record.get("maxLength")), ("Say", "Record", "120")
            )
        self.assertEqual(
            self.call(path, CallSid=sid("CA", 1), DialCallStatus="completed")[0].tag,
            "Hangup",
        )
        for bridged, tags in (("true", ["Hangup"]), ("false", ["Say", "Record"])):
            root = self.call(
                path,
                CallSid=sid("CA", 1),
                DialCallStatus="completed",
                DialBridged=bridged,
            )
            self.assertEqual(
                [e.tag for e in root], tags, "declined screening is not an answer"
            )
        far = self.env["res.company"].create({"name": "Far"})
        other = new_test_user(
            self.env,
            "vml_far",
            groups="base.group_user",
            company_id=far.id,
            company_ids=far.ids,
        )
        root = self.call(f"/voiceml/webhook/dial/{other.id}", DialCallStatus="busy")
        self.assertEqual(
            root[0].tag, "Hangup", "users of other companies are not reachable"
        )

    def test_voicemail_and_recording(self):
        other = new_test_user(
            self.env,
            "vml_agent_other",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        self.inbound()
        call = self.env["voiceml.call"].search([])
        root = self.call(
            "/voiceml/webhook/voicemail",
            CallSid=sid("CA", 1),
            RecordingSid=sid("RE", 1),
        )
        self.assertEqual(root[-1].tag, "Hangup")
        self.assertFalse(call.voicemail_sid, "the action alone does not store")
        for status in ("in-progress", "completed", "completed"):
            response = self.post(
                "/voiceml/webhook/voicemail",
                {
                    "CallSid": sid("CA", 1),
                    "RecordingSid": sid("RE", 1),
                    "RecordingStatus": status,
                },
            )
            self.assertEqual(response.status_code, 204)
        self.assertEqual(call.voicemail_sid, sid("RE", 1))
        notice = self.env["mail.message"].search(
            [("partner_ids", "in", self.user.partner_id.ids)]
        )
        self.assertEqual(len(notice), 1, "the user is told once, not per callback")
        self.assertIn("Caller Co", notice.body)
        self.post(
            "/voiceml/webhook/recording",
            {
                "CallSid": sid("CA", 1),
                "RecordingSid": "RE-bad",
                "RecordingStatus": "completed",
            },
        )
        self.assertFalse(call.recording_sid)
        self.post(
            "/voiceml/webhook/recording",
            {
                "CallSid": sid("CA", 1),
                "RecordingSid": sid("RE", 2),
                "RecordingStatus": "completed",
            },
        )
        self.assertEqual(call.recording_sid, sid("RE", 2))
        self.post(
            "/voiceml/webhook/recording",
            {
                "CallSid": sid("CA", 1),
                "RecordingSid": sid("RE", 3),
                "RecordingStatus": "completed",
            },
            query="part=transfer",
        )
        self.assertEqual(call.transfer_recording_sid, sid("RE", 3))
        notices = self.env["mail.message"].search([("subject", "=", "New voicemail")])
        self.assertEqual(len(notices), 1, "a recording never notifies anyone")
        self.assertEqual(notices.partner_ids, self.user.partner_id)
        self.assertNotIn(other.partner_id, notices.partner_ids)

    def test_call_status(self):
        self.inbound()
        call = self.env["voiceml.call"].search([])
        path = "/voiceml/webhook/call-status"
        for status in ("ringing", "in-progress", "ringing", "bogus"):
            self.post(path, {"CallSid": sid("CA", 1), "CallStatus": status})
        self.assertEqual(call.status, "in-progress", "status only moves forward")
        self.post(
            path,
            {"CallSid": sid("CA", 1), "CallStatus": "completed", "CallDuration": "42"},
        )
        self.post(
            path,
            {"CallSid": sid("CA", 1), "CallStatus": "completed", "CallDuration": "99"},
        )
        self.assertEqual((call.status, call.duration), ("completed", 42))
        self.assertEqual(
            self.partner.message_ids[:1].body.count("42"),
            1,
            "one summary on the partner",
        )
        # unknown SIDs: created only for inbound calls to our own numbers
        self.post(
            path,
            {
                "CallSid": sid("CA", 5),
                "CallStatus": "completed",
                "Direction": "inbound",
                "To": LINE,
            },
        )
        self.post(
            path,
            {
                "CallSid": sid("CA", 6),
                "CallStatus": "completed",
                "Direction": "inbound",
                "To": "+1999",
            },
        )
        self.post(
            path,
            {
                "CallSid": sid("CA", 7),
                "CallStatus": "completed",
                "Direction": "outbound-api",
            },
        )
        self.assertEqual(
            self.env["voiceml.call"].search([]).mapped("sid"),
            [sid("CA", 5), sid("CA", 1)],
        )

    def test_caller_id_verification(self):
        caller_id = self.env["voiceml.caller.id"].create({"phone": "+15005550300"})
        caller_id.sudo().state = "pending"
        path, query = "/voiceml/webhook/caller-id", f"caller_id={caller_id.id}"
        response = self.post(
            path, {"VerificationStatus": "success", "OutgoingCallerIdSid": "bad"}, query
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(caller_id.state, "failed")
        caller_id.sudo().state = "pending"
        self.post(
            path,
            {
                "VerificationStatus": "success",
                "OutgoingCallerIdSid": sid("PN", 7) + "\n",
            },
            query,
        )
        self.assertEqual((caller_id.state, caller_id.sid), ("failed", False))
        caller_id.sudo().state = "pending"
        self.post(path, {"VerificationStatus": "success"}, query + "%0A")
        self.assertEqual(caller_id.state, "pending", "not this record's number")
        self.post(
            path,
            {"VerificationStatus": "success", "OutgoingCallerIdSid": sid("PN", 7)},
            query,
        )
        self.assertEqual((caller_id.state, caller_id.sid), ("validated", sid("PN", 7)))
        self.post(path, {"VerificationStatus": "failed"}, query)
        self.assertEqual(caller_id.state, "validated", "only pending entries change")
        response = self.post(
            path, {"VerificationStatus": "success"}, f"caller_id={caller_id.id}&x=1"
        )
        self.assertEqual(response.status_code, 204)
