"""Odoo's JSON-2 API: the five voiceml.call methods the relay may call."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from .config import Config, log

MODEL = "voiceml.call"
ATTEMPTS = 4
PAUSE = 0.5  # seconds before the first retry; doubles each time


class OdooError(Exception):
    """Odoo refused, or could not serve, a relay method."""

    def __init__(
        self,
        method: str,
        status: int,
        message: str,
        retryable: bool = False,
        timed_out: bool = False,
    ) -> None:
        super().__init__(f"{method}: HTTP {status} {message[:200]}")
        self.method = method
        self.status = status  # 0 when no answer was received
        self.message = message
        self.retryable = retryable
        self.timed_out = timed_out


class Odoo:
    """One bearer-keyed client for the /json/2 route of Odoo's rpc module."""

    def __init__(
        self, config: Config, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._config = config
        self._http = httpx.AsyncClient(timeout=config.timeout, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def call(
        self, method: str, payload: dict[str, Any], retry: bool = False
    ) -> Any:
        """Call ``voiceml.call.<method>``; ``retry`` repeats transient failures."""
        attempts = ATTEMPTS if retry else 1
        attempt = 0
        while True:
            try:
                return await self._once(method, payload)
            except OdooError as exc:
                attempt += 1
                if not exc.retryable or attempt >= attempts:
                    raise
                log(
                    "odoo_retry",
                    logging.WARNING,
                    method=method,
                    status=exc.status,
                    attempt=attempt,
                )
                await asyncio.sleep(PAUSE * 2 ** (attempt - 1))

    async def _once(self, method: str, payload: dict[str, Any]) -> Any:
        headers = {"Authorization": f"Bearer {self._config.odoo_key}"}
        if self._config.odoo_db:
            headers["X-odoo-database"] = self._config.odoo_db
        try:
            response = await self._http.post(
                f"{self._config.odoo_url}/json/2/{MODEL}/{method}",
                json=payload,
                headers=headers,
            )
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            # a URL checked at load time still cannot be told at request time
            raise OdooError(
                method,
                0,
                type(exc).__name__,
                retryable=True,
                timed_out=isinstance(exc, httpx.TimeoutException),
            ) from exc
        try:
            body = response.json()
        except ValueError as exc:
            if response.status_code == 200:
                raise OdooError(method, 200, "not JSON") from exc
            body = None
        if response.status_code == 200:
            return body
        # a JSON-2 error body carries the exception's own words as "message"
        message = str(body.get("message") or "") if isinstance(body, dict) else ""
        retryable = response.status_code in (408, 429) or response.status_code >= 500
        raise OdooError(method, response.status_code, message, retryable)
