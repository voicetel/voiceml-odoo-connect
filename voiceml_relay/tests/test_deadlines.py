"""Wall-clock limits and cancellation with real WebSockets and fake upstreams."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import signal
import time
from collections.abc import AsyncIterator

import httpx
import pytest
from test_relay import (
    CALL_SID,
    KEY,
    PROFILES,
    FakeLLM,
    FakeOdoo,
    Rig,
    closed,
    connect,
    opened,
    port_of,
    prompt,
    refused,
    reply,
    say,
    stack,
    text,
)
from voiceml_relay.config import Config
from voiceml_relay.odoo import Odoo
from voiceml_relay.server import Relay
from websockets.asyncio.server import Server

from voiceml_relay import __main__ as entrypoint
from voiceml_relay import odoo, session

PROFILE = PROFILES["voiceml"]
CONFIG = Config(
    "127.0.0.1:0", "https://odoo.example.com", "test", KEY, 1, 2.0, 4096, 300.0
)


class Drip(httpx.AsyncByteStream):
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()
        self.chunks = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.started.set()
        try:
            while True:
                self.chunks += 1
                yield b" "
                await asyncio.sleep(0.01)
        finally:
            self.stopped.set()


@pytest.mark.parametrize("disconnect", [False, True])
async def test_setup_deadline_or_disconnect(
    monkeypatch: pytest.MonkeyPatch, disconnect: bool
) -> None:
    drip = Drip()
    original = FakeOdoo.__call__

    async def respond(fake: FakeOdoo, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/voiceml_relay_start"):
            return httpx.Response(200, stream=drip)
        return await original(fake, request)

    monkeypatch.setattr(FakeOdoo, "__call__", respond)
    monkeypatch.setattr(session, "SETUP_SECONDS", 30.0 if disconnect else 0.07)
    async with stack(CONFIG, PROFILE) as rig:
        ws = await connect(rig)
        async with ws:
            await say(ws, {"type": "setup", "callSid": CALL_SID})
            await asyncio.wait_for(drip.started.wait(), 2)
            if disconnect:
                await ws.close()
            await asyncio.wait_for(drip.stopped.wait(), 2)
            await closed(ws)
        rig.server.close()
        await asyncio.wait_for(rig.server.wait_closed(), 2)
        assert rig.relay.live == 0 and not rig.relay.pending
        if not disconnect:
            assert drip.chunks >= 2


async def test_slow_summary_releases_live_slot_and_delivers_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drip = Drip()
    original = FakeLLM.__call__

    async def respond(fake: FakeLLM, request: httpx.Request) -> httpx.Response:
        if not json.loads(request.content)["stream"]:
            return httpx.Response(200, stream=drip)
        return await original(fake, request)

    monkeypatch.setattr(FakeLLM, "__call__", respond)
    monkeypatch.setattr(session, "SUMMARY_SECONDS", 0.25)
    async with stack(CONFIG, PROFILE) as rig:
        rig.model.script = [text("Hello")]
        ws = await opened(rig)
        async with ws:
            await prompt(ws, "Please send a transcript")
            await reply(ws)
            assert await refused(rig) == 503
        await asyncio.wait_for(drip.started.wait(), 2)
        assert (rig.relay.live, rig.relay.finalizing) == (0, 1)
        async with await connect(rig):
            assert await refused(rig) == 503
        rig.server.close()
        await asyncio.wait_for(rig.server.wait_closed(), 2)
        assert drip.chunks >= 2 and drip.stopped.is_set()
        assert rig.relay.finalizing == 0
        (finished,) = rig.odoo.named("voiceml_relay_finish")
        assert "Please send a transcript" in finished["transcript"]
        assert finished["summary"] == ""


@pytest.mark.parametrize("network_timeout", [20.0, 300.0])
async def test_delivery_deadline_includes_retries(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    network_timeout: float,
) -> None:
    original = FakeOdoo.__call__
    attempts = 0
    stopped = asyncio.Event()

    async def respond(fake: FakeOdoo, request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if not request.url.path.endswith("/voiceml_relay_finish"):
            return await original(fake, request)
        attempts += 1
        if attempts <= 2:
            raise httpx.ReadTimeout("first attempts timed out")
        try:
            await asyncio.Future[None]()
        finally:
            stopped.set()
        raise AssertionError("hanging request completed")

    caplog.set_level("INFO", logger="voiceml_relay")
    monkeypatch.setattr(FakeOdoo, "__call__", respond)
    monkeypatch.setattr(odoo, "PAUSE", 0.005)
    monkeypatch.setattr(session, "FINISH_SECONDS", 0.12)
    config = dataclasses.replace(CONFIG, timeout=network_timeout)
    async with stack(config, PROFILE) as rig:
        async with await opened(rig):
            pass
        await asyncio.wait_for(stopped.wait(), 2)
        rig.server.close()
        await asyncio.wait_for(rig.server.wait_closed(), 2)
    assert attempts == 3
    (failed,) = [record for record in caplog.records if record.msg == "finish_failed"]
    assert vars(failed)["fields"]["reason"] == "deadline"
    (finished,) = [
        record for record in caplog.records if record.msg == "session_finished"
    ]
    assert vars(finished)["fields"]["outcome"] == "completed"


@pytest.mark.skipif(os.name != "posix", reason="POSIX signal handling")
def test_sigterm_cancels_setup_and_drains_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup, summary = Drip(), Drip()
    fake_odoo, fake_model = FakeOdoo(PROFILE), FakeLLM()
    fake_model.script = [text("Hello")]
    starts = 0
    driver: asyncio.Task[None] | None = None
    running: Relay | None = None

    async def odoo_response(request: httpx.Request) -> httpx.Response:
        nonlocal starts
        if request.url.path.endswith("/voiceml_relay_start"):
            starts += 1
            if starts == 2:
                return httpx.Response(200, stream=setup)
        return await fake_odoo(request)

    async def model_response(request: httpx.Request) -> httpx.Response:
        if not json.loads(request.content)["stream"]:
            return httpx.Response(200, stream=summary)
        return await fake_model(request)

    async def signal_during_call(rig: Rig) -> None:
        try:
            live = await opened(rig)
            async with live:
                await prompt(live, "hello")
                await reply(live)
                starting = await connect(rig)
                async with starting:
                    await say(starting, {"type": "setup", "callSid": CALL_SID})
                    await asyncio.wait_for(setup.started.wait(), 2)
                    os.kill(os.getpid(), signal.SIGTERM)
                    await closed(starting)
                    await closed(live)
        finally:
            if not setup.started.is_set():
                os.kill(os.getpid(), signal.SIGTERM)

    class RelayWithUpstreams(Relay):
        async def serve(self) -> Server:
            nonlocal driver, running
            running = self
            self.llm_transport = httpx.MockTransport(model_response)
            server = await super().serve()
            base = f"127.0.0.1:{await port_of(server)}"
            fake_odoo.url = f"wss://{base}/ws/1"
            rig = Rig(
                fake_odoo,
                fake_model,
                self.odoo,
                self,
                server,
                self.config,
                base,
                PROFILE,
            )
            driver = asyncio.create_task(signal_during_call(rig))
            return server

    config = dataclasses.replace(CONFIG, max_sessions=2)
    monkeypatch.setattr(entrypoint, "load", lambda: config)
    monkeypatch.setattr(entrypoint, "setup_logging", lambda: None)
    monkeypatch.setattr(
        entrypoint,
        "Odoo",
        lambda config: Odoo(config, httpx.MockTransport(odoo_response)),
    )
    monkeypatch.setattr(entrypoint, "Relay", RelayWithUpstreams)
    monkeypatch.setattr(entrypoint, "SHUTDOWN_SECONDS", 3.0)
    monkeypatch.setattr(session, "SUMMARY_SECONDS", 0.07)
    monkeypatch.setattr(session, "SETUP_SECONDS", 30.0)
    started = time.monotonic()
    assert entrypoint.main() == 0
    assert time.monotonic() - started < entrypoint.SHUTDOWN_SECONDS
    assert driver is not None and running is not None
    driver.result()
    assert setup.stopped.is_set() and summary.stopped.is_set()
    assert not (
        running.live or running.pending or running.finalizing or running.watchers
    )
    finished = fake_odoo.named("voiceml_relay_finish")
    assert len(finished) == 2
    drained = next(item for item in finished if "hello" in item["transcript"])
    assert drained["summary"] == ""
    released = next(item for item in finished if not item["transcript"])
    assert released["summary"] == "" and released["outcome"] == "error"
