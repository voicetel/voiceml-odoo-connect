"""The WebSocket endpoint ConversationRelay connects to, and its health check."""

from __future__ import annotations

import logging
import re
from http import HTTPStatus

import httpx
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.http11 import Request, Response

from .config import Config, log
from .odoo import Odoo, OdooError
from .session import Session

PATH = re.compile(r"^/ws/([1-9][0-9]{0,8})$")
SIGNATURE = re.compile(r"^[A-Za-z0-9+/]{27}=$")  # Base64 of an HMAC-SHA1


def company_of(path: str) -> int | None:
    """The company id of ``/ws/<id>``, or None for any other path."""
    found = PATH.fullmatch(path.split("?", 1)[0])
    return int(found[1]) if found else None


class Relay:
    """Checks each handshake before the upgrade, caps sessions, runs them."""

    def __init__(
        self,
        config: Config,
        odoo: Odoo,
        llm_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config, self.odoo, self.llm_transport = config, odoo, llm_transport
        self.live = 0  # sessions being served, for the cap
        self.server: Server | None = None

    async def process_request(
        self, connection: ServerConnection, request: Request
    ) -> Response | None:
        """Refuse everything but a signed ``/ws/<company>`` under the session cap."""
        path = request.path
        if path == "/health":
            return connection.respond(HTTPStatus.OK, "ok\n")
        company_id = company_of(path)
        if company_id is None:
            return connection.respond(HTTPStatus.NOT_FOUND, "")
        if self.live >= self.config.max_sessions:
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "")
        url = f"wss://{request.headers.get('Host', '')}{path}"
        signature = request.headers.get("X-Twilio-Signature", "")
        if not SIGNATURE.fullmatch(signature):  # not worth a request to Odoo
            return connection.respond(HTTPStatus.FORBIDDEN, "")
        try:
            trusted = bool(
                await self.odoo.call(
                    "voiceml_relay_verify",
                    {"company_id": company_id, "url": url, "signature": signature},
                )
            )
        except OdooError as exc:
            log(
                "verify_unavailable",
                logging.ERROR,
                company_id=company_id,
                status=exc.status,
            )
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "")
        if not trusted:
            log("handshake_refused", logging.WARNING, company_id=company_id)
            return connection.respond(HTTPStatus.FORBIDDEN, "")
        return None

    async def handle(self, connection: ServerConnection) -> None:
        request = connection.request
        company_id = company_of(request.path) if request else None
        if company_id is None:
            return  # the handshake was refused for anything but /ws/<id>
        self.live += 1
        try:
            await Session(
                self.config, self.odoo, connection, company_id, self.llm_transport
            ).run()
        finally:
            self.live -= 1

    async def serve(self) -> Server:
        """Listen on the configured address; the caller closes the server."""
        host, _, port = self.config.bind.rpartition(":")
        self.server = await serve(
            self.handle,
            host,
            int(port),
            process_request=self.process_request,
            max_size=self.config.max_frame_bytes,
        )
        return self.server
