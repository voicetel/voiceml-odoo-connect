"""End-to-end relay tests: a real server on a loopback port, a fake Odoo and model."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import statistics
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
import pytest
import websockets.asyncio.client
from voiceml_relay.config import (
    Config,
    ConfigError,
    JsonFormatter,
    load,
    log,
    setup_logging,
)
from voiceml_relay.odoo import Odoo
from voiceml_relay.server import Relay
from voiceml_relay.session import ROUNDS, SORRY, Session
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed, ConnectionClosedOK, InvalidStatus

from voiceml_relay import jsonschema

PROFILES = {
    "voiceml": {"send_digits": False, "language_switch": False},
    "twilio": {"send_digits": True, "language_switch": True},
}
CALL_SID = "CA" + "0" * 32
KEY, SIGNATURE = "relay-key", "c2lnbmF0dXJlLW9mLXR3ZW50eSE="
HANGUP = '{"action": "hangup"}'
SCHEMA: dict[str, Any] = {"type": "object", "additionalProperties": False}
ARG: dict[str, Any] = {
    "type": "object",
    "required": ["value"],
    "additionalProperties": False,
    "properties": {"value": {"type": "integer", "minimum": 1}},
}
ENV = {
    "RELAY_BIND": "0.0.0.0:8765",
    "RELAY_ODOO_URL": "http://odoo:8069",
    "RELAY_ODOO_API_KEY": "k",
}


def text(*deltas: str) -> dict[str, Any]:
    return {"deltas": list(deltas)}


def tool(name: str, arguments: Any = None, split: bool = False) -> dict[str, Any]:
    """A tool call; ``split`` spreads its name and arguments over two chunks."""
    encoded = json.dumps(arguments)
    if not split:
        chunk = {
            "index": 0,
            "id": "call_1",
            "function": {"name": name, "arguments": encoded},
        }
        return {"tool_calls": [chunk]}
    return {
        "tool_calls": [
            {
                "index": 0,
                "id": "call_1",
                "function": {"name": name[:-2], "arguments": encoded[:1]},
            },
            {"index": 0, "function": {"name": name[-2:], "arguments": encoded[1:]}},
        ]
    }


def start(profile: dict[str, Any]) -> dict[str, Any]:
    tools: list[dict[str, Any]] = [
        {
            "name": "find_contact",
            "description": "Find the caller's contact.",
            "schema": SCHEMA,
        },
        {"name": "end_call", "description": "End the call.", "schema": SCHEMA},
        {"name": "transfer", "description": "Transfer.", "schema": ARG},
    ]
    for name, flag in (
        ("press_keys", "send_digits"),
        ("switch_language", "language_switch"),
    ):
        if profile[flag]:
            tools.append({"name": name, "description": name, "schema": ARG})
    return {
        "agent": {
            "prompt": "You are the support agent.",
            "greeting": "Hello, you are speaking with an AI assistant.",
            "language": "en-US",
            "voice": "",
            "max_duration": 600,
            "max_turns": 2,
        },
        "context": {"name": "Caller Co", "company": "", "open_activities": 1},
        "tools": tools,
        "llm": {
            "base_url": "https://llm.example.com/v1",
            "model": "test-model",
            "key": "llm-secret",
        },
        "profile": profile,
    }


class FakeOdoo:
    """The four voiceml.call methods, with switches for each kind of failure."""

    def __init__(self, profile: dict[str, Any]) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.started: Any = start(profile)
        self.url = ""
        self.down = 0  # fail this many requests, counting down
        self.status = 503  # 0 means the connection failed
        self.refusing: set[str] = set()
        self.results: dict[str, Any] = {}
        self.plain = False  # answer an error status with text, not JSON
        self.slow = 0.0  # seconds a tool call is held up

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.slow and request.url.path.endswith("/voiceml_relay_tool"):
            await asyncio.sleep(self.slow)
        return self.respond(request)

    def respond(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {KEY}"
        assert request.headers["X-odoo-database"] == "test"
        method = request.url.path.rsplit("/", 1)[-1]
        payload = json.loads(request.content)
        self.calls.append((method, payload))
        if self.down > 0:
            self.down -= 1
            if self.status:
                if self.plain:
                    return httpx.Response(self.status, text="<html>down</html>")
                return httpx.Response(self.status, json={"message": "down"})
            raise httpx.ConnectError("odoo is down")
        if method == "voiceml_relay_verify":
            trusted = payload["url"] == self.url and payload["signature"] == SIGNATURE
            return httpx.Response(200, json=trusted)
        if method == "voiceml_relay_start":
            if payload["call_sid"] != CALL_SID:
                return httpx.Response(500, json={"message": "Unknown agent call."})
            return httpx.Response(200, json=self.started)
        if method == "voiceml_relay_tool":
            if payload["name"] in self.refusing:
                return httpx.Response(403, json={"message": "not enabled"})
            default = {"echo": payload["args"]}
            return httpx.Response(200, json=self.results.get(payload["name"], default))
        return httpx.Response(200, json=True)

    def named(self, method: str) -> list[dict[str, Any]]:
        return [payload for name, payload in self.calls if name == method]


class FakeLLM:
    """Scripted /chat/completions answers, one entry per streamed request."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.script: list[Any] = []
        self.pace = 0.0  # seconds between frames
        self.latency = 0.0  # seconds before the first frame: not the relay's doing
        self.summary: Any = "The caller asked for help."

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer llm-secret"
        body = json.loads(request.content)
        self.requests.append(body)
        if not body.get("stream"):
            if isinstance(self.summary, int):
                return httpx.Response(self.summary, text="summary unavailable")
            message = {"role": "assistant", "content": self.summary}
            return httpx.Response(200, json={"choices": [{"message": message}]})
        if not self.script:
            return httpx.Response(500, text="nothing scripted")
        step = self.script.pop(0)
        if isinstance(step, int):
            return httpx.Response(step, text="model error")
        if isinstance(step, str):
            return httpx.Response(200, text=step)
        lines = list(step.get("raw", []))
        for delta in step.get("deltas", []):
            lines.append(
                "data: " + json.dumps({"choices": [{"delta": {"content": delta}}]})
            )
        for chunk in step.get("tool_calls", []):
            lines.append(
                "data: " + json.dumps({"choices": [{"delta": {"tool_calls": [chunk]}}]})
            )
        lines.append("data: [DONE]")
        if self.pace or self.latency:
            return httpx.Response(200, content=self.paced(lines))
        return httpx.Response(200, content=self.encode(lines))

    @staticmethod
    def encode(lines: list[str]) -> bytes:
        return "".join(line + "\n\n" for line in lines).encode()

    async def paced(self, lines: list[str]) -> AsyncIterator[bytes]:
        await asyncio.sleep(self.latency)
        for line in lines:
            await asyncio.sleep(self.pace)
            yield (line + "\n\n").encode()

    def streams(self) -> list[list[dict[str, Any]]]:
        """The messages of every streamed request, in order."""
        return [
            request["messages"] for request in self.requests if request.get("stream")
        ]


@dataclasses.dataclass
class Rig:
    odoo: FakeOdoo
    model: FakeLLM
    client: Odoo
    relay: Relay
    server: Any
    config: Config
    base: str
    profile: dict[str, Any]


async def port_of(server: Any) -> int:
    return int(cast(tuple[Any, ...], server.sockets[0].getsockname())[1])


@asynccontextmanager
async def stack(config: Config, profile: dict[str, Any]) -> AsyncIterator[Rig]:
    """A relay on a loopback port, its Odoo and its model faked by transports."""
    odoo, model = FakeOdoo(profile), FakeLLM()
    client = Odoo(config, httpx.MockTransport(odoo))
    relay = Relay(config, client, httpx.MockTransport(model))
    server = await relay.serve()
    base = f"127.0.0.1:{await port_of(server)}"
    odoo.url = f"wss://{base}/ws/1"
    try:
        yield Rig(odoo, model, client, relay, server, config, base, profile)
    finally:
        server.close()
        await server.wait_closed()
        await client.aclose()


@pytest.fixture(params=sorted(PROFILES))
async def rig(request: pytest.FixtureRequest) -> AsyncIterator[Rig]:
    # two sessions at most, a short idle timeout, 4 KiB frames
    config = Config(
        "127.0.0.1:0", "https://odoo.example.com", "test", KEY, 2, 0.3, 4096, 2.0
    )
    async with stack(config, PROFILES[request.param]) as stacked:
        yield stacked


async def connect(rig: Rig, signature: str | None = SIGNATURE) -> ClientConnection:
    headers = {"X-Twilio-Signature": signature} if signature is not None else {}
    return await websockets.asyncio.client.connect(
        f"ws://{rig.base}/ws/1", additional_headers=headers
    )


async def refused(
    rig: Rig, path: str = "/ws/1", signature: str | None = SIGNATURE
) -> int:
    headers = {"X-Twilio-Signature": signature} if signature is not None else {}
    with pytest.raises(InvalidStatus) as caught:
        await websockets.asyncio.client.connect(
            f"ws://{rig.base}{path}", additional_headers=headers
        )
    return caught.value.response.status_code


async def say(ws: ClientConnection, frame: dict[str, Any]) -> None:
    await ws.send(json.dumps(frame))


async def prompt(ws: ClientConnection, said: str, last: bool = True) -> None:
    await say(ws, {"type": "prompt", "voicePrompt": said, "last": last})


async def opened(rig: Rig) -> ClientConnection:
    """A socket whose session is live: setup was sent and accepted."""
    ws = await connect(rig)
    await say(ws, {"type": "setup", "callSid": CALL_SID})
    await asyncio.sleep(0.02)
    return ws


async def reply(ws: ClientConnection) -> list[dict[str, Any]]:
    """Every frame up to the one that ends the reply or the session."""
    frames: list[dict[str, Any]] = []
    while True:
        frame = json.loads(await asyncio.wait_for(ws.recv(), 3))
        frames.append(frame)
        if frame.get("last") or frame.get("type") == "end":
            return frames


async def frames_until(ws: ClientConnection, kind: str) -> list[dict[str, Any]]:
    """Every frame up to the first of ``kind``, or until the socket closes."""
    frames: list[dict[str, Any]] = []
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), 3)
        except (ConnectionClosed, asyncio.TimeoutError):
            return frames
        frame = json.loads(raw)
        frames.append(frame)
        if frame.get("type") == kind:
            return frames


async def closed(ws: ClientConnection) -> None:
    with pytest.raises(ConnectionClosed):
        await asyncio.wait_for(ws.recv(), 3)


def tokens(frames: list[dict[str, Any]]) -> list[tuple[str, Any]]:
    return [
        (frame["token"], frame.get("last"))
        for frame in frames
        if frame.get("type") == "text"
    ]


async def settled(odoo: FakeOdoo) -> dict[str, Any]:
    """The transcript Odoo received for the session, once it has been delivered."""
    for _ in range(300):
        if odoo.named("voiceml_relay_finish"):
            return odoo.named("voiceml_relay_finish")[0]
        await asyncio.sleep(0.01)
    raise AssertionError("the transcript was never delivered")


async def test_handshake(rig: Rig) -> None:
    assert await refused(rig, signature=None) == 403
    assert await refused(rig, signature="wrong") == 403
    assert not rig.odoo.calls, "a header that cannot be a signature costs Odoo nothing"
    assert await refused(rig, signature="d3Jvbmctc2lnbmF0dXJlLWhlcmU=") == 403
    assert await refused(rig, "/ws/abc") == 404
    assert await refused(rig, "/ws/1/extra") == 404
    assert await refused(rig, "/ws/0") == 404
    assert len(rig.odoo.named("voiceml_relay_verify")) == 1, (
        "only real paths with a plausible signature reach Odoo"
    )
    async with httpx.AsyncClient() as http:
        health = await http.get(f"http://{rig.base}/health")
    assert (health.status_code, health.text) == (200, "ok\n")
    rig.odoo.down, rig.odoo.status = 1, 0
    assert await refused(rig) == 503, "nothing is trusted while Odoo cannot be asked"
    ws = await connect(rig)
    await say(ws, {"type": "setup", "callSid": CALL_SID})
    await asyncio.sleep(0.02)
    assert rig.odoo.named("voiceml_relay_verify")[-1]["url"] == rig.odoo.url
    assert len(rig.odoo.named("voiceml_relay_start")) == 1
    await ws.close()
    await settled(rig.odoo)


async def test_session_cap(rig: Rig) -> None:
    first, second = await opened(rig), await opened(rig)
    assert await refused(rig) == 503
    await first.close()
    await asyncio.sleep(0.05)
    third = await opened(rig)
    await second.close()
    await third.close()


async def test_conversation(rig: Rig) -> None:
    rig.model.script = [text("Hi ", "there"), text("Good", "bye")]
    ws = await opened(rig)
    await prompt(ws, "Hel", last=False)
    await asyncio.sleep(0.02)
    assert not rig.model.requests, "an interim transcript is not a turn"
    await prompt(ws, "Hello")
    assert tokens(await reply(ws)) == [("Hi ", False), ("there", True)]
    await prompt(ws, "Bye")
    assert tokens(await reply(ws)) == [("Good", False), ("bye", True)]
    await ws.close()
    finish = await settled(rig.odoo)
    assert finish["call_sid"] == CALL_SID
    assert finish["outcome"] == "completed"
    assert (
        finish["transcript"]
        == "Caller: Hello\nAgent: Hi there\nCaller: Bye\nAgent: Goodbye"
    )
    assert finish["summary"] == rig.model.summary
    system = rig.model.requests[0]["messages"][0]["content"]
    for expected in (
        "You are the support agent.",
        "AI assistant",
        "Caller Co",
        "en-US",
    ):
        assert expected in system
    said = [messages[-1]["content"] for messages in rig.model.streams()]
    assert said == ["Hello", "Bye"]
    assert rig.model.requests[-1]["stream"] is False, "one bounded call for the summary"
    assert rig.model.requests[-1]["max_tokens"] == 120


async def test_tool_round_trip(rig: Rig) -> None:
    rig.model.script = [
        tool("find_contact", {}, split=True),
        text("You are Caller Co."),
    ]
    rig.odoo.results["find_contact"] = {"name": "Caller Co", "open_activities": 1}
    ws = await opened(rig)
    await prompt(ws, "Who am I?")
    assert tokens(await reply(ws)) == [("You are Caller Co.", True)]
    await ws.close()
    await settled(rig.odoo)
    gated = ["press_keys", "switch_language"] if rig.profile["send_digits"] else []
    offered = rig.model.requests[0]["tools"]
    assert [entry["function"]["name"] for entry in offered] == [
        "find_contact",
        "end_call",
        "transfer",
        *gated,
    ]
    assert offered[0]["function"]["parameters"] == SCHEMA
    assert rig.odoo.named("voiceml_relay_tool") == [
        {"call_sid": CALL_SID, "name": "find_contact", "args": {}}
    ]
    _first, second = rig.model.streams()
    assert [message["role"] for message in second] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    made = second[2]["tool_calls"][0]
    assert (made["type"], made["id"], made["function"]["name"]) == (
        "function",
        "call_1",
        "find_contact",
    )
    answer = second[3]
    assert (answer["tool_call_id"], json.loads(answer["content"])["name"]) == (
        "call_1",
        "Caller Co",
    )


async def test_end_call(rig: Rig) -> None:
    rig.model.script = [tool("end_call", {}), text("never spoken")]
    rig.odoo.results["end_call"] = {"action": "hangup"}
    ws = await opened(rig)
    await prompt(ws, "Please end")
    frames = await frames_until(ws, "end")
    # Odoo's action URL says the goodbye: a farewell here would be said twice
    assert frames == [{"type": "end", "handoffData": HANGUP}]
    await closed(ws)
    assert (await settled(rig.odoo))["outcome"] == "hangup"
    assert len(rig.model.streams()) == 1
    summary = rig.model.requests[-1]["messages"]
    assert [message["role"] for message in summary] == ["system", "user", "user"], (
        "the summary request carries words only, never an unanswered tool call"
    )
    assert all("tool_calls" not in message for message in summary)


async def test_transfer(rig: Rig) -> None:
    rig.model.script = [tool("transfer", {"value": 7}), text("never spoken")]
    rig.odoo.results["transfer"] = {"action": "transfer", "user_id": 7}
    ws = await opened(rig)
    await prompt(ws, "A person, please")
    frames = await frames_until(ws, "end")
    handoff = {"type": "end", "handoffData": '{"action": "transfer", "user_id": 7}'}
    assert frames == [handoff], "nothing more is said before the handoff"
    await closed(ws)
    assert (await settled(rig.odoo))["outcome"] == "transfer"


async def test_gated_tools(rig: Rig) -> None:
    rig.model.script = [
        tool("press_keys", {"value": 5}),
        tool("switch_language", {"value": 5}),
        text("done"),
    ]
    rig.odoo.results["press_keys"] = {"action": "sendDigits", "digits": "1ww2"}
    rig.odoo.results["switch_language"] = {"action": "language", "language": "fr-CA"}
    ws = await opened(rig)
    await prompt(ws, "Menu")
    frames = await reply(ws)
    await ws.close()
    await settled(rig.odoo)
    actions = [frame for frame in frames if frame["type"] in ("sendDigits", "language")]
    if rig.profile["send_digits"]:
        assert actions == [
            {"type": "sendDigits", "digits": "1ww2"},
            {
                "type": "language",
                "ttsLanguage": "fr-CA",
                "transcriptionLanguage": "fr-CA",
            },
        ]
    else:
        assert actions == [], "a provider that ignores the message never sees it"
        assert rig.odoo.named("voiceml_relay_tool") == []
    assert tokens(frames) == [("done", True)]


async def test_unusable_actions_are_dropped(rig: Rig) -> None:
    for digits in ("1;2", 5, None):
        rig.model.script = [tool("press_keys", {"value": 5}), text("done")]
        rig.odoo.results["press_keys"] = {"action": "sendDigits", "digits": digits}
        ws = await opened(rig)
        await prompt(ws, "Menu")
        frames = await reply(ws)
        await ws.close()
        await settled(rig.odoo)
        assert [frame for frame in frames if frame["type"] == "sendDigits"] == []
        assert tokens(frames) == [("done", True)]


async def test_tool_refusals(rig: Rig) -> None:
    rig.model.script = [
        tool("steal", {}),
        tool("find_contact", {"value": "one"}),
        tool("find_contact", "not json"),
        text("All set."),
    ]
    ws = await opened(rig)
    await prompt(ws, "Help")
    assert tokens(await reply(ws)) == [("All set.", True)]
    await ws.close()
    await settled(rig.odoo)
    answers = [
        message for message in rig.model.streams()[-1] if message["role"] == "tool"
    ]
    results = [json.loads(message["content"]) for message in answers]
    assert [sorted(result) for result in results] == [["error"]] * 3
    assert "not available" in results[0]["error"]
    assert "invalid arguments" in results[1]["error"]
    assert "invalid arguments" in results[2]["error"]
    assert rig.odoo.named("voiceml_relay_tool") == [], "nothing invalid reaches Odoo"


async def test_tool_refused_by_odoo(rig: Rig) -> None:
    rig.odoo.refusing = {"find_contact"}
    rig.model.script = [tool("find_contact", {}), text("All set.")]
    ws = await opened(rig)
    await prompt(ws, "Help")
    assert tokens(await reply(ws)) == [("All set.", True)]
    await ws.close()
    await settled(rig.odoo)
    answer = rig.model.streams()[-1][3]
    assert answer == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": '{"error": "the tool could not be run"}',
    }


async def test_tool_rounds_are_bounded(rig: Rig) -> None:
    rig.model.script = [tool("find_contact", {}) for _ in range(ROUNDS)] + [
        text("Final.")
    ]
    ws = await opened(rig)
    await prompt(ws, "Keep looking")
    assert tokens(await reply(ws)) == [("Final.", True)]
    await ws.close()
    await settled(rig.odoo)
    assert len(rig.odoo.named("voiceml_relay_tool")) == ROUNDS
    assert "tools" not in rig.model.requests[ROUNDS], "the last round answers in words"


async def test_interrupt(rig: Rig) -> None:
    rig.model.pace = 0.1
    rig.model.script = [text("Hi ", "there", " again"), text("Sure.")]
    ws = await opened(rig)
    await prompt(ws, "Hello")
    first = json.loads(await asyncio.wait_for(ws.recv(), 3))
    assert first == {"type": "text", "token": "Hi ", "last": False}
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": "Hi "})
    rest = await reply(ws)
    assert " again" not in [token for token, _ in tokens(rest)], (
        "the stream was cancelled"
    )
    assert tokens(rest)[-1] == (" ", True), "the cut-off reply is closed"
    await prompt(ws, "Actually, bye")
    assert tokens(await reply(ws)) == [("Sure.", True)]
    await ws.close()
    finish = await settled(rig.odoo)
    assert finish["transcript"].split("\n")[1:3] == [
        "Agent: Hi ",
        "Caller: Actually, bye",
    ]
    kept = rig.model.streams()[1][2]
    assert kept == {"role": "assistant", "content": "Hi "}, (
        "only what was spoken is kept"
    )


async def test_dtmf_and_other_frames(rig: Rig) -> None:
    rig.model.script = [text("Five"), text("Still here")]
    ws = await opened(rig)
    await ws.send("not json")
    await say(ws, {"type": "info", "name": "configUpdated", "value": {}})
    await say(ws, {"type": "future", "x": 1})
    await say(
        ws, {"type": "error", "description": "Invalid message received, code: 64107"}
    )
    await say(ws, {"type": "dtmf", "digit": "5"})
    assert tokens(await reply(ws)) == [("Five", True)]
    await prompt(ws, "Still there?")
    assert tokens(await reply(ws)) == [("Still here", True)]
    await ws.close()
    assert (await settled(rig.odoo))["outcome"] == "completed"
    assert rig.model.streams()[0][1]["content"] == "(caller pressed 5)"


async def test_turn_limit(rig: Rig) -> None:
    rig.model.script = [text("a"), text("b")]
    ws = await opened(rig)
    for said in ("one", "two"):
        await prompt(ws, said)
        await reply(ws)
    await prompt(ws, "three")
    frames = await frames_until(ws, "end")
    assert (tokens(frames), frames[-1]["handoffData"]) == ([], HANGUP)
    await closed(ws)
    assert (await settled(rig.odoo))["outcome"] == "max_turns"
    assert len(rig.model.streams()) == 2, "the third prompt was never answered"


async def test_duration_limit(rig: Rig) -> None:
    slower = Config(
        "127.0.0.1:0", "https://odoo.example.com", "test", KEY, 2, 5.0, 4096, 2.0
    )
    async with stack(slower, rig.profile) as slow:
        slow.odoo.started["agent"]["max_duration"] = 1
        ws = await opened(slow)
        frames = await frames_until(ws, "end")
        assert (tokens(frames), frames[-1]["handoffData"]) == ([], HANGUP)
        assert (await settled(slow.odoo))["outcome"] == "max_duration"


async def test_idle_limit(rig: Rig) -> None:
    ws = await opened(rig)  # a caller who never says a word
    frames = await frames_until(ws, "end")
    assert frames == [{"type": "end", "handoffData": HANGUP}]
    assert (await settled(rig.odoo))["outcome"] == "idle"


async def test_odoo_outage(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("voiceml_relay.odoo.PAUSE", 0)
    ws = await connect(rig)  # a call Odoo does not know
    await say(ws, {"type": "setup", "callSid": "CA" + "1" * 32})
    await closed(ws)
    ws = await connect(rig)
    rig.odoo.down, rig.odoo.status = 1, 0  # unreachable right after the handshake
    await say(ws, {"type": "setup", "callSid": CALL_SID})
    await closed(ws)
    assert not rig.odoo.named("voiceml_relay_finish"), "an unopened session has nothing"
    rig.model.script = [text("a")]
    ws = await opened(rig)
    await prompt(ws, "one")
    await reply(ws)
    rig.odoo.down, rig.odoo.status = 3, 503
    await ws.close()
    assert (await settled(rig.odoo))["outcome"] == "completed"
    assert len(rig.odoo.named("voiceml_relay_finish")) == 4, (
        "three failures, then through"
    )
    rig.odoo.calls.clear()
    ws = await opened(rig)
    await prompt(ws, "two")
    await reply(ws)
    rig.odoo.down, rig.odoo.status = 99, 0
    with caplog.at_level(logging.ERROR, logger="voiceml_relay"):
        await ws.close()
        for _ in range(300):
            if len(rig.odoo.named("voiceml_relay_finish")) == 4:
                break
            await asyncio.sleep(0.01)
    assert len(rig.odoo.named("voiceml_relay_finish")) == 4, (
        "it gives up after four tries"
    )
    assert "finish_failed" in caplog.text and "llm-secret" not in caplog.text


async def test_unreadable_frames(rig: Rig) -> None:
    rig.model.script = [text("a")]
    ws = await opened(rig)
    for _ in range(9):
        await ws.send("garbage")
    await asyncio.sleep(0.02)
    await prompt(ws, "still there")
    assert tokens(await reply(ws)) == [("a", True)], (
        "nine unidentified frames are tolerated"
    )
    for _ in range(10):
        await ws.send("garbage")
    await closed(ws)
    assert (await settled(rig.odoo))["outcome"] == "completed"
    rig.odoo.calls.clear()
    ws = await opened(rig)
    with pytest.raises(ConnectionClosed):
        await ws.send(
            json.dumps({"type": "prompt", "voicePrompt": "x" * 5000, "last": True})
        )
        await asyncio.wait_for(ws.recv(), 3)
    assert (await settled(rig.odoo))["outcome"] == "error", "an oversized frame fails"


async def test_model_failures(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    for step in (503, "not a stream", "data: {broken}\n\n"):
        rig.odoo.calls.clear()
        rig.model.script = [step]
        ws = await opened(rig)
        await prompt(ws, "one")
        with caplog.at_level(logging.ERROR, logger="voiceml_relay"):
            frames = await frames_until(ws, "end")
        assert tokens(frames) == [(SORRY, True)]
        await closed(ws)
        assert (await settled(rig.odoo))["outcome"] == "error"
    assert "model_error" in caplog.text and "llm-secret" not in caplog.text
    rig.model.script = [text()]
    ws = await opened(rig)
    await prompt(ws, "one")
    rig.model.script = [text(), text("later")]
    ws = await opened(rig)
    await prompt(ws, "one")  # answered with silence
    await asyncio.sleep(0.05)
    await prompt(ws, "two")
    assert tokens(await reply(ws)) == [("later", True)], "the turn still ended"
    await ws.close()
    await settled(rig.odoo)


async def test_history(rig: Rig) -> None:
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    session.history = [{"role": "system", "content": "s"}]
    for turn in range(30):
        session.history += [
            {"role": "user", "content": f"q{turn}"},
            {"role": "assistant", "content": "a", "tool_calls": [{"id": f"c{turn}"}]},
            {"role": "tool", "tool_call_id": f"c{turn}", "content": "{}"},
        ]
    session._trim()
    kept = session.history
    assert len(kept) == 25 and kept[0]["role"] == "system"
    assert (kept[1]["content"], kept[-1]["tool_call_id"]) == ("q22", "c29"), (
        "whole turns stay"
    )
    system = session._system(
        {"prompt": "P", "greeting": "G", "language": "fr"}, {"context": {"name": "N"}}
    )
    assert (
        system.startswith("P\n") and '"name": "N"' in system and "Reply in fr" in system
    )


def test_config() -> None:
    with pytest.raises(ConfigError) as caught:
        load({})
    assert "RELAY_ODOO_URL" in str(caught.value) and "RELAY_ODOO_API_KEY" in str(
        caught.value
    )
    config = load(ENV)
    assert config.bind.rpartition(":")[::2] == ("0.0.0.0", "8765")
    assert (config.odoo_url, config.max_sessions, config.max_frame_bytes) == (
        "http://odoo:8069",
        100,
        65536,
    )
    for field, value in (
        ("RELAY_BIND", "noport"),
        ("RELAY_BIND", "host:0"),
        ("RELAY_ODOO_URL", "https://o/x"),
        ("RELAY_ODOO_URL", "ftp://o"),
        ("RELAY_MAX_SESSIONS", "0"),
        ("RELAY_IDLE_TIMEOUT", "ten"),
        ("RELAY_MAX_FRAME_BYTES", "10"),
        ("RELAY_TIMEOUT", "nan"),
        ("RELAY_TIMEOUT", "0"),
    ):
        with pytest.raises(ConfigError, match=field):
            load({**ENV, field: value})
    tuned = load(
        {
            **ENV,
            "RELAY_MAX_SESSIONS": "5",
            "RELAY_ODOO_DB": "base",
            "RELAY_TIMEOUT": "7",
        }
    )
    assert (tuned.max_sessions, tuned.odoo_db, tuned.idle_timeout) == (5, "base", 60.0)
    assert (config.timeout, tuned.timeout) == (20.0, 7.0)


def test_log_is_one_json_object() -> None:
    extra = {"fields": {"call_sid": "CA1", "turns": 2}}
    record = logging.getLogger("voiceml_relay").makeRecord(
        "voiceml_relay", logging.INFO, __file__, 1, "probe", (), None, extra=extra
    )
    line = json.loads(JsonFormatter().format(record))
    assert line["level"] == "INFO" and line["event"] == "probe"
    assert line["call_sid"] == "CA1" and line["turns"] == 2


def test_jsonschema() -> None:
    assert jsonschema.validate({"value": 2}, ARG) == {"value": 2}
    invalid: list[Any] = [
        {},
        {"value": "2"},
        {"value": True},
        {"value": 0},
        {"value": 2, "extra": 1},
        [],
        None,
    ]
    for bad in invalid:
        with pytest.raises(jsonschema.SchemaError):
            jsonschema.validate(bad, ARG)
    pattern = {"type": "string", "pattern": "^[0-9w#*]+$", "maxLength": 4}
    assert jsonschema.validate("1w#", pattern) == "1w#"
    for sample in ("1;2", "12345", ""):
        with pytest.raises(jsonschema.SchemaError):
            jsonschema.validate(sample, pattern)
    for schema, value in (
        ({"type": "number", "maximum": 3}, 4),
        ({"enum": ["a", "b"]}, "c"),
        ({"const": 1}, 2),
        ({"type": "array", "maxItems": 1, "items": ARG}, [{}, {"value": 1}]),
        ({"type": "array", "items": ARG}, [{"value": 1}, "bad"]),
        ({"type": "null"}, 0),
        ({"minimum": 1}, 0),
        ({"type": ["integer", "string"]}, 1.5),
        ({"oneOf": [{"const": 1}, {"const": 2}, {"type": "integer"}]}, 3.5),
        ({"minLength": 2}, "a"),
        ({"format": "email"}, "x"),
    ):
        with pytest.raises(jsonschema.SchemaError):
            jsonschema.validate(value, schema)
    assert jsonschema.validate("x", {"type": ["integer", "string"]}) == "x"
    assert jsonschema.validate(2, {"title": "T"}) == 2


async def test_socket_that_never_sets_up(rig: Rig) -> None:
    ws = await connect(rig)  # signed, but nothing is ever said
    await closed(ws)
    assert rig.odoo.named("voiceml_relay_start") == []
    ws = await connect(rig)
    await say(ws, {"type": "setup", "callSid": "CA-bad"})
    await closed(ws)
    assert rig.odoo.named("voiceml_relay_start") == [], (
        "a bad call id is never asked about"
    )
    assert rig.odoo.named("voiceml_relay_finish") == []


async def test_interrupt_during_tool(rig: Rig) -> None:
    rig.odoo.slow = 0.2
    rig.model.script = [tool("find_contact", {}), text("Done."), text("Next.")]
    ws = await opened(rig)
    await prompt(ws, "Look me up")
    await asyncio.sleep(0.03)  # the tool call is in flight
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": ""})
    assert tokens(await reply(ws)) == [("Done.", True)], "a tool in flight finishes"
    await prompt(ws, "Never mind")
    assert tokens(await reply(ws)) == [("Next.", True)]
    await ws.close()
    await settled(rig.odoo)
    second = rig.model.streams()[1]
    assert [message["role"] for message in second] == [
        "system",
        "user",
        "assistant",
        "tool",
    ]
    assert json.loads(second[3]["content"]) == {"echo": {}}


async def test_unexpected_tool_result(rig: Rig) -> None:
    rig.odoo.results["find_contact"] = ["not", "an", "object"]
    rig.model.script = [tool("find_contact", {}), text("All set.")]
    ws = await opened(rig)
    await prompt(ws, "Help")
    assert tokens(await reply(ws)) == [("All set.", True)]
    await ws.close()
    await settled(rig.odoo)
    answer = rig.model.streams()[-1][3]
    assert json.loads(answer["content"]) == {"error": "unexpected tool result"}


async def test_error_pages_and_odd_answers(rig: Rig) -> None:
    rig.odoo.down, rig.odoo.status, rig.odoo.plain = 1, 502, True
    assert await refused(rig) == 503, "an error page is still a failure"
    rig.odoo.started = []  # Odoo answers something that is not an object
    ws = await connect(rig)
    await say(ws, {"type": "setup", "callSid": CALL_SID})
    await closed(ws)
    assert rig.odoo.named("voiceml_relay_finish") == []
    rig.odoo.started = start(rig.profile)
    rig.model.script = [{"raw": ["data: {}"], "deltas": ["fine"]}]
    rig.model.summary = 503
    ws = await opened(rig)
    await prompt(ws, "one")
    assert tokens(await reply(ws)) == [("fine", True)], "events without choices pass by"
    await ws.close()
    finish = await settled(rig.odoo)
    assert (finish["outcome"], finish["summary"]) == ("completed", ""), (
        "no summary is fine"
    )


async def test_send_on_a_closed_socket(rig: Rig) -> None:
    class Dead:
        async def send(self, message: str) -> None:
            raise ConnectionClosedOK(None, None)

    session = Session(rig.config, rig.client, cast(ServerConnection, Dead()), 1)
    await session._send({"type": "end"})
    assert session.stop


def test_logging_setup(capsys: pytest.CaptureFixture[str]) -> None:
    logger = logging.getLogger("voiceml_relay")
    try:
        setup_logging()
        assert logger.level == logging.INFO and logger.handlers
        assert logging.getLogger("websockets").level == logging.WARNING
        log("listening", bind="127.0.0.1:8765")
        line = json.loads(capsys.readouterr().err)
        assert (line["event"], line["level"]) == ("listening", "INFO"), (
            "informational events are written"
        )
    finally:
        for handler in logger.handlers:
            logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)


async def test_late_interrupt_cuts_the_finished_reply(rig: Rig) -> None:
    rig.model.script = [text("Life is a complex set of ", "things."), text("Sure.")]
    ws = await opened(rig)
    await prompt(ws, "Tell me about life")
    await reply(ws)  # generated in full; the provider is still speaking it
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": "Life is a"})
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": ""})
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": "x" * 500})
    await prompt(ws, "Stop")
    await reply(ws)
    await ws.close()
    finish = await settled(rig.odoo)
    assert rig.model.streams()[1][2] == {"role": "assistant", "content": "Life is a"}
    assert "(caller interrupted after: Life is a)" in finish["transcript"]
    assert finish["transcript"].count("interrupted") == 1, (
        "an empty or longer utterance cuts nothing"
    )


async def test_tool_without_arguments(rig: Rig) -> None:
    empty = {"index": 0, "id": "call_1", "function": {"name": "find_contact"}}
    rig.model.script = [{"tool_calls": [empty]}, text("Found.")]
    ws = await opened(rig)
    await prompt(ws, "Who am I?")
    assert tokens(await reply(ws)) == [("Found.", True)]
    await ws.close()
    await settled(rig.odoo)
    assert rig.odoo.named("voiceml_relay_tool")[0]["args"] == {}, (
        "no arguments at all means an empty object"
    )


@pytest.mark.benchmark
async def test_first_token_latency(rig: Rig) -> None:
    """Prompt sent to first token sent, minus the fake model's own latency."""
    count = 100
    rig.relay.config = Config(
        "127.0.0.1:0",
        "https://odoo.example.com",
        "test",
        KEY,
        count + 1,
        10.0,
        65536,
        5.0,
    )
    rig.model.latency = 0.02
    rig.model.script = [text(f"answer {number}") for number in range(count)]

    async def one(number: int) -> float:
        ws = await connect(rig)
        await say(ws, {"type": "setup", "callSid": CALL_SID})
        await asyncio.sleep(0.01)
        started = time.perf_counter()
        await prompt(ws, "hello")
        frame = json.loads(await asyncio.wait_for(ws.recv(), 10))
        assert frame == {"type": "text", "token": f"answer {number}", "last": True}
        await ws.close()
        return time.perf_counter() - started - rig.model.latency

    samples = sorted(await asyncio.gather(*(one(number) for number in range(count))))
    for _ in range(300):
        if len(rig.odoo.named("voiceml_relay_finish")) == count:
            break
        await asyncio.sleep(0.01)
    median = statistics.median(samples)
    p95 = samples[95]
    print(
        f"\nfirst token, {count} sessions: median {median * 1000:.1f} ms, "
        f"p95 {p95 * 1000:.1f} ms"
    )
    assert median < 0.5 and len(rig.odoo.named("voiceml_relay_finish")) == count
