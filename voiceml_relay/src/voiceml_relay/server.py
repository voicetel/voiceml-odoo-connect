"""The WebSocket endpoint ConversationRelay connects to, and its health check.

Trust assumptions for handshake verification:
- The reverse proxy terminates TLS and routes only the expected public relay
  host to this service, preserving the client's ``Host`` header and path
  unchanged. The relay rebuilds ``wss://<Host><path>`` and sends it to Odoo for
  signature verification; the Host header is validated strictly as one
  ``host[:port]`` authority so it cannot smuggle userinfo, delimiters or
  whitespace into that URL, but the relay keeps no domain allowlist of its own.
- Odoo, not the relay, binds a company to its Relay URL:
  ``voiceml_relay_verify`` compares the URL character for character with
  ``<company.voiceml_relay_url>/ws/<company id>`` before checking
  ``X-Twilio-Signature`` with the company's API key (which never leaves Odoo).
  Company Relay URLs are managed in Odoo and can change without a relay restart;
  a different Host only produces a URL Odoo refuses.
- The relay listens in plain HTTP/WebSocket on ``RELAY_BIND``. Operators must
  expose only the TLS proxy to untrusted networks and restrict direct access to
  the relay port to the proxy and health checkers. Admission limits in
  ``handshake_limits`` bound Odoo verification work from any peer that can
  still connect directly.

``GET /health`` liveness trust assumption:
- ``/health`` is a constant-cost liveness probe (a fixed 3-byte body, no Odoo or
  model requests, no session or handshake-limit state, never a WebSocket
  upgrade). It is deliberately outside ``handshake_limits``: rate-limiting it
  there would let WebSocket handshake floods starve Docker or load-balancer
  probes, and a separate per-source limiter would add per-IP memory state that
  spoofed sources could grow. Tight limits would also fail container probes
  that share a NAT or proxy address.
- Volumetric connection or HTTP floods are therefore bounded at the TLS proxy,
  load balancer or firewall, which sees the traffic before Python handles a
  request. Operators who do not want to answer liveness checks on the public
  address should restrict ``/health`` at that proxy to health-check sources.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
from http import HTTPStatus

import httpx
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.http11 import Request, Response

from .config import Config, log, split_bind
from .handshake_limits import HandshakeLimits, source_address
from .odoo import Odoo, OdooError
from .session import Session, SessionRegistry

PATH = re.compile(r"^/ws/([1-9][0-9]{0,8})$")
# Odoo's per-call secret for the call's handshake, the one query a path may have
QUERY = re.compile(r"^t=([0-9a-f]{64})$")
SIGNATURE = re.compile(r"^[A-Za-z0-9+/]{27}=$")  # Base64 of an HMAC-SHA1
IPV6_CHARS = re.compile(r"[0-9A-Fa-f:.]+")
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?", re.IGNORECASE)
HOST_PORT = re.compile(r"[0-9]{1,5}")
MAX_HOST_NAME = 253
MAX_HOST_AUTHORITY = MAX_HOST_NAME + 6  # longest DNS name plus ":65535"
MAX_OPEN_SECONDS = 25.0
MAX_VERIFY_SECONDS = 20.0


def company_of(path: str) -> int | None:
    """The company id of ``/ws/<id>`` or ``/ws/<id>?t=<binding>``, else None."""
    bare, _, query = path.partition("?")
    found = PATH.fullmatch(bare)
    if not found or (query and not QUERY.fullmatch(query)) or path.endswith("?"):
        return None
    return int(found[1])


def binding_of(path: str) -> str:
    """The call's secret in a ``/ws/<id>?t=<binding>`` path, or ``""``."""
    found = QUERY.fullmatch(path.partition("?")[2])
    return found[1] if found else ""


def _is_port(port: str) -> bool:
    return bool(HOST_PORT.fullmatch(port)) and 1 <= int(port) <= 65535


def _is_host_name(name: str) -> bool:
    bare = name.removesuffix(".")
    labels = bare.split(".")
    return (
        bool(bare)
        and len(bare) <= MAX_HOST_NAME
        and all(HOST_LABEL.fullmatch(label) for label in labels)
        # a numeric last label would make it an ambiguous IPv4 address
        and not labels[-1].isdigit()
    )


def valid_host(value: str) -> bool:
    """One ``host`` or ``host:port`` authority, with nothing a URL reads in two ways.

    Refuses userinfo (``@``), path/query/fragment delimiters, backslashes,
    percent-encoding, commas, whitespace, control or non-ASCII characters,
    unbracketed IPv6, malformed labels and ports outside 1..65535.
    """
    if (
        not value
        or len(value) > MAX_HOST_AUTHORITY
        or any(not 33 <= ord(char) <= 126 for char in value)
    ):
        return False
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return False
        address, rest = value[1:end], value[end + 1 :]
        if not IPV6_CHARS.fullmatch(address):
            return False
        try:
            ipaddress.IPv6Address(address)
        except ValueError:
            return False
        return not rest or (rest.startswith(":") and _is_port(rest[1:]))
    host, colon, port = value.partition(":")
    if colon and not _is_port(port):
        return False
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return _is_host_name(host)
    return True


class Relay:
    """Checks each handshake before the upgrade, caps sessions, runs them."""

    def __init__(
        self,
        config: Config,
        odoo: Odoo,
        llm_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config, self.odoo, self.llm_transport = config, odoo, llm_transport
        self.sessions = SessionRegistry()
        self.live = 0  # sessions being served, for the cap
        self.finalizing = 0
        self.handshakes = HandshakeLimits(config.max_sessions)
        # verified handshakes holding a call slot until the upgrade completes
        self.pending: set[ServerConnection] = set()
        self.watchers: set[asyncio.Task[None]] = set()
        self.server: Server | None = None

    async def process_request(
        self, connection: ServerConnection, request: Request
    ) -> Response | None:
        """Answer ``/health`` cheaply; else require a signed ``/ws/<company>``."""
        path = request.path
        if path == "/health":
            # Constant work, no stored state, no handshake tokens spent: keep
            # liveness independent of call load; the proxy bounds floods.
            return connection.respond(HTTPStatus.OK, "ok\n")
        company_id = company_of(path)
        if company_id is None:
            return connection.respond(HTTPStatus.NOT_FOUND, "")
        if not self._has_call_capacity():
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "")
        hosts = request.headers.get_all("Host")
        signatures = request.headers.get_all("X-Twilio-Signature")
        if (  # not worth a limit token or a request to Odoo
            len(hosts) != 1
            or not valid_host(hosts[0])
            or len(signatures) != 1
            or not SIGNATURE.fullmatch(signatures[0])
        ):
            return connection.respond(HTTPStatus.FORBIDDEN, "")
        source = source_address(
            connection.remote_address, request.headers, self.config.trusted_proxy
        )
        status = self.handshakes.acquire(source)
        if status != HTTPStatus.OK:
            return connection.respond(status, "")
        try:
            status = await self._verify_until_closed(
                connection, company_id, f"wss://{hosts[0]}{path}", signatures[0]
            )
        finally:
            self.handshakes.release(source)
        if status != HTTPStatus.OK:
            return connection.respond(status, "")
        if not self._has_call_capacity():
            return connection.respond(HTTPStatus.SERVICE_UNAVAILABLE, "")
        self._reserve(connection)
        return None

    def _has_call_capacity(self) -> bool:
        active = self.live + len(self.pending)
        return (
            active < self.config.max_sessions
            and active + self.finalizing < 2 * self.config.max_sessions
        )

    async def _verify_until_closed(
        self, connection: ServerConnection, company_id: int, url: str, signature: str
    ) -> HTTPStatus:
        verification = asyncio.create_task(self._verify(company_id, url, signature))
        closed = asyncio.create_task(connection.wait_closed())
        try:
            done, _ = await asyncio.wait(
                {verification, closed},
                timeout=min(self.config.timeout + 2, MAX_VERIFY_SECONDS),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if closed in done:
                return HTTPStatus.SERVICE_UNAVAILABLE
            if verification in done:
                return verification.result()
            log("verify_unavailable", logging.ERROR, company_id=company_id, status=0)
            return HTTPStatus.SERVICE_UNAVAILABLE
        finally:
            verification.cancel()
            closed.cancel()
            await asyncio.gather(verification, closed, return_exceptions=True)

    def _reserve(self, connection: ServerConnection) -> None:
        """Hold a slot for the handshake; it is freed if no session follows."""

        async def watch() -> None:
            await connection.wait_closed()
            self.pending.discard(connection)

        self.pending.add(connection)
        watcher = asyncio.create_task(watch())
        self.watchers.add(watcher)
        watcher.add_done_callback(self.watchers.discard)

    async def _verify(self, company_id: int, url: str, signature: str) -> HTTPStatus:
        """200 when Odoo confirms the signature, else the status to refuse with."""
        payload = {"company_id": company_id, "url": url, "signature": signature}
        try:
            trusted = await self._ask(payload)
        except OdooError as exc:
            log(
                "verify_unavailable",
                logging.ERROR,
                company_id=company_id,
                status=exc.status,
            )
            return HTTPStatus.SERVICE_UNAVAILABLE
        if not trusted:
            log("handshake_refused", logging.WARNING, company_id=company_id)
            return HTTPStatus.FORBIDDEN
        return HTTPStatus.OK

    async def _ask(self, payload: dict[str, object]) -> bool:
        # Only the literal boolean True means Odoo verified the signature: any
        # other 200 body (an error envelope, a proxy's page) is a refusal.
        try:
            return await self.odoo.call("voiceml_relay_verify", payload) is True
        except OdooError as exc:
            if exc.status or exc.timed_out:
                raise
        # no answer, and not for want of time: asking once more is harmless
        return await self.odoo.call("voiceml_relay_verify", payload) is True

    async def handle(self, connection: ServerConnection) -> None:
        request = connection.request
        company_id = company_of(request.path) if request else None
        if company_id is None:
            return  # the handshake was refused for anything but /ws/<id>
        self.pending.discard(connection)  # the session takes the slot over
        self.live += 1
        session = Session(
            self.config,
            self.odoo,
            connection,
            company_id,
            self.llm_transport,
            registry=self.sessions,
            binding=binding_of(request.path) if request else "",
        )
        try:
            try:
                await session.run()
            finally:
                self.live -= 1
                self.finalizing += 1
            await session.finish()
        finally:
            try:
                await session.close_model()
            finally:
                self.finalizing -= 1

    async def serve(self) -> Server:
        """Listen on the configured address; the caller closes the server."""
        host, port = split_bind(self.config.bind)
        self.server = await serve(
            self.handle,
            host,
            port,
            process_request=self.process_request,
            max_size=self.config.max_frame_bytes,
            # Allow time for Odoo verification without delaying shutdown.
            open_timeout=min(self.config.timeout + 5, MAX_OPEN_SECONDS),
        )
        return self.server
