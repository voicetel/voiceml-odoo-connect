"""End-to-end relay tests: a real server on a loopback port, a fake Odoo and model."""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import json
import logging
import pathlib
import re
import statistics
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
import pytest
import websockets.asyncio.client
import websockets.asyncio.server
from voiceml_relay.config import (
    Config,
    ConfigError,
    JsonFormatter,
    load,
    log,
    setup_logging,
    split_bind,
)
from voiceml_relay.llm import LLM
from voiceml_relay.odoo import Odoo, OdooError
from voiceml_relay.server import Relay, binding_of, company_of, valid_host
from voiceml_relay.session import (
    CONNECTION_TYPE_KEY,
    MAX_CALLS,
    PROVIDER_SESSION_KEY,
    QUEUE,
    ROUNDS,
    SORRY,
    TRANSCRIPT_CHARS,
    Session,
    SessionRegistry,
)
from websockets.asyncio.client import ClientConnection
from websockets.asyncio.server import ServerConnection
from websockets.exceptions import (
    ConnectionClosed,
    ConnectionClosedError,
    ConnectionClosedOK,
    InvalidStatus,
)
from websockets.frames import Close

from voiceml_relay import jsonschema

PROFILES = {
    "voiceml": {"send_digits": False, "language_switch": False},
    "twilio": {"send_digits": True, "language_switch": True},
}
CALL_SID = "CA" + "0" * 32
PROVIDER_SESSION = "VX" + "1" * 32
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
        self.socket = ""
        self.provider = ""
        self.state: dict[str, Any] | None = None
        self.state_provider = ""
        self.url = ""
        self.down = 0  # fail this many requests, counting down
        self.status = 503  # 0 means the connection failed
        self.refusing: set[str] = set()
        self.results: dict[str, Any] = {}
        self.plain = False  # answer an error status with text, not JSON
        self.slow = 0.0  # seconds a request is held up
        self.slow_on = "voiceml_relay_tool"  # and the method that is
        self.refusal = "not enabled"  # why a refused tool was refused
        self.garbled = False  # answer 200 with a body that is not JSON
        self.verify_error = False  # answer verify with a 200 JSON error object
        self.leases = True  # a connector that gives the call to the named session
        self.held = False  # another session holds the call: a start is refused
        self.failure: type[httpx.TransportError] = httpx.ConnectError

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.slow and request.url.path.endswith("/" + self.slow_on):
            await asyncio.sleep(self.slow)
        return self.respond(request)

    def _start_response(self, payload: dict[str, Any]) -> httpx.Response:
        if self.held:
            held = "Another relay session holds this agent call."
            return httpx.Response(422, json={"message": held})
        context = payload.get("context", {})
        session = context.get("voiceml_relay_session")
        provider = context.get(PROVIDER_SESSION_KEY)
        connection_type = context.get(CONNECTION_TYPE_KEY, "initial")
        if not (self.leases and session and isinstance(self.started, dict)):
            return httpx.Response(200, json=self.started)
        if provider:
            if (
                self.provider
                and self.provider != provider
                and connection_type == "reconnect"
            ) or (
                self.socket
                and self.socket != session
                and not (connection_type == "reconnect" and self.provider == provider)
            ):
                held = "Another relay session holds this agent call."
                return httpx.Response(422, json={"message": held})
            self.socket, self.provider = session, provider
        answer = {**self.started, "session": session}
        if provider and self.state_provider == provider and self.state is not None:
            answer["state"] = self.state
        return httpx.Response(200, json=answer)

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
            raise self.failure("odoo is down")
        if self.garbled:
            return httpx.Response(200, text="<html>a proxy's page</html>")
        if method == "voiceml_relay_verify":
            if self.verify_error:
                return httpx.Response(200, json={"error": {"message": "refused"}})
            trusted = payload["url"] == self.url and payload["signature"] == SIGNATURE
            return httpx.Response(200, json=trusted)
        if method == "voiceml_relay_start":
            if payload["call_sid"] != CALL_SID:
                return httpx.Response(500, json={"message": "Unknown agent call."})
            return self._start_response(payload)
        if method == "voiceml_relay_state":
            self.state = payload["state"]
            self.state_provider = payload.get("context", {}).get(
                PROVIDER_SESSION_KEY, ""
            )
            return httpx.Response(200, json=True)
        if method == "voiceml_relay_tool":
            if payload["name"] in self.refusing:
                return httpx.Response(403, json={"message": self.refusal})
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
        lines += step.get("tail", [])  # raw events after the scripted ones
        if step.get("done", True):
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


async def opened(
    rig: Rig,
    session_id: str | None = None,
    connection_type: str = "initial",
    reconnect_attempt: int | None = None,
) -> ClientConnection:
    """A socket whose session is live: setup was sent and accepted."""
    ws = await connect(rig)
    setup: dict[str, Any] = {"type": "setup", "callSid": CALL_SID}
    if session_id is not None:
        setup["sessionId"] = session_id
        setup["connectionType"] = connection_type
    if reconnect_attempt is not None:
        setup["reconnectAttempt"] = reconnect_attempt
    await say(ws, setup)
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


async def settled_containing(odoo: FakeOdoo, needle: str) -> dict[str, Any]:
    """Wait for a particular cumulative result, not an earlier disconnect."""
    for _ in range(300):
        for payload in odoo.named("voiceml_relay_finish"):
            if needle in payload["transcript"]:
                return payload
        await asyncio.sleep(0.01)
    raise AssertionError(f"the result containing {needle!r} was never delivered")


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
    rig.odoo.down, rig.odoo.status = 2, 0
    assert await refused(rig) == 503, "nothing is trusted while Odoo cannot be asked"
    assert not rig.odoo.down, "an unanswered verify is asked once more"
    ws = await connect(rig)
    await say(ws, {"type": "setup", "callSid": CALL_SID})
    await asyncio.sleep(0.02)
    assert rig.odoo.named("voiceml_relay_verify")[-1]["url"] == rig.odoo.url
    assert len(rig.odoo.named("voiceml_relay_start")) == 1
    await ws.close()
    await settled(rig.odoo)


async def test_the_calls_secret_in_the_url_reaches_odoo(rig: Rig) -> None:
    binding = "a" * 64
    for path in (
        "/ws/1?t=short",
        "/ws/1?x=1",
        f"/ws/1?t={binding}&x=1",
        f"/ws/1?t={binding.upper()}",
    ):
        assert await refused(rig, path) == 404, path
    assert not rig.odoo.named("voiceml_relay_verify"), "refused before Odoo"
    rig.odoo.url = f"wss://{rig.base}/ws/1?t={binding}"
    ws = await websockets.asyncio.client.connect(
        f"ws://{rig.base}/ws/1?t={binding}",
        additional_headers={"X-Twilio-Signature": SIGNATURE},
    )
    await say(ws, {"type": "setup", "callSid": CALL_SID})
    await asyncio.sleep(0.02)
    # the signature covers the query, and Odoo checks the secret on start
    assert rig.odoo.named("voiceml_relay_verify")[-1]["url"] == rig.odoo.url
    (start,) = rig.odoo.named("voiceml_relay_start")
    assert start["context"]["voiceml_relay_binding"] == binding
    await ws.close()
    await settled(rig.odoo)


def test_company_of_refuses_any_other_query() -> None:
    assert company_of("/ws/7") == 7
    assert company_of("/ws/7?t=" + "b" * 64) == 7
    for path in ("/ws/7?", "/ws/7?t=", "/ws/7?t=" + "b" * 63, "/ws/7?t=" + "b" * 65):
        assert company_of(path) is None, path
    assert binding_of("/ws/7?t=" + "b" * 64) == "b" * 64
    assert binding_of("/ws/7") == ""


async def test_a_url_without_a_secret_sends_none(rig: Rig) -> None:
    ws = await opened(rig)
    (start,) = rig.odoo.named("voiceml_relay_start")
    assert "voiceml_relay_binding" not in start["context"]
    await ws.close()
    await settled(rig.odoo)


async def test_handshake_requires_an_explicit_true(rig: Rig) -> None:
    rig.odoo.verify_error = True
    assert await refused(rig) == 403, "a 200 error object is not a verification"
    assert len(rig.odoo.named("voiceml_relay_verify")) == 1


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


async def test_reconnect_restores_the_conversation(rig: Rig) -> None:
    rig.model.script = [text("First"), text("Second")]
    first = await opened(rig, PROVIDER_SESSION)
    await prompt(first, "one")
    assert tokens(await reply(first)) == [("First", True)]
    await first.close(1001)
    second = await opened(rig, PROVIDER_SESSION, "reconnect", 1)
    await prompt(second, "two")
    assert tokens(await reply(second)) == [("Second", True)]
    await second.close()
    final = await settled_containing(rig.odoo, "Caller: two")
    assert final["transcript"] == (
        "Caller: one\nAgent: First\nCaller: two\nAgent: Second"
    )
    assert final["outcome"] == "completed"
    starts = rig.odoo.named("voiceml_relay_start")
    assert len(starts) == 2
    first_context = starts[0]["context"]
    second_context = starts[1]["context"]
    assert (
        first_context["voiceml_relay_session"]
        != second_context["voiceml_relay_session"]
    )
    assert second_context[PROVIDER_SESSION_KEY] == PROVIDER_SESSION
    assert second_context[CONNECTION_TYPE_KEY] == "reconnect"
    assert second_context["voiceml_relay_reconnect_attempt"] == 1
    streams = rig.model.streams()
    assert [
        message["content"] for message in streams[1] if message["role"] == "user"
    ] == [
        "one",
        "two",
    ]


async def test_out_of_order_reconnect_answers_keep_the_higher_attempt(
    rig: Rig,
) -> None:
    class Socket:
        def __init__(self) -> None:
            self.closed: list[int] = []

        async def close(self, code: int = 1000) -> None:
            self.closed.append(code)

    class FakeRelayOdoo:
        def __init__(self) -> None:
            self.lease = ""
            self.first: Session | None = None
            self.first_started = asyncio.Event()
            self.release_first = asyncio.Event()
            self.finishes: list[dict[str, Any]] = []

        async def call(
            self, method: str, payload: dict[str, Any], retry: bool = False
        ) -> Any:
            session = payload.get("context", {}).get("voiceml_relay_session")
            if method == "voiceml_relay_start":
                self.lease = session
                if self.first is not None and session == self.first.session_id:
                    self.first_started.set()
                    await self.release_first.wait()
                return {**start(rig.profile), "session": session}
            if method == "voiceml_relay_state":
                return True
            if method == "voiceml_relay_finish":
                if session == self.lease:
                    self.finishes.append(payload)
                return True
            raise AssertionError(method)

    odoo = FakeRelayOdoo()
    registry = SessionRegistry()
    initial = Session(
        rig.config,
        cast(Odoo, odoo),
        cast(ServerConnection, Socket()),
        1,
        registry=registry,
    )
    initial.call_sid = CALL_SID
    initial.provider_session_id = PROVIDER_SESSION
    await registry.attach(initial, PROVIDER_SESSION, False)
    first = Session(
        rig.config,
        cast(Odoo, odoo),
        cast(ServerConnection, Socket()),
        1,
        registry=registry,
    )
    second = Session(
        rig.config,
        cast(Odoo, odoo),
        cast(ServerConnection, Socket()),
        1,
        registry=registry,
    )
    odoo.first = first

    async def setup(session: Session, attempt: int) -> None:
        event: dict[str, Any] = {
            "type": "setup",
            "callSid": CALL_SID,
            "sessionId": PROVIDER_SESSION,
            "connectionType": "reconnect",
            "reconnectAttempt": attempt,
        }
        await session._setup(event)

    first_task = asyncio.create_task(setup(first, 1))
    await odoo.first_started.wait()
    second_task = asyncio.create_task(setup(second, 2))
    await second_task
    odoo.release_first.set()
    await first_task

    assert first.superseded
    assert not second.superseded
    second.transcript = ["Caller: two"]
    await second.finish()
    await first.finish()
    assert len(odoo.finishes) == 1
    assert odoo.finishes[0]["transcript"] == "Caller: two"
    assert odoo.finishes[0]["context"]["voiceml_relay_session"] == second.session_id


async def test_reconnect_restores_the_odoo_checkpoint(rig: Rig) -> None:
    rig.model.script = [text("First"), text("Second")]
    first = await opened(rig, PROVIDER_SESSION)
    await prompt(first, "one")
    await reply(first)
    await first.close(1001)
    await settled(rig.odoo)
    # Force the next socket to use the persisted checkpoint rather than the
    # in-process registry, as after a relay process restart.
    rig.relay.sessions._sessions.clear()
    second = await opened(rig, PROVIDER_SESSION, "reconnect", 1)
    await prompt(second, "two")
    assert tokens(await reply(second)) == [("Second", True)]
    await second.close()
    final = await settled_containing(rig.odoo, "Caller: two")
    assert final["transcript"] == (
        "Caller: one\nAgent: First\nCaller: two\nAgent: Second"
    )
    streams = rig.model.streams()
    assert [
        message["content"] for message in streams[1] if message["role"] == "user"
    ] == [
        "one",
        "two",
    ]


async def test_an_ordinary_end_saves_no_checkpoint(rig: Rig) -> None:
    rig.model.script = [text("Bye")]
    ws = await opened(rig, PROVIDER_SESSION)
    await prompt(ws, "one")
    await reply(ws)
    before = len(rig.odoo.named("voiceml_relay_state"))
    await ws.close()
    final = await settled(rig.odoo)
    assert final["outcome"] == "completed"
    # the call is over: a checkpoint at the end would only be refused
    assert len(rig.odoo.named("voiceml_relay_state")) == before


async def test_reconnect_requires_a_provider_session(rig: Rig) -> None:
    ws = await connect(rig)
    await say(
        ws,
        {"type": "setup", "callSid": CALL_SID, "connectionType": "reconnect"},
    )
    await closed(ws)
    assert not rig.odoo.named("voiceml_relay_start")
    assert not rig.odoo.named("voiceml_relay_finish")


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
        {
            "call_sid": CALL_SID,
            "name": "find_contact",
            "args": {},
            "context": rig.odoo.named("voiceml_relay_start")[0]["context"],
        }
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


async def test_arguments_nested_too_deeply_are_invalid(rig: Rig) -> None:
    """Deeper than Python parses (5,000 levels on 3.10): an answer, not a failure."""
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    session.schemas = {"find_contact": {"type": "object"}}
    nested = "[" * 60000 + "]" * 60000
    result = await session._tool(
        {"id": "c1", "function": {"name": "find_contact", "arguments": nested}}
    )
    assert result == {"error": "invalid arguments (nested too deeply)"}


async def test_a_checkpoint_keeps_within_odoo_limit(rig: Rig) -> None:
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    session.transcript = [f"Caller: {n} " + "x" * 3990 for n in range(120)]
    state = session._state()
    assert len("\n".join(state["transcript"])) <= TRANSCRIPT_CHARS
    assert state["transcript"][-1] == session.transcript[-1], "the latest lines kept"
    assert len(json.dumps(state)) < 500000


async def test_a_restored_history_is_checked_message_by_message(rig: Rig) -> None:
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    broken: list[list[dict[str, Any]]] = [
        [{}],
        [{"role": "user"}],
        [{"role": "x", "content": "a"}],
    ]
    for history in broken:
        assert not session._restore_state({"history": history, "max_turns": 5})
    good = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None},
    ]
    assert session._restore_state({"history": good, "max_turns": 5})


async def test_an_interrupt_during_the_last_piece_cuts_this_reply(rig: Rig) -> None:
    class Socket:
        def __init__(self) -> None:
            self.session: Session | None = None

        async def send(self, frame: str) -> None:
            if json.loads(frame).get("last") and self.session is not None:
                # the caller speaks while the last piece goes out
                self.session._interrupt({"utteranceUntilInterrupt": "Hello"})
                await asyncio.sleep(0)

    socket = Socket()
    session = Session(rig.config, rig.client, cast(ServerConnection, socket), 1)
    socket.session = session
    earlier = {"role": "assistant", "content": "An earlier reply"}
    session.history, session.last = [earlier], earlier
    await session._complete("Hello there, friend", [], " friend")
    assert earlier["content"] == "An earlier reply", "the earlier reply is untouched"
    assert session.history[-1]["content"] == "Hello"
    assert session.transcript[-1] == "(caller interrupted after: Hello)"


async def test_a_superseded_socket_is_closed(rig: Rig) -> None:
    class Socket:
        closed: int | None = None

        async def close(self, code: int = 1000) -> None:
            self.closed = code

    old = Socket()
    previous = Session(rig.config, rig.client, cast(ServerConnection, old), 1)
    previous.call_sid = CALL_SID
    current = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    current.call_sid = CALL_SID
    registry = SessionRegistry()
    await registry.attach(previous, PROVIDER_SESSION, False)
    await registry.attach(current, PROVIDER_SESSION, True)
    assert previous.superseded and previous.stop
    assert old.closed == 1000


async def test_a_superseded_holder_still_saves_and_finishes(rig: Rig) -> None:
    ws = await opened(rig, PROVIDER_SESSION)
    session = rig.relay.sessions._sessions[(1, CALL_SID, PROVIDER_SESSION)]
    before = len(rig.odoo.named("voiceml_relay_state"))
    session.superseded = True
    await session._save_state()
    assert len(rig.odoo.named("voiceml_relay_state")) == before + 1
    await ws.close()
    final = await settled(rig.odoo)
    assert final["context"]["voiceml_relay_session"] == session.session_id
    assert final["outcome"] == "completed"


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
        "content": '{"error": "the tool could not be run: not enabled"}',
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
    last = rig.model.requests[ROUNDS]
    assert last["tool_choice"] == "none", "the last round answers in words"
    assert "tools" in last, "a history holding tool messages still names the tools"
    assert all("tool_choice" not in request for request in rig.model.requests[:ROUNDS])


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
    finish = await settled(rig.odoo)
    assert (finish["outcome"], finish["summary"]) == ("idle", "")
    assert not rig.model.requests, "a call without a turn is not summarized"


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
    rig.model.script = [text("b")]  # answered in words: the session waits for the close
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
    assert (await settled(rig.odoo))["outcome"] == "error", "ten in a row fail"
    rig.odoo.calls.clear()
    ws = await opened(rig)
    with pytest.raises(ConnectionClosed):
        await ws.send(
            json.dumps({"type": "prompt", "voicePrompt": "x" * 5000, "last": True})
        )
        await asyncio.wait_for(ws.recv(), 3)
    assert (await settled(rig.odoo))["outcome"] == "error", "an oversized frame fails"


async def test_model_failures(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    silent = {"raw": ["data: {}"], "deltas": [" "]}
    steps: list[Any] = [503, "not a stream", "data: {broken}\n\n", text(), silent]
    for step in steps:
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


async def test_session_failed_logs_scrubbed_bounded_error(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    odoo_key = "odoo-live-key-9f8e7d6c5b"
    llm_key = "sk-llm-live-1234567890abcd"
    env_key = "env-relay-key-001122334455"
    bearer = "Bearer tok-live-abcdef1234567890"
    userinfo = "https://alice:supersecretpw@llm.example.com/v1"
    monkeypatch.setenv("RELAY_ODOO_API_KEY", env_key)
    config = dataclasses.replace(rig.config, odoo_key=odoo_key)

    sent: list[dict[str, Any]] = []

    class StubWs:
        async def send(self, data: str) -> None:
            sent.append(json.loads(data))

    session = Session(config, rig.client, cast(ServerConnection, StubWs()), 1)
    session.call_sid = CALL_SID
    session.llm = LLM(config.timeout, "https://llm.example.com/v1", "m", llm_key)
    message = (
        f"upstream failed with key {odoo_key} and {llm_key} and {env_key}; "
        f"{bearer} to {userinfo} — request rejected by remote host"
    )

    async def boom() -> None:
        raise RuntimeError(message)

    async def quiet_reader() -> None:
        await asyncio.sleep(5)

    monkeypatch.setattr(session, "_loop", boom)
    monkeypatch.setattr(session, "_read", quiet_reader)
    try:
        with caplog.at_level(logging.ERROR, logger="voiceml_relay"):
            await session.run()
    finally:
        await session.close_model()

    assert session.outcome == "error" and session.stop is True
    assert {"type": "end", "handoffData": json.dumps({"action": "hangup"})} in sent
    (logged,) = fields(caplog, "session_failed")
    assert logged["error"] == "RuntimeError"
    detail = logged["detail"]
    assert isinstance(detail, str) and "upstream failed" in detail
    assert 0 < len(detail) <= 200
    assert "Bearer ***" in detail and "https://***@llm.example.com/v1" in detail
    for secret in (
        odoo_key,
        llm_key,
        env_key,
        "supersecretpw",
        "alice:",
        "tok-live-abcdef1234567890",
    ):
        assert secret not in detail and secret not in caplog.text


def test_error_detail_scrubs_before_cut_and_skips_short_values(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RELAY_ODOO_API_KEY", raising=False)
    short = dataclasses.replace(rig.config, odoo_key="ab")
    session = Session(short, rig.client, cast(ServerConnection, object()), 1)
    assert session._error_detail(ValueError("short ab value")) == "short ab value"

    odoo_key = "odoo-boundary-key-abcdef123456"
    config = dataclasses.replace(rig.config, odoo_key=odoo_key)
    session = Session(config, rig.client, cast(ServerConnection, object()), 1)
    # A secret straddling the 200-char cut must not leak its leading characters.
    detail = session._error_detail(RuntimeError("x" * 170 + " " + odoo_key + " tail"))
    assert "***" in detail and odoo_key[:8] not in detail
    assert len(session._error_detail(ValueError("y" * 500))) == 200
    monkeypatch.setenv("RELAY_ODOO_API_KEY", "")
    assert session._error_detail(ValueError("plain")) == "plain"


def test_history_trim_rebinds_when_cut_is_zero(rig: Rig) -> None:
    """A cut index of 0 is a valid cut (not falsy); trimming still runs."""
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    session.history = [{"role": "system", "content": "s"}] + [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"}
        for i in range(10)
    ]
    before = session.history
    session._trim()
    assert session.history == before
    assert session.history is not before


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
        ("RELAY_MAX_SESSIONS", "inf"),
        ("RELAY_MAX_SESSIONS", "1e30"),
        ("RELAY_IDLE_TIMEOUT", "-inf"),
        ("RELAY_MAX_FRAME_BYTES", "1e12"),
        ("RELAY_TIMEOUT", "1e9"),
        ("RELAY_ODOO_URL", "https://o?db=x"),
        ("RELAY_ODOO_URL", "https://o?"),
        ("RELAY_ODOO_URL", "https://o#top"),
        ("RELAY_BIND", "::1:8765"),
        ("RELAY_BIND", "[::1]:port"),
        ("RELAY_BIND", "[]:8765"),
        ("RELAY_ODOO_URL", "http://odoo:bad"),
        ("RELAY_ODOO_URL", "http://odoo:65536"),
        ("RELAY_ODOO_URL", "http://odoo:0"),
        ("RELAY_ODOO_URL", "http://odoo:"),
        ("RELAY_ODOO_URL", "http://[::1"),
        ("RELAY_ODOO_URL", "http://user:pw@odoo"),
        ("RELAY_ODOO_URL", "//odoo"),
        ("RELAY_ODOO_URL", "http://?x"),
        ("RELAY_ODOO_URL", "http://odoo:12x"),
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
    assert split_bind(load({**ENV, "RELAY_BIND": "[::1]:8765"}).bind) == ("::1", 8765)
    assert split_bind("0.0.0.0:8765") == ("0.0.0.0", 8765)
    for origin in (
        "http://odoo",
        "https://odoo.example.com:8069",
        "http://127.0.0.1:8069",
        "http://[::1]:8069",
        "https://[2001:db8::1]",
    ):
        assert load({**ENV, "RELAY_ODOO_URL": origin}).odoo_url == origin


async def test_a_malformed_odoo_url_is_an_odoo_error(rig: Rig) -> None:
    client = Odoo(dataclasses.replace(rig.config, odoo_url="http://odoo:bad"))
    try:
        with pytest.raises(OdooError) as caught:
            await client.call("voiceml_relay_verify", {})
        assert caught.value.status == 0
    finally:
        await client.aclose()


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
    fitting: list[tuple[dict[str, Any], Any]] = [
        ({"enum": ["a", "b"]}, "b"),
        ({"const": 1}, 1),
        ({"type": "number", "minimum": 1, "maximum": 3}, 3),
        ({"type": "array", "maxItems": 2, "items": ARG}, [{"value": 1}]),
        ({"type": "array"}, [1, "any"]),
        ({"oneOf": [{"const": 1}, {"type": "string"}]}, "x"),
        ({"$schema": "https://json-schema.org/draft/2020-12/schema"}, None),
    ]
    for rule, fit in fitting:
        assert jsonschema.validate(fit, rule) == fit
    misfitting: list[tuple[dict[str, Any], Any]] = [
        ({"oneOf": [{"type": "integer"}, {"minimum": 1}]}, 2),  # both forms match
        ({"maxLength": 1}, "ab"),
    ]
    for rule, misfit in misfitting:
        with pytest.raises(jsonschema.SchemaError):
            jsonschema.validate(misfit, rule)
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
    rig.model.script = [{"raw": ["data: {}", "data: [1]"], "deltas": ["fine"]}]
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


def fields(caplog: pytest.LogCaptureFixture, event: str) -> list[dict[str, Any]]:
    """The structured fields of every captured ``event`` record."""
    return [
        cast(dict[str, Any], record.__dict__["fields"])
        for record in caplog.records
        if record.getMessage() == event
    ]


async def raw_status(rig: Rig, headers: list[str], stay: float | None = None) -> int:
    """The status of a hand-written upgrade request; ``stay`` hangs up early."""
    host, port = rig.base.split(":")
    reader, writer = await asyncio.open_connection(host, int(port))
    request = [
        "GET /ws/1 HTTP/1.1",
        *headers,
        "Upgrade: websocket",
        "Connection: Upgrade",
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
        "Sec-WebSocket-Version: 13",
        "\r\n",
    ]
    writer.write("\r\n".join(request).encode())
    try:
        if stay is not None:
            await asyncio.sleep(stay)
            return 0
        return int((await asyncio.wait_for(reader.readline(), 3)).split()[1])
    finally:
        writer.close()
        await writer.wait_closed()


async def idle(relay: Relay) -> None:
    """Every slot is free again."""
    for _ in range(300):
        if not relay.live and not relay.pending and not relay.watchers:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"slots leaked: {relay.live} live, {len(relay.pending)} held")


async def test_repeated_headers_are_refused(rig: Rig) -> None:
    host, signed = f"Host: {rig.base}", f"X-Twilio-Signature: {SIGNATURE}"
    assert await raw_status(rig, [host, signed]) == 101
    assert await raw_status(rig, [host, signed, signed]) == 403
    assert await raw_status(rig, [host, host, signed]) == 403
    assert await raw_status(rig, [signed]) == 403
    assert len(rig.odoo.named("voiceml_relay_verify")) == 1, (
        "an ambiguous request is never put to Odoo"
    )


VALID_HOSTS = [
    "relay.example.com",
    "relay.example.com.",
    "Relay.Example.COM",
    "relay.example.com:443",
    "relay.example.com:8443",
    "relay",
    "my_relay:8765",
    "xn--bcher-kva.example",
    "127.0.0.1",
    "127.0.0.1:8765",
    "[::1]",
    "[::1]:8765",
    "[2001:db8::1]",
    "[::ffff:10.0.0.1]:443",
    ".".join(["a" * 63, "a" * 63, "a" * 63, "a" * 61]) + ":65535",
]
INVALID_HOSTS = [
    "",
    ".",
    " relay.example.com",
    "relay.example.com ",
    "relay .example.com",
    "relay.example.com\t",
    "relay.example.com\nX-Injected: 1",
    "relay.example.com\x00",
    "relay.example.com\x7f",
    "relay.example.com\u200b",
    "relay\u3002example.com",
    "user@relay.example.com",
    "user:pw@relay.example.com",
    "relay.example.com@evil.example",
    "relay.example.com:443@evil.example",
    "relay.example.com/ws/1",
    "relay.example.com?x=1",
    "relay.example.com#frag",
    "relay.example.com\\@evil.example",
    "relay%2eexample.com",
    "relay%40example.com",
    "relay.example.com,evil.example",
    "relay.example.com;evil=1",
    "http://relay.example.com",
    "//relay.example.com",
    "-relay.example.com",
    "relay-.example.com",
    "relay..example.com",
    ".relay.example.com",
    "example.1",
    "1.2.3",
    "1.2.3.999",
    "010.0.0.1",
    "127.1",
    "2130706433",
    "relay.example.com:",
    "relay.example.com:0",
    "relay.example.com:65536",
    "relay.example.com:999999",
    "relay.example.com:-1",
    "relay.example.com:abc",
    "relay.example.com:+443",
    "::1",
    "::1:8765",
    "[::1",
    "[]",
    "[::g]",
    "[fe80::1%25eth0]",
    "[1.2.3.4]:80",
    "[::1]x",
    "[::1]:",
    "[::1]:0",
    "[::1]:65536",
    "[::1]:80:90",
    "a" * 250 + ".example",  # within authority length, over the DNS name limit
    "a" * 254 + ".example",
]


@pytest.mark.parametrize("value", VALID_HOSTS)
def test_valid_host_authorities(value: str) -> None:
    assert valid_host(value)


@pytest.mark.parametrize("value", INVALID_HOSTS)
def test_invalid_host_authorities(value: str) -> None:
    assert not valid_host(value)


async def test_malformed_host_headers_cost_no_limit_or_odoo_call(rig: Rig) -> None:
    bad = [
        "user:pw@relay.example.com",
        "relay.example.com@evil.example",
        "relay.example.com:443@evil.example",
        "relay.example.com/ws/1",
        "relay.example.com?x=1",
        "relay.example.com#frag",
        "relay.example.com%40evil.example",
        "relay.example.com\\@evil.example",
        "relay .example.com",
        "",
        "relay.example.com:0",
        "relay.example.com:99999",
        "::1",
        "[::1]extra",
        "relay.example.com:65536",
    ]
    signed = f"X-Twilio-Signature: {SIGNATURE}"
    for authority in bad:
        assert await raw_status(rig, [f"Host: {authority}", signed]) == 403
    assert rig.odoo.named("voiceml_relay_verify") == []
    assert not rig.relay.handshakes.sources, (
        "a malformed Host is refused before handshake limits are touched"
    )
    assert rig.relay.handshakes.pending == 0


@pytest.mark.parametrize(
    "authority",
    [
        "relay.example.com",
        "relay.example.com:8443",
        "127.0.0.1:443",
        "[::1]:8443",
        "Relay.Example.com:443",
    ],
)
async def test_valid_host_authority_reaches_verification(
    rig: Rig, authority: str
) -> None:
    rig.odoo.url = f"wss://{authority}/ws/1"
    status = await raw_status(
        rig, [f"Host: {authority}", f"X-Twilio-Signature: {SIGNATURE}"]
    )
    assert status == 101
    await idle(rig.relay)
    verified = rig.odoo.named("voiceml_relay_verify")
    assert len(verified) == 1
    assert verified[0]["url"] == rig.odoo.url


async def test_slots_are_reserved_and_released(rig: Rig) -> None:
    rig.odoo.slow, rig.odoo.slow_on = 0.1, "voiceml_relay_verify"
    burst = await asyncio.gather(
        *(connect(rig) for _ in range(5)), return_exceptions=True
    )
    through = [ws for ws in burst if isinstance(ws, ClientConnection)]
    statuses = [
        error.response.status_code
        for error in burst
        if isinstance(error, InvalidStatus)
    ]
    assert (len(through), statuses) == (2, [503] * 3), "a burst cannot pass the cap"
    assert len(rig.odoo.named("voiceml_relay_verify")) == 2, (
        "nothing over the cap is put to Odoo"
    )
    for ws in through:
        await ws.close()
    await idle(rig.relay)
    rig.odoo.slow = 0.0
    assert await refused(rig, signature="d3Jvbmctc2lnbmF0dXJlLWhlcmU=") == 403
    rig.odoo.down, rig.odoo.status = 1, 503
    assert await refused(rig) == 503
    rig.odoo.garbled = True
    assert await refused(rig) == 503, "a 200 that is not JSON is a failure, not a 500"
    rig.odoo.garbled = False
    await idle(rig.relay)
    rig.odoo.slow = 0.2  # a caller that gives up while Odoo is being asked
    signed = [f"Host: {rig.base}", f"X-Twilio-Signature: {SIGNATURE}"]
    await raw_status(rig, signed, stay=0.05)
    await idle(rig.relay)
    rig.odoo.slow = 0.0
    ws = await opened(rig)
    assert (rig.relay.live, len(rig.relay.pending)) == (1, 0)
    await ws.close()
    await settled(rig.odoo)
    await idle(rig.relay)


async def test_verify_is_retried_once(rig: Rig) -> None:
    rig.odoo.down, rig.odoo.status = 1, 0
    ws = await opened(rig)
    assert len(rig.odoo.named("voiceml_relay_verify")) == 2
    await ws.close()
    await settled(rig.odoo)


async def test_slow_verify_is_a_503(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    options: dict[str, Any] = {}

    def spy(*args: Any, **kwargs: Any) -> Any:
        options.update(kwargs)
        return websockets.asyncio.server.serve(*args, **kwargs)

    monkeypatch.setattr("voiceml_relay.server.serve", spy)
    quick = dataclasses.replace(rig.config, timeout=0.2)
    async with stack(quick, rig.profile) as slow:
        assert options["open_timeout"] == 5.2, "longer than a request to Odoo"
        slow.odoo.slow, slow.odoo.slow_on = 0.2, "voiceml_relay_verify"
        slow.odoo.down, slow.odoo.status = 2, 0
        slow.odoo.failure = httpx.ReadTimeout
        with caplog.at_level(logging.ERROR, logger="voiceml_relay"):
            assert await refused(slow) == 503
        assert fields(caplog, "verify_unavailable") == [{"company_id": 1, "status": 0}]
        assert slow.odoo.down == 1, "a request that ran out of time is not repeated"
        await idle(slow.relay)


async def test_stream_error_event_after_a_partial_reply(rig: Rig) -> None:
    failure = 'data: {"error": {"message": "overloaded", "code": 529}}'
    rig.model.script = [{"deltas": ["let ", "me"], "tail": [failure]}]
    ws = await opened(rig)
    await prompt(ws, "Help")
    frames = await frames_until(ws, "end")
    assert tokens(frames) == [("let ", False), (" ", True), (SORRY, True)], (
        "the apology is a message of its own"
    )
    await closed(ws)
    finish = await settled(rig.odoo)
    assert finish["outcome"] == "error"
    assert finish["transcript"] == "Caller: Help\nAgent: let "


async def test_stream_without_an_ending(rig: Rig) -> None:
    hello = json.dumps({"choices": [{"delta": {"content": "Hello"}}]})
    rig.model.script = [
        f"data: {hello}",  # no blank line, no [DONE]
        f"data: {hello}\n\ndata: [DONE]",
        {"deltas": ["Hi ", "there"], "done": False},
    ]
    ws = await opened(rig)
    for expected in ([("Hello", True)], [("Hello", True)]):
        await prompt(ws, "Hello")
        assert tokens(await reply(ws)) == expected
    await ws.close()
    await settled(rig.odoo)
    ws = await opened(rig)
    await prompt(ws, "Hello")
    assert tokens(await reply(ws)) == [("Hi ", False), ("there", True)]
    await ws.close()


async def test_unreadable_deltas_are_model_errors(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    number = 'data: {"choices": [{"delta": {"content": 5}}]}'
    keyed = {"index": "0", "id": "call_1", "function": {"name": "find_contact"}}
    for step in ({"raw": [number]}, {"tool_calls": [keyed]}):
        rig.odoo.calls.clear()
        rig.model.script = [step]
        ws = await opened(rig)
        await prompt(ws, "one")
        with caplog.at_level(logging.ERROR, logger="voiceml_relay"):
            frames = await frames_until(ws, "end")
        assert tokens(frames) == [(SORRY, True)]
        await closed(ws)
        assert (await settled(rig.odoo))["outcome"] == "error"
    assert len(fields(caplog, "model_error")) == 2


async def test_tool_call_shapes(rig: Rig) -> None:
    def part(name: str, arguments: str, **more: Any) -> dict[str, Any]:
        return {"function": {"name": name, "arguments": arguments}, **more}

    rig.model.script = [
        # no index: a new id starts a new call; a null index is no index
        {
            "tool_calls": [
                part("find_contact", "{}", id="a"),
                part("transfer", '{"value"', id="b", index=None),
                part("", ": 7}", id="b"),
            ]
        },
        # the name repeated with every part, and no id at all
        {
            "tool_calls": [
                part("find_contact", "", index=0),
                part("find_contact", "{}", index=0),
            ]
        },
        text("Done."),
    ]
    ws = await opened(rig)
    await prompt(ws, "Help")
    assert tokens(await reply(ws)) == [("Done.", True)]
    await ws.close()
    await settled(rig.odoo)
    ran = [
        (call["name"], call["args"]) for call in rig.odoo.named("voiceml_relay_tool")
    ]
    assert ran == [
        ("find_contact", {}),
        ("transfer", {"value": 7}),
        ("find_contact", {}),
    ]
    answers = [
        message["tool_call_id"]
        for message in rig.model.streams()[-1]
        if message["role"] == "tool"
    ]
    assert answers == ["a", "b", "call_relay_0"], "an answer always names its call"
    assert rig.model.streams()[-1][-2]["tool_calls"][0]["id"] == "call_relay_0"


async def test_tool_calls_per_reply_are_capped(rig: Rig) -> None:
    many = [
        {"index": number, "id": f"call_{number}", "function": {"name": "find_contact"}}
        for number in range(MAX_CALLS + 2)
    ]
    rig.model.script = [{"tool_calls": many}, text("Done.")]
    ws = await opened(rig)
    await prompt(ws, "Help")
    assert tokens(await reply(ws)) == [("Done.", True)]
    await ws.close()
    await settled(rig.odoo)
    assert len(rig.odoo.named("voiceml_relay_tool")) == MAX_CALLS
    second = rig.model.streams()[1]
    assert len(second[2]["tool_calls"]) == MAX_CALLS + 1
    answers = [message for message in second if message["role"] == "tool"]
    assert [answer["tool_call_id"] for answer in answers] == [
        f"call_{number}" for number in range(MAX_CALLS + 1)
    ], "every call kept in the history is answered"
    assert json.loads(answers[-1]["content"]) == {
        "error": f"2 tool calls were not run: at most {MAX_CALLS} per reply"
    }


async def test_tools_after_the_last_round_are_not_run(rig: Rig) -> None:
    rig.model.script = [tool("find_contact", {}) for _ in range(ROUNDS + 1)]
    ws = await opened(rig)
    await prompt(ws, "Keep looking")
    frames = await frames_until(ws, "end")
    assert tokens(frames) == [(SORRY, True)], "never silence"
    await closed(ws)
    assert (await settled(rig.odoo))["outcome"] == "error"
    assert len(rig.odoo.named("voiceml_relay_tool")) == ROUNDS
    assert len(rig.model.streams()) == ROUNDS + 1


async def test_interrupt_of_the_previous_reply_spares_the_next(rig: Rig) -> None:
    rig.model.script = [text("First reply here."), text("Second.")]
    ws = await opened(rig)
    await prompt(ws, "one")
    await reply(ws)
    rig.model.latency = 0.2
    await prompt(ws, "two")
    await asyncio.sleep(0.05)  # the new turn has not said a word yet
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": "First"})
    assert tokens(await reply(ws)) == [("Second.", True)]
    await ws.close()
    finish = await settled(rig.odoo)
    assert "(caller interrupted after: First)" in finish["transcript"]
    assert finish["transcript"].endswith("Agent: Second.")


async def test_a_turn_cannot_outlive_the_call(rig: Rig) -> None:
    rig.odoo.started["agent"]["max_duration"] = 0.5
    rig.model.pace = 0.2
    rig.model.script = [text(*(f"word{number} " for number in range(10)))]
    ws = await opened(rig)
    started = time.monotonic()
    await prompt(ws, "Tell me everything")
    frames = await frames_until(ws, "end")
    assert time.monotonic() - started < 1.5, "the stream was not waited for"
    spoken = tokens(frames)
    assert spoken[0] == ("word0 ", False) and spoken[-1] == (" ", True)
    assert frames[-1] == {"type": "end", "handoffData": HANGUP}
    finish = await settled(rig.odoo)
    assert finish["outcome"] == "max_duration"
    assert finish["transcript"].startswith("Caller: Tell me everything\nAgent: word0 ")


async def test_a_turn_is_bounded(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr("voiceml_relay.session.TURN_SECONDS", 0.1)
    rig.model.latency = 1.0
    rig.model.script = [text("too late")]
    ws = await opened(rig)
    await prompt(ws, "Hello")
    with caplog.at_level(logging.ERROR, logger="voiceml_relay"):
        frames = await frames_until(ws, "end")
    assert tokens(frames) == [(SORRY, True)]
    assert (await settled(rig.odoo))["outcome"] == "error"
    assert fields(caplog, "model_error")[0]["error"] == "turn took too long"


async def test_only_whole_events_are_queued(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    for event in (
        {"type": "prompt", "voicePrompt": "Hel", "last": False},
        {"type": "future", "x": 1},
    ):
        session._received(event)
    assert session.events.empty()
    press = {"type": "dtmf", "digit": "1"}
    with caplog.at_level(logging.WARNING, logger="voiceml_relay"):
        for _ in range(QUEUE + 3):
            session._received(press)
    assert session.events.qsize() == QUEUE, "the queue is bounded"
    assert (
        fields(caplog, "event_dropped")
        == [{"call_sid": "", "company_id": 1, "type": "dtmf"}] * 3
    )
    # a flooded session still takes its turns in order, and still ends
    rig.model.latency = 0.2
    rig.model.script = [text("a"), text("b")]
    ws = await opened(rig)
    await prompt(ws, "one")
    for _ in range(QUEUE + 10):
        await say(ws, press)
    frames = await frames_until(ws, "end")
    assert tokens(frames) == [("a", True), ("b", True)]
    assert (await settled(rig.odoo))["outcome"] == "max_turns"


async def test_a_defect_still_ends_the_call(
    rig: Rig, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_schema(*args: Any, **kwargs: Any) -> Any:
        raise TypeError("'int' object is not iterable")

    monkeypatch.setattr("voiceml_relay.session.jsonschema.validate", broken_schema)
    rig.model.script = [tool("find_contact", {})]
    ws = await opened(rig)
    await prompt(ws, "secret words")
    with caplog.at_level(logging.INFO, logger="voiceml_relay"):
        frames = await frames_until(ws, "end")
        finish = await settled(rig.odoo)
    assert tokens(frames) == [(SORRY, True)]
    assert frames[-1] == {"type": "end", "handoffData": HANGUP}
    assert finish["outcome"] == "error"
    failed = fields(caplog, "session_failed")
    assert [entry["error"] for entry in failed] == ["TypeError"]
    assert "secret words" not in caplog.text and "Traceback" not in caplog.text


async def test_hangup_and_bad_frames_during_a_tool(rig: Rig) -> None:
    rig.odoo.slow = 0.3
    rig.model.script = [tool("find_contact", {}), text("never spoken")]
    ws = await opened(rig)
    await prompt(ws, "Look me up")
    await asyncio.sleep(0.05)  # the tool call is in flight
    for _ in range(10):
        await ws.send("garbage")
    with pytest.raises(ConnectionClosed) as caught:
        await asyncio.wait_for(ws.recv(), 3)
    assert caught.value.rcvd and caught.value.rcvd.code == 1000, "a clean close"
    finish = await settled(rig.odoo)
    assert finish["outcome"] == "error", "the relay refused what the provider sent"
    assert finish["transcript"] == "Caller: Look me up\nAgent: used find_contact"
    await idle(rig.relay)


async def test_a_cut_reply_keeps_what_was_sent(rig: Rig) -> None:
    rig.model.pace = 0.1
    rig.model.script = [text("Hi ", "there", " again"), text("Sure."), text("a", "b")]
    ws = await opened(rig)
    await prompt(ws, "Hello")
    await asyncio.wait_for(ws.recv(), 3)
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": ""})
    assert tokens(await reply(ws)) == [(" ", True)]
    await prompt(ws, "Go on")
    assert tokens(await reply(ws)) == [("Sure.", True)]
    assert rig.model.streams()[1][2] == {"role": "assistant", "content": "Hi "}
    await ws.close()
    finish = await settled(rig.odoo)
    assert finish["transcript"].split("\n")[1] == "Agent: Hi "
    rig.odoo.calls.clear()
    ws = await opened(rig)
    await prompt(ws, "Hello")
    await asyncio.wait_for(ws.recv(), 3)
    await ws.close()  # a hangup in the middle of the reply
    finish = await settled(rig.odoo)
    assert finish["transcript"] == "Caller: Hello\nAgent: a"


async def test_unusable_model_address(rig: Rig) -> None:
    rig.odoo.started["llm"]["base_url"] = "https://llm.example.com:port/v1"
    ws = await opened(rig)
    await prompt(ws, "Hello")
    frames = await frames_until(ws, "end")
    assert tokens(frames) == [(SORRY, True)]
    finish = await settled(rig.odoo)
    assert (finish["outcome"], finish["summary"]) == ("error", "")
    assert finish["transcript"] == "Caller: Hello", "the transcript is still delivered"
    model = LLM(1.0, "https://llm.example.com:port/v1", "m", "k")
    try:
        assert await model.summarize([{"role": "user", "content": "Hello"}]) == ""
    finally:
        await model.aclose()


async def test_refusal_reaches_the_model(rig: Rig) -> None:
    rig.odoo.refusing = {"find_contact"}
    rig.odoo.refusal = "The callback due date is in the past. " + "x" * 300
    rig.model.script = [tool("find_contact", {}), text("Ok.")] * 2
    ws = await opened(rig)
    await prompt(ws, "Help")
    assert tokens(await reply(ws)) == [("Ok.", True)]
    rig.odoo.down, rig.odoo.status = 1, 500  # a fault, not a refusal
    await prompt(ws, "Again")
    assert tokens(await reply(ws)) == [("Ok.", True)]
    await ws.close()
    await settled(rig.odoo)
    refused_, faulted = (
        json.loads(message["content"])["error"]
        for message in rig.model.streams()[-1]
        if message["role"] == "tool"
    )
    assert refused_.startswith(
        "the tool could not be run: The callback due date is in the past. xxx"
    )
    assert len(refused_) == len("the tool could not be run: ") + 200
    assert faulted == "the tool could not be run", "a server fault is not quoted"


async def test_provider_messages_are_not_logged(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    ws = await opened(rig)
    quoted = "Invalid message received, code: 64107, my card number is"
    with caplog.at_level(logging.INFO, logger="voiceml_relay"):
        await say(ws, {"type": "error", "description": quoted})
        await say(ws, {"type": "info", "name": "my card number", "description": 5})
        await say(ws, {"type": "info", "name": "tokensPlayed", "value": "my card"})
        await asyncio.sleep(0.05)
    await ws.close()
    assert "card" not in caplog.text
    shared = {"call_sid": CALL_SID, "company_id": 1}
    assert fields(caplog, "error") == [
        {**shared, "name": "", "code": "64107", "length": len(quoted)}
    ]
    assert fields(caplog, "info") == [
        {**shared, "name": "", "code": "", "length": 1},
        {**shared, "name": "tokensPlayed", "code": "", "length": 0},
    ]


def test_jsonschema_matches_the_connector() -> None:
    root = pathlib.Path(__file__).resolve().parents[2]
    source = root / "voiceml_connector" / "tools" / "jsonschema.py"
    if not source.exists():
        pytest.skip("the connector is not beside the relay in this checkout")
    known = [
        ast.literal_eval(node.value)
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.Assign)
        and [getattr(target, "id", "") for target in node.targets] == ["_KNOWN"]
    ]
    assert known == [jsonschema.KNOWN], "both sides accept the same keywords"


async def test_health_check_follows_the_bind(rig: Rig) -> None:
    dockerfile = pathlib.Path(__file__).resolve().parents[1] / "Dockerfile"
    lines = dockerfile.read_text().splitlines()
    assert "USER relay" in lines, "the image does not run as root"
    found = re.fullmatch(r'\s*CMD python -c "(.+)"', lines[-2])
    assert found and "HEALTHCHECK" in lines[-3]
    for bind, status in ((rig.base, 0), ("127.0.0.1:1", 1)):
        check = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            found[1],
            env={"RELAY_BIND": bind},
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert await check.wait() == status


def session_of(payload: dict[str, Any]) -> str:
    """The id of the session that sent ``payload`` to Odoo."""
    assert list(payload["context"]) == ["voiceml_relay_session"]
    return cast(str, payload["context"]["voiceml_relay_session"])


async def test_every_request_names_its_session(rig: Rig) -> None:
    ids = []
    for _ in range(2):
        rig.odoo.calls.clear()
        rig.model.script = [tool("find_contact", {}), text("You are Caller Co.")]
        ws = await opened(rig)
        await prompt(ws, "Who am I?")
        await reply(ws)
        await ws.close()
        await settled(rig.odoo)
        sent = {
            method: [session_of(payload) for payload in rig.odoo.named(method)]
            for method in (
                "voiceml_relay_start",
                "voiceml_relay_tool",
                "voiceml_relay_finish",
            )
        }
        assert [len(named) for named in sent.values()] == [1, 1, 1]
        (one,) = {name for named in sent.values() for name in named}
        assert re.fullmatch(r"[0-9a-f]{32}", one), "one id for the whole session"
        assert "context" not in rig.odoo.named("voiceml_relay_verify")[0], (
            "a handshake is not a session yet"
        )
        ids.append(one)
        await idle(rig.relay)
    assert ids[0] != ids[1], "each socket is a session of its own"


async def test_a_refused_start_closes_cleanly(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    """Another session holds the call: no word, no tool, no result, a normal close.

    A close other than 1000 would invite the provider to connect once more, and
    the goodbye is for the provider's action URL to say.
    """
    rig.odoo.held = True
    ws = await connect(rig)
    with caplog.at_level(logging.WARNING, logger="voiceml_relay"):
        await say(ws, {"type": "setup", "callSid": CALL_SID})
        with pytest.raises(ConnectionClosed) as caught:
            await asyncio.wait_for(ws.recv(), 3)
    assert caught.value.rcvd and caught.value.rcvd.code == 1000
    (refusal,) = [record for record in caplog.records if record.msg == "start_refused"]
    assert vars(refusal)["fields"]["status"] == 422
    await idle(rig.relay)
    assert [method for method, _ in rig.odoo.calls] == [
        "voiceml_relay_verify",
        "voiceml_relay_start",
    ], "a session that never held the call delivers nothing"
    assert not rig.model.requests


async def test_start_timeout_releases_a_possible_lease(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("voiceml_relay.session.SETUP_SECONDS", 0.02)
    rig.odoo.slow, rig.odoo.slow_on = 0.2, "voiceml_relay_start"
    ws = await connect(rig)
    await say(
        ws,
        {
            "type": "setup",
            "callSid": CALL_SID,
            "sessionId": PROVIDER_SESSION,
            "connectionType": "initial",
        },
    )
    await closed(ws)
    finish = await settled(rig.odoo)
    assert finish["outcome"] == "disconnected"
    assert finish["transcript"] == ""
    assert finish["context"][PROVIDER_SESSION_KEY] == PROVIDER_SESSION


async def test_a_start_lost_in_transit_releases_the_lease(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Odoo granted the start, its answer was lost: the lease is given back."""
    original = rig.odoo.respond

    def granted_then_lost(request: httpx.Request) -> httpx.Response:
        response = original(request)
        if request.url.path.endswith("/voiceml_relay_start"):
            raise httpx.ReadTimeout("lost", request=request)
        return response

    monkeypatch.setattr(rig.odoo, "respond", granted_then_lost)
    ws = await connect(rig)
    await say(
        ws,
        {
            "type": "setup",
            "callSid": CALL_SID,
            "sessionId": PROVIDER_SESSION,
            "connectionType": "initial",
        },
    )
    await closed(ws)
    finish = await settled(rig.odoo)
    assert finish["outcome"] == "disconnected"
    assert finish["context"][PROVIDER_SESSION_KEY] == PROVIDER_SESSION


async def test_abandoned_reconnect_keeps_the_checkpoint(rig: Rig) -> None:
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    session.call_sid = CALL_SID
    session.provider_session_id = PROVIDER_SESSION
    session.connection_type = "reconnect"
    session.reconnect_attempt = 1
    session.transcript = ["Caller: one"]
    session.summary = "Previous summary"
    session._abandon_setup(CALL_SID)
    await session.finish()
    (finish,) = rig.odoo.named("voiceml_relay_finish")
    assert finish["outcome"] == "disconnected"
    assert finish["transcript"] == "Caller: one"
    assert finish["context"][CONNECTION_TYPE_KEY] == "initial"
    assert not rig.odoo.named("voiceml_relay_state"), "no empty checkpoint"


async def test_going_away_is_not_a_completed_call(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    rig.model.script = [text("Hello")]
    ws = await opened(rig)
    await prompt(ws, "Are you there?")
    await reply(ws)
    with caplog.at_level(logging.WARNING, logger="voiceml_relay"):
        await ws.close(1001)  # the provider's endpoint is going away
        finish = await settled(rig.odoo)
    assert finish["outcome"] == "disconnected"
    assert finish["transcript"] == "Caller: Are you there?\nAgent: Hello"
    (lost,) = [record for record in caplog.records if record.msg == "socket_closed"]
    assert vars(lost)["fields"]["code"] == 1001
    rig.odoo.calls.clear()
    ws = await opened(rig)
    ws.transport.abort()  # no close frame at all
    assert (await settled(rig.odoo))["outcome"] == "disconnected"


async def test_a_connector_without_leases_is_told_error(rig: Rig) -> None:
    rig.odoo.leases = False  # it does not confirm the session, nor know its outcome
    ws = await opened(rig)
    await ws.close(1001)
    finish = await settled(rig.odoo)
    assert finish["outcome"] == "error"
    assert session_of(finish), "the id is sent all the same: such a connector skips it"
    rig.odoo.calls.clear()
    ws = await opened(rig)
    await ws.close()
    assert (await settled(rig.odoo))["outcome"] == "completed"


async def test_a_stopping_relay_reports_its_calls_disconnected(rig: Rig) -> None:
    rig.model.script = [text("Hello")]
    ws = await opened(rig)
    await prompt(ws, "Are you there?")
    await reply(ws)
    rig.server.close()
    with pytest.raises(ConnectionClosed) as caught:
        await asyncio.wait_for(ws.recv(), 3)
    assert caught.value.rcvd and caught.value.rcvd.code == 1001
    await asyncio.wait_for(rig.server.wait_closed(), 3)
    (finish,) = rig.odoo.named("voiceml_relay_finish")
    assert finish["outcome"] == "disconnected"
    assert finish["transcript"] == "Caller: Are you there?\nAgent: Hello"


@pytest.mark.parametrize(
    ("received", "sent", "received_first", "before", "after"),
    [
        (1000, 1000, True, "completed", "completed"),  # a hangup, or after ``end``
        (1001, 1001, True, "completed", "disconnected"),
        (1011, 1011, True, "completed", "disconnected"),
        (None, None, None, "completed", "disconnected"),  # the connection dropped
        (1001, 1001, False, "completed", "disconnected"),  # this relay is stopping
        (1000, 1001, False, "completed", "disconnected"),  # and is answered 1000
        (None, 1001, None, "completed", "disconnected"),  # or not at all
        (None, 1011, None, "completed", "disconnected"),  # no pong from the peer
        (None, 1009, None, "completed", "error"),  # a frame over the limit
        (1002, 1002, False, "completed", "error"),
        (1001, 1001, True, "transfer", "transfer"),  # the session had ended itself
        (None, None, None, "max_duration", "max_duration"),
    ],
)
def test_what_a_close_says_about_the_call(
    rig: Rig,
    received: int | None,
    sent: int | None,
    received_first: bool | None,
    before: str,
    after: str,
) -> None:
    session = Session(rig.config, rig.client, cast(ServerConnection, object()), 1)
    session.outcome = before
    frames = [None if code is None else Close(code, "") for code in (received, sent)]
    session._closed(ConnectionClosedError(frames[0], frames[1], received_first))
    assert session.outcome == after


async def test_interrupt_while_the_first_piece_is_held(rig: Rig) -> None:
    """The model said one piece and paused: the relay still holds that piece back.

    The interrupt is for the reply in the making. It is cancelled, not a token of
    it is sent, and the reply before it is left as it was.
    """
    rig.odoo.started["agent"]["max_turns"] = 3
    rig.model.script = [
        text("First reply here."),
        text("Hello ", "there"),
        text("Third."),
    ]
    ws = await opened(rig)
    await prompt(ws, "one")
    await reply(ws)
    rig.model.pace = 0.3
    await prompt(ws, "two")
    await asyncio.sleep(0.45)  # "Hello " has arrived; "there" is 0.15 s away
    await say(ws, {"type": "interrupt", "utteranceUntilInterrupt": "First"})
    rig.model.pace = 0.0
    await prompt(ws, "three")
    assert tokens(await reply(ws)) == [("Third.", True)], (
        "nothing of the cut reply was sent"
    )
    await ws.close()
    finish = await settled(rig.odoo)
    assert finish["transcript"].split("\n") == [
        "Caller: one",
        "Agent: First reply here.",
        "Caller: two",
        "Caller: three",
        "Agent: Third.",
    ]
    third = rig.model.streams()[2]
    assert [(message["role"], message["content"]) for message in third[1:]] == [
        ("user", "one"),
        ("assistant", "First reply here."),
        ("user", "two"),
        ("user", "three"),
    ]
