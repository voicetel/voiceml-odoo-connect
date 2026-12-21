"""The health probe follows the bind address the relay listens on."""

import asyncio
import re
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from voiceml_relay.config import Config, load
from voiceml_relay.odoo import Odoo
from voiceml_relay.server import Relay

from voiceml_relay import health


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


def test_image_runs_the_probe() -> None:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    check = re.search(
        r"^HEALTHCHECK .*--timeout=(\d+)s.*\\\n\s+CMD (.+)$", dockerfile, re.M
    )
    assert check
    assert check[2] == '["python", "-m", "voiceml_relay.health"]'
    assert health.TIMEOUT < int(check[1])
