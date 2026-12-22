"""Malformed start payloads and agent limits end setup cleanly."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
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


def full_start() -> dict[str, Any]:
    payload = start()
    payload["llm"]["key"] = "super-secret-llm-key-123"
    payload["tools"] = [
        {"name": "find", "description": "Find contact", "schema": {"type": "object"}}
    ]
    return payload


BAD_PAYLOADS: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
    ("agent is not an object", lambda p: p.update(agent="nope")),
    ("agent is not an object", lambda p: p.update(agent=[])),
    ("agent is not an object", lambda p: p.update(agent=None)),
    ("agent is not an object", lambda p: p.pop("agent")),
    ("llm is not an object", lambda p: p.update(llm="not-a-dict")),
    ("llm is not an object", lambda p: p.update(llm=[])),
    ("llm.base_url is not an http(s) URL", lambda p: p["llm"].update(base_url=123)),
    ("llm.base_url is not an http(s) URL", lambda p: p["llm"].update(base_url="")),
    (
        "llm.base_url is not an http(s) URL",
        lambda p: p["llm"].update(base_url="ftp://h/x"),
    ),
    (
        "llm.base_url is not an http(s) URL",
        lambda p: p["llm"].update(base_url="https://"),
    ),
    (
        "llm.base_url is not an http(s) URL",
        lambda p: p["llm"].update(base_url="https://user@llm.example/v1"),
    ),
    ("llm.base_url is not an http(s) URL", lambda p: p["llm"].pop("base_url")),
    ("llm.model is not a string", lambda p: p["llm"].update(model=7)),
    ("llm.key is not a string", lambda p: p["llm"].update(key=["k"])),
    ("profile is not an object", lambda p: p.update(profile="voiceml")),
    ("profile is not an object", lambda p: p.update(profile=[])),
    ("tools is not a list", lambda p: p.update(tools="find")),
    ("tools is not a list", lambda p: p.update(tools={"name": "find"})),
    ("tool is not an object", lambda p: p.update(tools=["find"])),
    (
        "tool.name is not a non-empty string",
        lambda p: p.update(tools=[{"name": 123, "schema": {}}]),
    ),
    (
        "tool.name is not a non-empty string",
        lambda p: p.update(tools=[{"name": True, "schema": {}}]),
    ),
    (
        "tool.name is not a non-empty string",
        lambda p: p.update(tools=[{"name": "", "schema": {}}]),
    ),
    ("tool.name is not a non-empty string", lambda p: p.update(tools=[{"schema": {}}])),
    (
        "tool.schema is not an object",
        lambda p: p.update(tools=[{"name": "find", "schema": 5}]),
    ),
    ("tool.schema is not an object", lambda p: p.update(tools=[{"name": "find"}])),
    (
        "tool.description is not a string",
        lambda p: p.update(tools=[{"name": "find", "schema": {}, "description": 5}]),
    ),
]


@pytest.mark.parametrize(("reason", "mutate"), BAD_PAYLOADS)
async def test_invalid_start_structure_refuses_setup(
    reason: str,
    mutate: Callable[[dict[str, Any]], None],
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload = full_start()
    mutate(payload)
    session = make_session(payload)
    with caplog.at_level(logging.WARNING, logger="voiceml_relay"):
        await session._setup({"callSid": CALL_SID})
    assert session.stop is True
    assert session.call_sid == ""
    assert session.llm is None
    assert session.schemas == {} and session.tools == []
    assert "start_refused" in caplog.text
    assert "super-secret-llm-key-123" not in caplog.text
    records = [r for r in caplog.records if r.getMessage() == "start_refused"]
    assert records
    logged_reasons = [
        cast(dict[str, Any], r.__dict__["fields"])["reason"] for r in records
    ]
    assert reason in logged_reasons


async def test_valid_start_structure_sets_tools_and_profile() -> None:
    payload = full_start()
    payload["profile"] = {"send_digits": True, "language_switch": False}
    payload["tools"].append({"name": "hang", "schema": {"type": "object"}})
    session = make_session(payload)
    try:
        await session._setup({"callSid": CALL_SID})
        assert session.call_sid == CALL_SID and session.stop is False
        assert session.profile == {"send_digits": True, "language_switch": False}
        assert set(session.schemas) == {"find", "hang"}
        assert [t["name"] for t in session.tools] == ["find", "hang"]
        assert session.tools[0]["parameters"] == {"type": "object"}
    finally:
        await session.close_model()


async def test_optional_start_fields_and_base_urls() -> None:
    variants: list[dict[str, Any]] = [
        {},  # tools omitted entirely (as in start())
        {"profile": None, "tools": None},
        {"profile": {}, "tools": [], "llm": {"base_url": "http://127.0.0.1:11434/v1"}},
        {"tools": [{"name": "ok", "schema": {}, "description": None}]},
        # a non-numeric port is still a string URL; model client fails later
        {"llm": {"base_url": "https://llm.example.com:port/v1"}},
    ]
    for extra in variants:
        payload = start()
        payload.update(extra)
        session = make_session(payload)
        try:
            await session._setup({"callSid": CALL_SID})
            assert session.call_sid == CALL_SID and session.stop is False
        finally:
            await session.close_model()
