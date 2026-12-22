"""Invalid agent limits end setup cleanly instead of crashing the session."""

from __future__ import annotations

import logging
import time
from types import SimpleNamespace
from typing import Any, cast

import pytest
from voiceml_relay.config import Config
from voiceml_relay.odoo import Odoo
from voiceml_relay.session import Session
from websockets.asyncio.server import ServerConnection

CALL_SID = "CA" + "0" * 32


class FakeOdoo:
    def __init__(self, start: dict[str, Any]) -> None:
        self.start = start

    async def call(self, method: str, payload: dict[str, Any]) -> Any:
        return self.start


def make_session(start: dict[str, Any]) -> Session:
    config = SimpleNamespace(timeout=2.0, idle_timeout=60.0)
    return Session(
        cast(Config, config),
        cast(Odoo, FakeOdoo(start)),
        cast(ServerConnection, SimpleNamespace()),
        1,
    )


def start(**agent: Any) -> dict[str, Any]:
    return {
        "agent": {
            "prompt": "Prompt",
            "greeting": "Hello",
            "language": "en-US",
            **agent,
        },
        "llm": {
            "base_url": "https://llm.example.com/v1",
            "model": "m",
            "key": "k",
        },
        "profile": {},
    }


@pytest.mark.parametrize(
    "limits",
    [
        {"max_turns": "abc"},
        {"max_turns": []},
        {"max_turns": True},
        {"max_duration": "not-a-number"},
        {"max_duration": {}},
        {"max_duration": float("inf")},
        {"max_duration": 0},
    ],
)
async def test_invalid_limits_refuse_setup(
    limits: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    session = make_session(start(**limits))
    with caplog.at_level(logging.WARNING, logger="voiceml_relay"):
        await session._setup({"callSid": CALL_SID})
    assert session.stop is True
    assert session.call_sid == ""
    assert session.llm is None
    assert "start_refused" in caplog.text


async def test_valid_limits_are_parsed() -> None:
    session = make_session(start(max_turns="4", max_duration="12.5"))
    before = time.monotonic()
    try:
        await session._setup({"callSid": CALL_SID})
        assert session.call_sid == CALL_SID
        assert session.max_turns == 4
        assert before + 12.5 <= session.deadline <= time.monotonic() + 12.5
    finally:
        await session.close_model()


async def test_missing_limits_use_defaults() -> None:
    session = make_session(start())
    try:
        await session._setup({"callSid": CALL_SID})
        assert session.max_turns == 30
    finally:
        await session.close_model()
