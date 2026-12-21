"""Check relay admission in a local server with a stub verification service."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from http import HTTPStatus

import httpx
import pytest
from test_relay import KEY, PROFILES, SIGNATURE, FakeOdoo, Rig, idle, stack
from voiceml_relay.config import Config, ConfigError, load
from voiceml_relay.handshake_limits import HandshakeLimits, source_address
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from voiceml_relay import handshake_limits, server

CONFIG = Config("127.0.0.1:0", "https://odoo.example.com", "test", KEY, 1, 3.0, 4096)
UNVERIFIED = "c2lnbmF0dXJlLW9mLXR3ZW50eEE="


class HeaderValues:
    def __init__(self, values: list[str] | None = None) -> None:
        self.values = values or []

    def get_all(self, name: str) -> list[str]:
        return self.values if name == "X-Real-IP" else []


def test_source_address_trusts_only_the_configured_proxy() -> None:
    assert (
        source_address(("127.0.0.1", 5000), HeaderValues(["203.0.113.7"]), "127.0.0.1")
        == "203.0.113.7"
    )
    assert (
        source_address(("::1", 5000), HeaderValues(["2001:0db8::1"]), "::1")
        == "2001:db8::1"
    )
    for headers in (
        HeaderValues(),
        HeaderValues(["203.0.113.7", "203.0.113.8"]),
        HeaderValues(["not-an-address"]),
        HeaderValues(["203.0.113.7, 203.0.113.8"]),
    ):
        assert source_address(("127.0.0.1", 5000), headers, "127.0.0.1") == "127.0.0.1"
    assert (
        source_address(("127.0.0.2", 5000), HeaderValues(["203.0.113.7"]), "127.0.0.1")
        == "127.0.0.2"
    )
    assert (
        source_address(("127.0.0.1", 5000), HeaderValues(["203.0.113.7"]), "")
        == "127.0.0.1"
    )


async def open_socket(
    rig: Rig, peer: str, valid: bool, headers: dict[str, str] | None = None
) -> ClientConnection:
    return await connect(
        f"ws://{rig.base}/ws/1",
        additional_headers={
            "X-Twilio-Signature": SIGNATURE if valid else UNVERIFIED,
            **(headers or {}),
        },
        local_addr=(peer, 0),
    )


def test_trusted_proxy_config() -> None:
    base = {
        "RELAY_ODOO_URL": "https://odoo.example.com",
        "RELAY_ODOO_API_KEY": "key",
    }
    assert load(base).trusted_proxy == ""
    assert (
        load({**base, "RELAY_TRUSTED_PROXY": "127.0.0.1"}).trusted_proxy == "127.0.0.1"
    )
    assert (
        load({**base, "RELAY_TRUSTED_PROXY": "2001:0db8::1"}).trusted_proxy
        == "2001:db8::1"
    )
    for value in ("localhost", "1.2.3.4/32", "[::1]", "1.2.3.999", " 127.0.0.1"):
        with pytest.raises(ConfigError, match="RELAY_TRUSTED_PROXY"):
            load({**base, "RELAY_TRUSTED_PROXY": value})


async def rejected(rig: Rig, peer: str, valid: bool = False) -> int:
    with pytest.raises(InvalidStatus) as caught:
        await open_socket(rig, peer, valid)
    return caught.value.response.status_code


async def test_verifications_expire_without_occupying_the_call_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = FakeOdoo.__call__
    joined = asyncio.Event()
    started = finished = 0

    async def respond(fake: FakeOdoo, request: httpx.Request) -> httpx.Response:
        nonlocal started, finished
        if request.url.path.endswith("/voiceml_relay_verify") and (
            json.loads(request.content)["signature"] == UNVERIFIED
        ):
            started += 1
            if started == 2:
                joined.set()
            try:
                await asyncio.Future[None]()
            finally:
                finished += 1
            raise AssertionError("stub verification unexpectedly completed")
        return await original(fake, request)

    monkeypatch.setattr(FakeOdoo, "__call__", respond)
    monkeypatch.setattr(server, "MAX_VERIFY_SECONDS", 0.5)
    async with stack(CONFIG, PROFILES["voiceml"]) as rig:
        first = asyncio.create_task(rejected(rig, "127.0.0.1"))
        second = asyncio.create_task(rejected(rig, "127.0.0.1"))
        await asyncio.wait_for(joined.wait(), 2)
        assert rig.relay.handshakes.pending == 2 and not rig.relay.pending
        assert await rejected(rig, "127.0.0.1") == 503
        assert started == 2, "work beyond the per-source allowance stays local"

        live = await open_socket(rig, "127.0.0.2", valid=True)
        async with live:
            assert rig.relay.live == 1
            first_status, second_status = await asyncio.wait_for(
                asyncio.gather(first, second), 2
            )
            assert first_status == second_status == 503
            assert finished == 2 and rig.relay.handshakes.pending == 0
        await idle(rig.relay)
        # A retry from the previously busy source is admitted once capacity frees.
        retry = await open_socket(rig, "127.0.0.1", valid=True)
        await retry.close()


async def test_trusted_proxy_real_ip_selects_the_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(handshake_limits, "SOURCE_BURST", 1)
    monkeypatch.setattr(handshake_limits, "SOURCE_RATE", 0.001)
    monkeypatch.setattr(handshake_limits, "GLOBAL_BURST", 100)
    proxied = dataclasses.replace(CONFIG, max_sessions=2, trusted_proxy="127.0.0.1")
    async with stack(proxied, PROFILES["voiceml"]) as rig:
        first = await open_socket(rig, "127.0.0.1", True, {"X-Real-IP": "203.0.113.7"})
        async with first:
            with pytest.raises(InvalidStatus) as caught:
                await open_socket(rig, "127.0.0.1", True, {"X-Real-IP": "203.0.113.7"})
            assert caught.value.response.status_code == 429
            second = await open_socket(
                rig, "127.0.0.1", True, {"X-Real-IP": "203.0.113.8"}
            )
            async with second:
                assert rig.relay.live == 2
                assert len(rig.relay.handshakes.sources) == 2


async def test_untrusted_real_ip_header_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(handshake_limits, "SOURCE_BURST", 1)
    monkeypatch.setattr(handshake_limits, "SOURCE_RATE", 0.001)
    monkeypatch.setattr(handshake_limits, "GLOBAL_BURST", 100)
    plain = Config("127.0.0.1:0", "https://odoo.example.com", "test", KEY, 2, 3.0, 4096)
    async with stack(plain, PROFILES["voiceml"]) as rig:
        first = await open_socket(rig, "127.0.0.1", True, {"X-Real-IP": "203.0.113.7"})
        async with first:
            with pytest.raises(InvalidStatus) as caught:
                await open_socket(rig, "127.0.0.1", True, {"X-Real-IP": "203.0.113.8"})
            assert caught.value.response.status_code == 429
            assert list(rig.relay.handshakes.sources) == ["127.0.0.1"]


async def test_concurrent_verified_upgrades_recheck_call_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = FakeOdoo.__call__
    both_verifying = asyncio.Event()
    started = 0

    async def respond(fake: FakeOdoo, request: httpx.Request) -> httpx.Response:
        nonlocal started
        if request.url.path.endswith("/voiceml_relay_verify"):
            started += 1
            if started == 2:
                both_verifying.set()
            await asyncio.wait_for(both_verifying.wait(), 2)
        return await original(fake, request)

    monkeypatch.setattr(FakeOdoo, "__call__", respond)
    async with stack(CONFIG, PROFILES["voiceml"]) as rig:
        results = await asyncio.gather(
            open_socket(rig, "127.0.0.1", valid=True),
            open_socket(rig, "127.0.0.2", valid=True),
            return_exceptions=True,
        )
        (live,) = [item for item in results if isinstance(item, ClientConnection)]
        (rejected_upgrade,) = [
            item for item in results if isinstance(item, InvalidStatus)
        ]
        async with live:
            assert rejected_upgrade.response.status_code == 503
            assert rig.relay.live == 1 and rig.relay.handshakes.pending == 0


def test_rate_and_address_state_stay_bounded(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    clock = 0.0
    monkeypatch.setattr(handshake_limits, "monotonic", lambda: clock)
    monkeypatch.setattr(handshake_limits, "GLOBAL_BURST", 4)
    monkeypatch.setattr(handshake_limits, "SOURCE_BURST", 2)
    monkeypatch.setattr(handshake_limits, "MAX_SOURCES", 3)
    limits = HandshakeLimits(max_sessions=100)

    def request(peer: str) -> HTTPStatus:
        status = limits.acquire(peer)
        if status == HTTPStatus.OK:
            limits.release(peer)
        return status

    for _ in range(2):
        assert request("first") == 200
    for _ in range(8):
        assert request("first") == 429
    assert request("second") == 200
    assert request("third") == 200
    assert request("fourth") == 429
    assert len(limits.sources) == 3
    assert len([r for r in caplog.records if r.msg == "handshake_throttled"]) == 1
    clock += 1
    assert request("fourth") == 200
    assert not limits.pending and not limits.pending_by_source


async def test_a_burst_of_calls_from_one_source_is_served(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider's node, or a proxy, is one source and starts calls together."""
    original = FakeOdoo.__call__
    burst = handshake_limits.SOURCE_BURST
    all_verifying = asyncio.Event()
    started = 0

    async def respond(fake: FakeOdoo, request: httpx.Request) -> httpx.Response:
        nonlocal started
        if request.url.path.endswith("/voiceml_relay_verify"):
            started += 1
            if started == burst:
                all_verifying.set()
            await asyncio.wait_for(all_verifying.wait(), 2)
        return await original(fake, request)

    monkeypatch.setattr(FakeOdoo, "__call__", respond)
    default = dataclasses.replace(CONFIG, max_sessions=100)
    async with stack(default, PROFILES["voiceml"]) as rig:
        calls = await asyncio.gather(
            *(open_socket(rig, "127.0.0.1", valid=True) for _ in range(burst))
        )
        assert rig.relay.live + len(rig.relay.pending) == burst
        await asyncio.gather(*(call.close() for call in calls))


@pytest.mark.parametrize(
    ("max_sessions", "share"), [(1, 2), (2, 2), (8, 8), (16, 16), (100, 16)]
)
def test_one_source_leaves_half_of_the_pool(
    max_sessions: int, share: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(handshake_limits, "SOURCE_BURST", 100)
    monkeypatch.setattr(handshake_limits, "GLOBAL_BURST", 100)
    limits = HandshakeLimits(max_sessions)
    for source in ("first", "second"):
        assert [limits.acquire(source) for _ in range(share)] == [HTTPStatus.OK] * share
        assert limits.acquire(source) == HTTPStatus.SERVICE_UNAVAILABLE
    assert limits.pending == limits.max_pending
    limits.release("first")
    assert limits.acquire("first") == HTTPStatus.OK
