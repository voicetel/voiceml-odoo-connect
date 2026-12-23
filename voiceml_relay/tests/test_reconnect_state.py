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


def _socket(company: int, call: str) -> Any:
    inherited: list[Any] = []
    return SimpleNamespace(
        company_id=company,
        call_sid=call,
        superseded=False,
        turn=None,
        _cancel_turn=lambda: None,
        _inherit=inherited.append,
        inherited=inherited,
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
