"""Limits on model output: SSE events, content, tool calls and cleanup."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest
import websockets.asyncio.client
from voiceml_relay.config import Config
from voiceml_relay.llm import (
    LLM,
    MAX_CONTENT_BYTES,
    MAX_CONTENT_CHARS,
    MAX_SSE_EVENT_BYTES,
    MAX_SSE_EVENT_LINES,
    MAX_SUMMARY_BYTES,
    MAX_TOOL_ARGUMENT_BYTES,
    MAX_TOOL_ARGUMENTS_BYTES,
    MAX_TOOL_CALLS,
    LLMError,
)
from voiceml_relay.odoo import Odoo
from voiceml_relay.server import Relay

CALL_SID = "CA" + "0" * 32
SIGNATURE = "c2lnbmF0dXJlLW9mLXR3ZW50eSE="


def transport(*chunks: bytes | str) -> httpx.MockTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            for chunk in chunks:
                yield chunk.encode() if isinstance(chunk, str) else chunk

        return httpx.Response(200, content=body())

    return httpx.MockTransport(handler)


async def events(*chunks: bytes | str) -> list[tuple[str, Any]]:
    llm = LLM(2.0, "https://llm.example.com/v1", "m", "k", transport(*chunks))
    try:
        return [event async for event in llm.stream([], [])]
    finally:
        await llm.aclose()


async def failure(*chunks: bytes | str) -> str:
    with pytest.raises(LLMError) as caught:
        await events(*chunks)
    return str(caught.value)


def delta(content: str) -> str:
    body = json.dumps(
        {"choices": [{"delta": {"content": content}}]}, ensure_ascii=False
    )
    return f"data: {body}\n\n"


def part(
    index: int | None = 0,
    name: str = "",
    arguments: str = "",
    ident: str | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "index": index,
        "function": {"name": name, "arguments": arguments},
    }
    if ident is not None:
        data["id"] = ident
    return data


def call_events(*parts: dict[str, Any]) -> str:
    return "".join(
        "data: " + json.dumps({"choices": [{"delta": {"tool_calls": [item]}}]}) + "\n\n"
        for item in parts
    )


async def test_valid_multiline_boundary_event_and_many_lines() -> None:
    payload = '{"choices": [{"delta": {"content": "ok"}}]}'
    line = "data: " + payload
    line += " " * (MAX_SSE_EVENT_BYTES - 1 - len(line))
    assert len(line) + 1 == MAX_SSE_EVENT_BYTES
    got = await events(line + "\n\n", "data: [DONE]\n\n")
    assert got == [("delta", "ok"), ("reply", {"content": "ok", "tool_calls": []})]

    lines = ["data: " + payload] + ["data:"] * (MAX_SSE_EVENT_LINES - 1)
    too_many = lines + ["data:"]
    assert len(lines) == MAX_SSE_EVENT_LINES
    got = await events("\n".join(lines) + "\n\n", "data: [DONE]\n\n")
    assert got[-1] == ("reply", {"content": "ok", "tool_calls": []})
    assert await failure("\n".join(too_many) + "\n\n") == (
        "model SSE event is too large"
    )


async def test_oversized_event() -> None:
    assert await failure("data: " + "x" * MAX_SSE_EVENT_BYTES + "\n\n") == (
        "model SSE event is too large"
    )
    payload = '{"choices": [{"delta": {"content": "ok"}}]}'
    line = "data: " + payload
    line += " " * (MAX_SSE_EVENT_BYTES - len(line))
    assert len(line) + 1 == MAX_SSE_EVENT_BYTES + 1
    assert await failure(line + "\n\n") == "model SSE event is too large"


async def test_content_boundaries() -> None:
    got = await events(
        delta("a" * (MAX_CONTENT_CHARS // 2)),
        delta("a" * (MAX_CONTENT_CHARS // 2)),
    )
    assert got[-1][1]["content"] == "a" * MAX_CONTENT_CHARS
    assert await failure(
        delta("a" * (MAX_CONTENT_CHARS // 2)),
        delta("a" * (MAX_CONTENT_CHARS // 2 + 1)),
    ) == ("model reply content is too large")

    emoji = "😀"
    quarter = MAX_CONTENT_BYTES // 16
    got = await events(
        delta(emoji * quarter),
        delta(emoji * quarter),
        delta(emoji * quarter),
        delta(emoji * quarter),
    )
    assert got[-1][1]["content"] == emoji * (MAX_CONTENT_BYTES // 4)
    assert await failure(
        delta(emoji * quarter),
        delta(emoji * quarter),
        delta(emoji * quarter),
        delta(emoji * (quarter + 1)),
    ) == ("model reply content is too large")


async def test_tool_boundaries() -> None:
    exact = call_events(
        *[
            part(index=i, name="find_contact", arguments="{}", ident=f"c{i}")
            for i in range(MAX_TOOL_CALLS)
        ]
    )
    got = await events(exact)
    made = got[-1][1]["tool_calls"]
    assert len(made) == MAX_TOOL_CALLS
    assert made[-1]["id"] == f"c{MAX_TOOL_CALLS - 1}"
    over = exact + call_events(
        part(index=MAX_TOOL_CALLS, name="find_contact", arguments="{}", ident="over")
    )
    assert await failure(over) == "model reply has too many tool calls"


async def test_boolean_tool_index_is_rejected() -> None:
    for index in (True, False):
        bad = part(index=index, name="find_contact", arguments="{}", ident="c")
        assert await failure(call_events(bad)) == "unreadable model stream"


async def test_tool_argument_fragments_and_total() -> None:
    chunks = [part(index=0, name="find_contact", ident="c")]
    chunks[0]["function"]["arguments"] = ""
    pieces = MAX_TOOL_ARGUMENT_BYTES // 64
    chunks += [part(index=0, arguments="a" * 64) for _ in range(pieces)]
    got = await events(call_events(*chunks))
    assert len(got[-1][1]["tool_calls"][0]["function"]["arguments"]) == (
        MAX_TOOL_ARGUMENT_BYTES
    )
    chunks.append(part(index=0, arguments="a"))
    assert await failure(call_events(*chunks)) == (
        "model tool call arguments are too large"
    )

    four = [
        part(
            index=i,
            name="find_contact",
            arguments="a" * MAX_TOOL_ARGUMENT_BYTES,
            ident=f"c{i}",
        )
        for i in range(4)
    ]
    assert MAX_TOOL_ARGUMENT_BYTES * 4 == MAX_TOOL_ARGUMENTS_BYTES
    got = await events(call_events(*four))
    assert len(got[-1][1]["tool_calls"]) == 4
    over = call_events(
        *four, part(index=4, name="find_contact", arguments="a", ident="c4")
    )
    assert await failure(over) == "model tool call arguments are too large"


async def test_summary_is_bounded() -> None:
    raw = b'{"choices":[{"message":{"content":"' + b"x" * MAX_SUMMARY_BYTES + b'"}}]}'

    async def handler(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            yield raw[:1000]
            yield raw[1000:]

        return httpx.Response(200, content=body())

    llm = LLM(2.0, "https://llm.example.com/v1", "m", "k", httpx.MockTransport(handler))
    try:
        assert await llm.summarize([{"role": "user", "content": "hi"}]) == ""
    finally:
        await llm.aclose()


async def test_overflow_closes_socket_and_releases_slot() -> None:
    config = Config(
        "127.0.0.1:0",
        "https://odoo.example.com",
        "test",
        "relay-key",
        2,
        0.5,
        4096,
        2.0,
    )
    calls: list[str] = []

    async def odoo_request(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        calls.append(method)
        if method == "voiceml_relay_verify":
            return httpx.Response(200, json=True)
        if method == "voiceml_relay_start":
            return httpx.Response(
                200,
                json={
                    "agent": {
                        "prompt": "Prompt",
                        "greeting": "Greeting",
                        "language": "en-US",
                        "max_turns": 2,
                        "max_duration": 60,
                    },
                    "context": {},
                    "tools": [],
                    "llm": {
                        "base_url": "https://llm.example.com/v1",
                        "model": "model",
                        "key": "model-key",
                    },
                    "profile": {},
                },
            )
        return httpx.Response(200, json=True)

    async def model_request(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not body.get("stream"):
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "Summary"}}]}
            )

        async def stream() -> AsyncIterator[bytes]:
            first = json.dumps(
                {"choices": [{"delta": {"content": "a" * MAX_CONTENT_CHARS}}]}
            )
            yield f"data: {first}\n\n".encode()
            yield b'data: {"choices": [{"delta": {"content": "b"}}]}\n\n'
            yield b"data: [DONE]\n\n"

        return httpx.Response(200, content=stream())

    odoo = Odoo(config, httpx.MockTransport(odoo_request))
    relay = Relay(config, odoo, httpx.MockTransport(model_request))
    server = await relay.serve()
    port = cast(tuple[Any, ...], server.sockets[0].getsockname())[1]
    try:
        async with websockets.asyncio.client.connect(
            f"ws://127.0.0.1:{port}/ws/1",
            additional_headers={"X-Twilio-Signature": SIGNATURE},
        ) as ws:
            await ws.send(json.dumps({"type": "setup", "callSid": CALL_SID}))
            await asyncio.sleep(0.02)
            await ws.send(
                json.dumps({"type": "prompt", "voicePrompt": "hello", "last": True})
            )
            while True:
                frame = json.loads(await asyncio.wait_for(ws.recv(), 3))
                if frame.get("type") == "end":
                    break
        for _ in range(300):
            if not relay.live and not relay.pending and not relay.watchers:
                break
            await asyncio.sleep(0.01)
        assert (relay.live, len(relay.pending), len(relay.watchers)) == (0, 0, 0)
        assert calls[-1] == "voiceml_relay_finish"
    finally:
        server.close()
        await server.wait_closed()
        await odoo.aclose()
