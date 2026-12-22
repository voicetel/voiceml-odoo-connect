"""Health probe target selection and the relay's constant-cost ``/health``."""

import asyncio
import re
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from voiceml_relay.config import Config, load
from voiceml_relay.odoo import Odoo
from voiceml_relay.server import Relay
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from voiceml_relay import handshake_limits, health


def config(bind: str) -> Config:
    return load(
        {
            "RELAY_BIND": bind,
            "RELAY_ODOO_URL": "http://odoo:8069",
            "RELAY_ODOO_API_KEY": "k",
        }
    )


def free_port(host: str) -> int:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        with socket.socket(family) as sock:
            sock.bind((host, 0))
            return int(sock.getsockname()[1])
    except OSError:
        pytest.skip(f"this machine has no {host}")


@pytest.mark.parametrize(
    ("bind", "expected"),
    [
        ("0.0.0.0:8765", ("127.0.0.1", 8765)),
        ("[::]:9000", ("::1", 9000)),
        ("[0:0:0:0:0:0:0:0]:9000", ("::1", 9000)),
        ("127.0.0.1:8765", ("127.0.0.1", 8765)),
        ("[::1]:8765", ("::1", 8765)),
        ("10.1.2.3:8765", ("10.1.2.3", 8765)),
        ("[2001:db8::7]:8765", ("2001:db8::7", 8765)),
        ("relay:8765", ("relay", 8765)),
        ("", ("127.0.0.1", 8765)),
    ],
)
def test_target(bind: str, expected: tuple[str, int]) -> None:
    assert health.target({"RELAY_BIND": bind}) == expected


def test_unset_bind_is_the_default_of_the_relay() -> None:
    environ = {"RELAY_ODOO_URL": "http://odoo:8069", "RELAY_ODOO_API_KEY": "k"}
    assert load(environ).bind == health.DEFAULT_BIND
    assert health.target({}) == ("127.0.0.1", 8765)


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "::", "127.0.0.1", "::1", "127.0.0.2", "localhost"]
)
async def test_probe_follows_the_relay(
    host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = free_port("127.0.0.1" if host == "localhost" else host)
    bind = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    monkeypatch.setenv("RELAY_BIND", bind)
    # a proxy for the relay's own requests has no part in the probe
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    settings = config(bind)
    odoo = Odoo(settings)
    try:
        async with await Relay(settings, odoo).serve():
            assert await asyncio.to_thread(health.main) == 0
        assert await asyncio.to_thread(health.main) == 1, "nothing listens any more"
    finally:
        await odoo.aclose()


async def test_only_the_bound_address_is_probed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A relay on another address of the machine does not pass for this one."""
    port = free_port("127.0.0.2")
    settings = config(f"127.0.0.2:{port}")
    monkeypatch.setenv("RELAY_BIND", f"127.0.0.1:{port}")
    odoo = Odoo(settings)
    try:
        async with await Relay(settings, odoo).serve():
            assert await asyncio.to_thread(health.main) == 1
    finally:
        await odoo.aclose()
    assert "voiceml-relay health: " in capsys.readouterr().err


@pytest.fixture
def failing_server() -> Iterator[int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(503)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            """Quiet."""

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    thread.join()
    server.server_close()


def test_another_status_is_unhealthy(
    failing_server: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("RELAY_BIND", f"127.0.0.1:{failing_server}")
    assert health.main() == 1
    assert "status 503" in capsys.readouterr().err


def test_unreadable_bind_is_unhealthy(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RELAY_BIND", "::1:8765")
    assert health.main() == 1
    assert "RELAY_BIND must be" in capsys.readouterr().err


def test_the_image_waits_longer_than_the_probe() -> None:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    check = re.search(r"^HEALTHCHECK .*--timeout=(\d+)s", dockerfile, re.M)
    assert check and health.TIMEOUT < int(check[1])


SIGNATURE = "c2lnbmF0dXJlLW9mLXR3ZW50eSE="


async def raw_http(port: int, request: str) -> tuple[int, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(request.encode("ascii"))
        await writer.drain()
        data = await asyncio.wait_for(reader.read(), 5)
    finally:
        writer.close()
        await writer.wait_closed()
    head, separator, body = data.partition(b"\r\n\r\n")
    assert separator, data
    return int(head.split(b" ", 2)[1]), body


async def test_health_is_cheap_and_independent_of_handshake_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Liveness stays available and allocates nothing, even under call load."""
    odoo_requests: list[httpx.Request] = []

    def refuse_odoo(request: httpx.Request) -> httpx.Response:
        odoo_requests.append(request)
        return httpx.Response(500)

    handled = 0

    async def spy_handle(connection: object) -> None:
        nonlocal handled
        handled += 1

    settings = Config("127.0.0.1:0", "http://odoo:8069", "", "k", 2, 30.0, 4096)
    odoo = Odoo(settings, httpx.MockTransport(refuse_odoo))
    relay = Relay(settings, odoo)
    monkeypatch.setattr(relay, "handle", spy_handle)
    try:
        async with await relay.serve():
            server = relay.server
            assert server is not None
            port = cast(tuple[Any, ...], server.sockets[0].getsockname())[1]
            base = f"http://127.0.0.1:{port}"
            tokens_before = {
                source: bucket.tokens
                for source, bucket in relay.handshakes.sources.items()
            }
            total_before = relay.handshakes.total.tokens

            async with httpx.AsyncClient(
                limits=httpx.Limits(max_connections=64)
            ) as client:
                burst = await asyncio.wait_for(
                    asyncio.gather(*(client.get(f"{base}/health") for _ in range(200))),
                    timeout=10,
                )
                for answer in burst:
                    assert (answer.status_code, answer.content) == (200, b"ok\n")

            # Plain HTTP without upgrade headers works, and upgrade headers
            # never turn /health into a WebSocket session.
            plain = "GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n"
            assert await raw_http(port, plain) == (200, b"ok\n")
            upgrade = (
                "GET /health HTTP/1.1\r\n"
                "Host: relay.example.com\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            assert await raw_http(port, upgrade) == (200, b"ok\n")
            assert await raw_http(
                port, "GET /health/ HTTP/1.1\r\nHost: relay.example.com\r\n\r\n"
            ) == (404, b"")

            assert handled == 0 and not odoo_requests
            assert (relay.live, relay.finalizing) == (0, 0)
            assert not relay.pending and not relay.watchers
            assert relay.handshakes.pending == 0
            assert not relay.handshakes.pending_by_source
            assert {
                source: bucket.tokens
                for source, bucket in relay.handshakes.sources.items()
            } == tokens_before
            assert relay.handshakes.total.tokens == total_before

            # With handshake tokens genuinely exhausted, /ws/ is refused with
            # 429 while /health still answers 200.
            monkeypatch.setattr(handshake_limits, "SOURCE_BURST", 1)
            monkeypatch.setattr(handshake_limits, "GLOBAL_BURST", 1)
            monkeypatch.setattr(handshake_limits, "SOURCE_RATE", 0.0)
            monkeypatch.setattr(handshake_limits, "GLOBAL_RATE", 0.0)
            assert relay.handshakes.acquire("127.0.0.1") == 200
            relay.handshakes.release("127.0.0.1")
            with pytest.raises(InvalidStatus) as caught:
                await connect(
                    f"ws://127.0.0.1:{port}/ws/1",
                    additional_headers={"X-Twilio-Signature": SIGNATURE},
                )
            assert caught.value.response.status_code == 429
            async with httpx.AsyncClient() as client:
                during = await client.get(f"{base}/health")
            assert (during.status_code, during.content) == (200, b"ok\n")
            assert relay.handshakes.pending == 0
            assert handled == 0 and not odoo_requests
    finally:
        await odoo.aclose()
