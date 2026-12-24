import json
import os
from contextlib import contextmanager
from unittest.mock import patch

import httpx
from voiceml.webhooks import compute_signature

from odoo.tests import HttpCase, TransactionCase

from ..tools import client

# the suite runs once per provider profile: VOICEML_TEST_PROVIDER=twilio
PROVIDER = os.environ.get("VOICEML_TEST_PROVIDER", "voiceml")
ACCOUNT_SID = "AC" + "0123456789abcdef" * 2
API_KEY = "test-api-key"


BASE_URL = "https://odoo.example.com"


# requests that reached the provider's stand-in outside ``mock_api``
UNMOCKED = []


class Offline(httpx.BaseTransport):
    """The provider as the suites see it outside ``mock_api``: unreachable.

    A test that reaches it would otherwise send a request to the provider's
    real API, and depend on the network answering or failing fast. Each such
    request is refused at once and fails the test (``VoiceMLSetup``).
    """

    def handle_request(self, request):
        UNMOCKED.append(f"{request.method} {request.url}")
        raise httpx.ConnectError("no provider in the tests", request=request)


OFFLINE = httpx.Client(transport=Offline())


class VoiceMLSetup:
    @classmethod
    def _voiceml_setup(cls):
        cls.company = cls.env.company
        cls.company.write(
            {
                "voiceml_provider": PROVIDER,
                "voiceml_account_sid": ACCOUNT_SID,
                "voiceml_api_key": API_KEY,
            }
        )
        cls.env["ir.config_parameter"].sudo().set_param("web.base.url", BASE_URL)
        cls.env.flush_all()
        cls.startClassPatcher(patch.object(client, "HTTP_CLIENT", OFFLINE))

    def setUp(self):
        super().setUp()
        # also catches a class's setup: the first test reports it
        self.addCleanup(self._voiceml_nothing_unmocked)

    def _voiceml_nothing_unmocked(self):
        sent, UNMOCKED[:] = list(UNMOCKED), []
        self.assertFalse(sent, "requests to the provider outside mock_api")

    @contextmanager
    def mock_api(self, handler):
        """Route the SDK through ``handler(request) -> httpx.Response``."""
        requests = []

        def record(request):
            requests.append(request)
            return handler(request)

        with httpx.Client(transport=httpx.MockTransport(record)) as http:
            with patch.object(client, "HTTP_CLIENT", http):
                yield requests


class VoiceMLCase(VoiceMLSetup, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._voiceml_setup()


class VoiceMLHttpCase(VoiceMLSetup, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._voiceml_setup()

    def post(self, path, params, query="", signature=None, key=API_KEY):
        """POST a webhook signed the way the provider signs it."""
        params = {"AccountSid": ACCOUNT_SID, **params}
        url = f"{BASE_URL}{path}" + (f"?{query}" if query else "")
        if signature is None:
            signature = compute_signature(key, url, params)
        return self.url_open(
            f"{path}?{query}" if query else path,
            data=params,
            headers={"X-Twilio-Signature": signature},
        )


def json_response(payload, status=200):
    return httpx.Response(status, content=json.dumps(payload).encode())


def sid(prefix, n):
    return f"{prefix}{n:032x}"


class FakeApi:
    """A tiny stand-in for the provider's REST API, keyed by method and path."""

    def __init__(self, numbers=(), caller_ids=(), page_size=2):
        self.numbers = list(numbers)
        self.caller_ids = list(caller_ids)
        self.page_size = page_size
        self.apps = {}
        self.app_count = 0
        self.updates = []
        self.validations = []

    def __call__(self, request):
        path = request.url.path.split(f"/Accounts/{ACCOUNT_SID}/", 1)[-1]
        form = (
            dict(httpx.QueryParams(request.content.decode())) if request.content else {}
        )
        if path.startswith(("SIP/", "/v1/")):
            return json_response({})  # nothing there: see fake_sip for these
        if path == "IncomingPhoneNumbers.json":
            page = int(request.url.params.get("Page", 0))
            items = self.numbers[page * self.page_size : (page + 1) * self.page_size]
            more = (page + 1) * self.page_size < len(self.numbers)
            base = f"/2010-04-01/Accounts/{ACCOUNT_SID}/IncomingPhoneNumbers.json"
            next_uri = f"{base}?Page={page + 1}" if more else None
            return json_response(
                {"incoming_phone_numbers": items, "next_page_uri": next_uri}
            )
        if path.startswith("IncomingPhoneNumbers/"):
            self.updates.append((path, form))
            return json_response({"sid": path.split("/")[1].removesuffix(".json")})
        if path == "OutgoingCallerIds.json" and request.method == "GET":
            return json_response({"outgoing_caller_ids": self.caller_ids})
        if path == "OutgoingCallerIds.json":
            self.validations.append(form)
            return json_response(
                {"phone_number": form["PhoneNumber"], "validation_code": "123456"}
            )
        if path == "Applications.json" and request.method == "GET":
            apps = [
                {"sid": app_sid, "voice_url": form.get("VoiceUrl")}
                for app_sid, form in self.apps.items()
            ]
            return json_response({"applications": apps, "next_page_uri": None})
        if path == "Applications.json":
            self.app_count += 1
            app_sid = sid("AP", self.app_count)
            self.apps[app_sid] = form
            return json_response({"sid": app_sid, **form})
        if path.startswith("Applications/"):
            app_sid = path.split("/")[1].removesuffix(".json")
            if app_sid not in self.apps:
                return json_response({"message": "gone", "code": 20404}, 404)
            self.apps[app_sid] = form
            return json_response({"sid": app_sid})
        return json_response({"message": f"unexpected {request.method} {path}"}, 500)


def number_payload(n, phone=None, capabilities=None):
    payload = {
        "sid": sid("PN", n),
        "phone_number": phone or f"+1500555{n:04d}",
        "friendly_name": f"Line {n}",
    }
    if capabilities is not None:
        payload["capabilities"] = capabilities
    return payload
