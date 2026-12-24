"""What a reconnect inherits: settled tool calls, and only its own call's state."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

from voiceml_relay.session import Session, SessionRegistry

CALLS = [{"id": "call_1", "type": "function"}, {"id": "call_2", "type": "function"}]


def test_settle_answers_the_tool_calls_a_cut_turn_left_open() -> None:
    history: list[dict[str, Any]] = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "find me"},
        {"role": "assistant", "content": "", "tool_calls": CALLS},
        {"role": "tool", "tool_call_id": "call_1", "content": "{}"},
    ]
    settled = Session._settle(history)
    assert [m.get("tool_call_id") for m in settled[3:]] == ["call_1", "call_2"]
    assert json.loads(settled[4]["content"]) == {
        "error": "interrupted; it may have run"
    }
    # nothing to add a second time, and an answered turn is left alone
    assert Session._settle(settled) == settled
    answered = settled + [{"role": "assistant", "content": "done"}]
    assert Session._settle(answered) == answered


def _socket(company: int, call: str, attempt: int = 0) -> Any:
    inherited: list[Any] = []
    closed: list[int] = []

    async def close(code: int) -> None:
        closed.append(code)

    return SimpleNamespace(
        company_id=company,
        call_sid=call,
        reconnect_attempt=attempt,
        superseded=False,
        stop=False,
        turn=None,
        _cancel_turn=lambda: None,
        _inherit=inherited.append,
        inherited=inherited,
        ws=SimpleNamespace(close=close),
        closed=closed,
    )


def test_a_reconnect_never_takes_another_calls_session() -> None:
    async def run() -> None:
        registry = SessionRegistry()
        first = _socket(1, "CA" + "1" * 32)
        await registry.attach(first, "provider-session", False)
        # the same provider session id, on another call
        other = _socket(1, "CA" + "2" * 32)
        await registry.attach(other, "provider-session", True)
        assert not first.superseded
        assert not other.inherited
        # the call's own reconnect still inherits
        again = _socket(1, "CA" + "1" * 32)
        await registry.attach(again, "provider-session", True)
        assert first.superseded
        assert again.inherited == [first]

    asyncio.run(run())


def test_a_lower_attempt_does_not_displace_a_higher_one() -> None:
    async def run() -> None:
        registry = SessionRegistry()
        call = "CA" + "1" * 32
        higher = _socket(1, call, 2)
        lower = _socket(1, call, 1)
        await registry.attach(higher, "provider-session", True)
        await registry.attach(lower, "provider-session", True)
        assert not higher.superseded
        assert lower.superseded and lower.stop
        assert lower.closed == [1000]
        assert not lower.inherited
        assert registry._sessions[(1, call, "provider-session")] is higher

    asyncio.run(run())
