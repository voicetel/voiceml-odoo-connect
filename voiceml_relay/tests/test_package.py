import asyncio
import logging
import os
import signal
from typing import Any

import pytest
from voiceml_relay.__main__ import main

import voiceml_relay

ENV = {
    "RELAY_BIND": "0.0.0.0:8765",
    "RELAY_ODOO_URL": "http://odoo:8069",
    "RELAY_ODOO_API_KEY": "k",
}


def test_version() -> None:
    assert voiceml_relay.__version__ == "0.1.0"


def test_main_serves_until_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    class Server:
        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *args: Any) -> None:
            seen.append("closed")

    class FakeRelay:
        def __init__(self, config: Any, odoo: Any) -> None:
            seen.append(config.odoo_url)

        async def serve(self) -> Any:
            # twice: a second signal while stopping must not raise
            for delay in (0.01, 0.02):
                asyncio.get_running_loop().call_later(
                    delay, os.kill, os.getpid(), signal.SIGTERM
                )
            return Server()

    monkeypatch.setattr("voiceml_relay.__main__.Relay", FakeRelay)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    logger = logging.getLogger("voiceml_relay")
    try:
        assert main() == 0
    finally:
        logger.handlers.clear()
    assert seen == ["http://odoo:8069", "closed"], (
        "SIGTERM leaves the server block, which closes every session cleanly"
    )


def test_main_needs_configuration(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("RELAY_ODOO_API_KEY", raising=False)
    assert main() == 2
    assert "RELAY_ODOO_API_KEY" in capsys.readouterr().err


def test_main_rejects_a_malformed_odoo_url(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("RELAY_ODOO_URL", "http://odoo:bad")
    assert main() == 2
    assert "RELAY_ODOO_URL" in capsys.readouterr().err
