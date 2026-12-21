"""Admission limits for signature verification, before a call slot is reserved."""

from __future__ import annotations

import logging
from collections import Counter, OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from http import HTTPStatus
from ipaddress import ip_address
from time import monotonic
from typing import Any

from .config import log

MAX_SOURCES = 4096
SOURCE_BURST = 12
SOURCE_RATE = 8.0
GLOBAL_BURST = 64
GLOBAL_RATE = 40.0
REPORT_INTERVAL = 30.0


@dataclass
class Bucket:
    tokens: float
    updated: float

    def take(self, now: float, burst: int, rate: float) -> bool:
        self.tokens = min(burst, self.tokens + (now - self.updated) * rate)
        self.updated = now
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


def source_address(remote: Any, headers: Any, trusted_proxy: str) -> str:
    """The address used for per-source limits.

    Only a single ``X-Real-IP`` header from the configured proxy transport
    peer is trusted; anything else falls back to the transport peer.
    """
    peer = ""
    if isinstance(remote, tuple) and remote:
        raw_peer = str(remote[0])
        try:
            peer = str(ip_address(raw_peer))
        except ValueError:
            peer = raw_peer
    if trusted_proxy and peer == trusted_proxy:
        values: Iterable[str] = headers.get_all("X-Real-IP") if headers else []
        values = list(values)
        if len(values) == 1:
            try:
                return str(ip_address(values[0].strip()))
            except ValueError:
                pass
    return peer


class HandshakeLimits:
    def __init__(self, max_sessions: int) -> None:
        self.max_pending = max(4, min(32, max_sessions * 2))
        # A provider's node, or a proxy, is one source that starts many calls at
        # once. Nobody retries a refused one: a source may fill half of the pool,
        # and always leaves the other half to the rest.
        self.max_per_source = self.max_pending // 2
        self.pending = 0
        self.pending_by_source: Counter[str] = Counter()
        self.sources: OrderedDict[str, Bucket] = OrderedDict()
        self.total = Bucket(GLOBAL_BURST, monotonic())
        self.refused = 0
        self.last_report = float("-inf")

    def acquire(self, source: str) -> HTTPStatus:
        now = monotonic()
        if (
            self.pending >= self.max_pending
            or self.pending_by_source[source] >= self.max_per_source
        ):
            self._report(now)
            return HTTPStatus.SERVICE_UNAVAILABLE
        bucket = self.sources.pop(source, None)
        if bucket is None:
            if len(self.sources) >= MAX_SOURCES:
                self.sources.popitem(last=False)
            bucket = Bucket(SOURCE_BURST, now)
        self.sources[source] = bucket
        if not bucket.take(now, SOURCE_BURST, SOURCE_RATE) or not self.total.take(
            now, GLOBAL_BURST, GLOBAL_RATE
        ):
            self._report(now)
            return HTTPStatus.TOO_MANY_REQUESTS
        self.pending += 1
        self.pending_by_source[source] += 1
        return HTTPStatus.OK

    def release(self, source: str) -> None:
        self.pending -= 1
        self.pending_by_source[source] -= 1
        if not self.pending_by_source[source]:
            del self.pending_by_source[source]

    def _report(self, now: float) -> None:
        self.refused += 1
        if now - self.last_report >= REPORT_INTERVAL:
            log("handshake_throttled", logging.WARNING, requests=self.refused)
            self.last_report = now
            self.refused = 0
