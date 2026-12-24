import base64
from unittest.mock import patch

import httpx
import voiceml

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from ..tools import client, profile
from .common import ACCOUNT_SID, API_KEY, PROVIDER, VoiceMLCase, json_response


@tagged("post_install", "-at_install")
class TestClient(VoiceMLCase):
    def test_request_shape(self):
        def handler(request):
            return json_response(
                {"account_sid": ACCOUNT_SID, "balance": "1.50", "currency": "USD"}
            )

        with self.mock_api(handler) as requests, client.client(self.company) as sdk:
            balance = sdk.balance.fetch()
        self.assertEqual(balance.balance, "1.50")
        (request,) = requests
        self.assertEqual(request.url.scheme, "https")
        self.assertEqual(request.url.host, profile.get(self.env, PROVIDER)["api_host"])
        self.assertEqual(
            request.url.path, f"/2010-04-01/Accounts/{ACCOUNT_SID}/Balance.json"
        )
        expected = base64.b64encode(f"{ACCOUNT_SID}:{API_KEY}".encode()).decode()
        self.assertEqual(request.headers["Authorization"], f"Basic {expected}")

    def test_custom_host(self):
        self.company.voiceml_api_host = "api.example.com"
        with self.mock_api(lambda r: json_response({})) as requests:
            with client.client(self.company) as sdk:
                sdk.balance.fetch()
        self.assertEqual(requests[0].url.host, "api.example.com")

    def test_errors_become_user_errors(self):
        for status, text in (
            (401, "rejected the Account SID"),
            (403, "not allowed"),
            (404, "does not know"),
            (410, "no longer has"),
            (400, "refused the request"),
        ):
            with self.subTest(status=status):
                with self.mock_api(
                    lambda r, s=status: json_response({"message": "x"}, s)
                ):
                    with self.assertRaisesRegex(UserError, text) as ctx:
                        with client.client(self.company) as sdk:
                            sdk.balance.fetch()
                self.assertNotIn(API_KEY, str(ctx.exception))
                self.assertIsInstance(ctx.exception.__cause__, voiceml.ApiError)

    def test_connection_error(self):
        def handler(request):
            raise httpx.ConnectError("down")

        with (
            self.mock_api(handler),
            self.assertRaisesRegex(UserError, "Could not reach"),
        ):
            with client.client(self.company) as sdk:
                sdk.balance.fetch()

    def test_missing_credentials(self):
        self.company.voiceml_api_key = False
        with self.assertRaisesRegex(UserError, "Account SID and API key"):
            with client.client(self.company):
                pass

    def test_other_errors(self):
        self.assertIn(
            "rate limiting",
            client.error_message(
                self.env, voiceml.RateLimitError("x", status_code=429)
            ),
        )
        self.assertIn(
            "failed to answer",
            client.error_message(self.env, voiceml.ServerError("x", status_code=500)),
        )
        self.assertIn(
            "client error",
            client.error_message(self.env, voiceml.ConfigurationError("bad")),
        )

    def test_raw_sdk_details_are_logged_not_shown_to_regular_users(self):
        user = new_test_user(self.env, "vml_client_user", groups="base.group_user")
        env = self.env(user=user)
        detail = f"https://api.example.com/?secret={API_KEY}"
        cases = (
            (
                voiceml.ApiError(detail, status_code=400),
                "The provider refused the request.",
            ),
            (voiceml.ConfigurationError(detail), "Voice provider client error."),
        )
        for exc, expected in cases:
            with self.subTest(exc=type(exc).__name__):
                with self.assertLogs(
                    "odoo.addons.voiceml_connector.tools.client", "DEBUG"
                ) as logs:
                    message = client.error_message(env, exc)
                self.assertEqual(message, expected)
                self.assertNotIn(API_KEY, message)
                self.assertIn(API_KEY, "\n".join(logs.output))

    def test_system_administrators_see_the_sanitised_provider_message(self):
        message = client.error_message(
            self.env,
            voiceml.ApiError("Domain example.com already exists.", status_code=400),
        )
        self.assertEqual(
            message,
            "The provider refused the request: Domain example.com already exists.",
        )

    def test_answers_are_asked_uncompressed_and_the_client_is_closed(self):
        """VoiceTel compressed relayed answers twice: Odoo asks for none at all."""
        made = client._http_client()
        self.addCleanup(made.close)
        self.assertEqual(made.headers["Accept-Encoding"], "identity")
        seen, opened = [], []

        def handler(request):
            seen.append(request.headers.get("Accept-Encoding"))
            return json_response(
                {"account_sid": ACCOUNT_SID, "balance": "1.50", "currency": "USD"}
            )

        def factory():
            own = httpx.Client(
                transport=httpx.MockTransport(handler), headers=made.headers
            )
            opened.append(own)
            return own

        with (
            patch.object(client, "HTTP_CLIENT", None),
            patch.object(client, "_http_client", factory),
        ):
            with client.client(self.company) as sdk:
                sdk.balance.fetch()
        self.assertEqual(seen, ["identity"])
        self.assertTrue(opened[0].is_closed, "the client Odoo made is closed")
