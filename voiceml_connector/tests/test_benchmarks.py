"""Load checks and request profiles of the hot routes, on request only:

    odoo-bin -d test -i voiceml_connector --test-enable --test-tags +benchmark

The normal gate (``--test-tags /voiceml_connector``) needs the ``standard``
tag, which these tests do not carry.
"""

import logging
import re
import time
from collections import Counter
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from odoo.http.router import root
from odoo.tests import new_test_user, tagged
from odoo.tools import profiler

from .common import VoiceMLHttpCase, sid
from .test_agents import CALLER, LINE

_logger = logging.getLogger(__name__)
ROUTES = ("number", "agent", "call-status", "sms")
AGENT_LINE = "+15005550008"
LOAD = 1000
SAMPLE = 50
# the most queries one request may run on each hot route
QUERIES = {"number": 9, "agent": 9, "call-status": 7, "sms": 16}


def shaped(query: str) -> str:
    """A query with its values blanked, so that repeats can be counted."""
    return re.sub(r"'[^']*'|\b\d+\b", "?", query)[:110]


def capture(profilers: list[profiler.Profiler]) -> Any:
    """A patch that keeps every profiler the server thread finishes.

    Profiles are stored over the profiler's own connection, which a test
    transaction cannot see; the profiler objects still hold their entries.
    """
    original = profiler.Profiler.end

    def record(profiled: profiler.Profiler) -> None:
        original(profiled)
        profilers.append(profiled)

    return patch.object(profiler.Profiler, "end", record)


@tagged("benchmark", "post_install", "-at_install", "-standard")
class TestBenchmarks(VoiceMLHttpCase):
    """1,000 signed requests per hot route, then Odoo's own profiler on each."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.voiceml_relay_url = "wss://relay.example.com"
        cls.user = new_test_user(
            cls.env,
            "vml_bench_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
            voiceml_phone="+15005550200",
        )
        cls.env["res.partner"].create({"name": "Caller Co", "phone": CALLER})
        agent = cls.env["voiceml.agent"].create({"name": "Bench"})
        for n, destination in enumerate(
            ({"user_id": cls.user.id}, {"agent_id": agent.id})
        ):
            cls.env["voiceml.number"].create(
                {
                    "phone": (LINE, AGENT_LINE)[n],
                    "sid": sid("PN", n + 1),
                    "company_id": cls.company.id,
                    **destination,
                }
            )

    def requests(self, route: str, count: int, start: int = 0):
        """Signed requests for one route, each with a fresh provider id."""
        for n in range(count):
            if route == "number":
                yield (
                    "/voiceml/webhook/number",
                    {
                        "CallSid": sid("CA", 1000 + start + n),
                        "From": CALLER,
                        "To": LINE,
                    },
                )
            elif route == "agent":
                yield (
                    "/voiceml/webhook/number",
                    {
                        "CallSid": sid("CA", 5000 + start + n),
                        "From": CALLER,
                        "To": AGENT_LINE,
                    },
                )
            elif route == "call-status":
                yield (
                    "/voiceml/webhook/call-status",
                    {
                        "CallSid": sid("CA", 9000 + start + n),
                        "CallStatus": "in-progress",
                        "Direction": "inbound",
                        "To": LINE,
                    },
                )
            else:
                yield (
                    "/voiceml/webhook/sms",
                    {
                        "MessageSid": sid("SM", start + n),
                        "From": CALLER,
                        "To": LINE,
                        "Body": "Where is my order?",
                    },
                )

    def fire(self, route: str, count: int, start: int = 0) -> None:
        """Send ``count`` signed requests, each with a fresh provider id."""
        for path, params in self.requests(route, count, start):
            response = self.post(path, params)
            self.assertIn(response.status_code, (200, 204), response.text)

    def test_load(self):
        """Requests per second on each hot route."""
        for route in ROUTES:
            started = time.perf_counter()
            self.fire(route, LOAD)
            elapsed = time.perf_counter() - started
            _logger.info(
                "benchmark %s: %d requests in %.2f s, %.2f ms each, %.0f per second",
                route,
                LOAD,
                elapsed,
                elapsed * 1000 / LOAD,
                LOAD / elapsed,
            )

    def test_profile(self):
        """What each hot route costs in SQL, measured by Odoo's profiler."""
        self.authenticate(None, None)
        self.session.update(
            {
                "profile_session": profiler.make_session("voiceml-bench"),
                "profile_expiration": str(datetime.now() + timedelta(minutes=10)),
                "profile_collectors": ["sql"],
                "profile_params": {},
            }
        )
        root.session_store.save(self.session)
        try:
            for route in ROUTES:
                self.fire(route, 5, start=100000)  # caches as warm as on a busy server
                profilers: list[profiler.Profiler] = []
                with capture(profilers):
                    self.fire(route, SAMPLE)
                self.assertEqual(len(profilers), SAMPLE, "every request was profiled")
                queries = Counter(
                    shaped(entry["query"])
                    for profiled in profilers
                    for collector in profiled.collectors
                    for entry in collector.entries
                )
                served = sum(profiled.duration for profiled in profilers) / SAMPLE
                _logger.info(
                    "profile %s: %.1f queries and %.1f ms of server time per request",
                    route,
                    sum(profiled.entry_count() for profiled in profilers) / SAMPLE,
                    served * 1000,
                )
                for query, repeats in queries.most_common(QUERIES[route]):
                    _logger.info("profile %s: %3d x %s", route, repeats, query)
                worst = max(profiled.entry_count() for profiled in profilers)
                _logger.info(
                    "profile %s: at most %d queries in one request", route, worst
                )
                self.assertLessEqual(worst, QUERIES[route], f"{route} request cost")
        finally:
            self.session["profile_session"] = None
            root.session_store.save(self.session)
