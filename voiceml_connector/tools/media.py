"""Scope-checked, authenticated downloads of inbound message media."""

import logging
import mimetypes
import re
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from urllib.parse import urljoin, urlsplit

import httpx
import voiceml
from packaging.version import InvalidVersion, Version

from odoo.exceptions import UserError

from . import client, profile

_logger = logging.getLogger(__name__)
# Twilio documents at most ten media files totaling 5 MB per message.
MAX_MEDIA_BYTES = 5_000_000
MAX_MEDIA_COUNT = 10
MIN_SDK = Version("0.9.9")


class MediaRetry(Exception):
    """A temporary media failure which should make the webhook retry."""


MESSAGE_SID = re.compile(r"^(SM|MM)[0-9A-Za-z]{32}$")
MEDIA_SID = re.compile(r"^ME[0-9A-Za-z]{32}$")

# Passive formats only: active HTML/SVG and executable content are never stored.
EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
    "application/pdf": "pdf",
    "text/plain": "txt",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "video/mp4": "mp4",
    "video/webm": "webm",
}
ALIASES = {"image/jpg": "image/jpeg", "audio/mp3": "audio/mpeg"}


@dataclass(frozen=True)
class Medium:
    """One validated provider media object."""

    sid: str
    content: bytes
    mimetype: str
    extension: str

    @property
    def name(self):
        return f"{self.sid}.{self.extension}"


def _mimetype(value):
    value = (value or "").split(";", 1)[0].strip().lower()
    return ALIASES.get(value, value)


def resolved_mimetype(name, declared):
    """A supported outbound MIME type, or None; never overrides a bad type."""
    value = _mimetype(declared)
    if value and value != "application/octet-stream":
        return value if value in EXTENSIONS else None
    guessed = _mimetype(mimetypes.guess_type(name or "")[0])
    return guessed if guessed in EXTENSIONS else None


def _status(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        status = getattr(exc, "status_code", None)
        if status is not None:
            return status
        exc = exc.__cause__
    return None


def _media_sid(company, url, message_sid):
    """The media SID only when ``url`` is this exact provider resource."""
    if not isinstance(url, str) or not MESSAGE_SID.fullmatch(message_sid or ""):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    settings = company.sudo()
    host = (
        (
            settings.voiceml_api_host
            or profile.get(company.env, settings.voiceml_provider)["api_host"]
        )
        .lower()
        .rstrip(".")
    )
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.hostname.lower().rstrip(".") != host
        or port not in (None, 443)
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        return None
    prefix = (
        f"/2010-04-01/Accounts/{settings.voiceml_account_sid}"
        f"/Messages/{message_sid}/Media/"
    )
    if not parts.path.startswith(prefix):
        return None
    sid = parts.path[len(prefix) :]
    return sid if MEDIA_SID.fullmatch(sid) else None


def _sdk_version():
    try:
        return Version(package_version("voiceml"))
    except (PackageNotFoundError, InvalidVersion):
        return None


def _transport(sdk):
    """Return the SDK transport for streaming downloads after checking its shape.

    The public SDK (0.9.9) has no streaming download API: ``fetch_bytes`` reads
    the whole body and follows redirects itself. The bounded, scope-checked
    download therefore uses the transport's HTTP client and auth helpers. All
    private-attribute access is isolated here so an SDK upgrade that changes
    them fails with a clear error instead of an AttributeError deep in a webhook.
    """
    installed = _sdk_version()
    transport = getattr(sdk, "_transport", None)
    http = getattr(transport, "_http", None)
    usable = (
        transport is not None
        and http is not None
        and callable(getattr(http, "build_request", None))
        and callable(getattr(http, "send", None))
        and callable(getattr(transport, "_headers", None))
        and callable(getattr(transport, "_auth", None))
    )
    if (installed is not None and installed < MIN_SDK) or not usable:
        _logger.error(
            "Unsupported VoiceML SDK %s: media downloads need >= %s with the "
            "expected transport layout",
            installed or "unknown",
            MIN_SDK,
        )
        raise MediaRetry(
            "The installed VoiceML SDK does not support authenticated media downloads"
        )
    return transport


def _media_host(company, url):
    """Whether ``url`` is on a host the provider's media redirect to.

    Twilio answers a media resource with a redirect to its CDN. Such a host is
    fetched once, over https and without the account's credentials.
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    hosts = profile.get(company.env, company.sudo().voiceml_provider)["media_hosts"]
    return bool(
        parts.scheme == "https"
        and parts.hostname
        and parts.hostname.lower().rstrip(".") in hosts
        and port in (None, 443)
        and not parts.username
        and not parts.password
    )


def _open(sdk, url, authenticated=True):
    """Open a streaming GET with the SDK's headers, and its credentials only
    when ``authenticated``."""
    transport = _transport(sdk)
    http = transport._http
    headers = transport._headers("*/*", json_body=False)
    if not authenticated:
        headers = {
            key: value
            for key, value in headers.items()
            if key.lower() != "authorization"
        }
    request = http.build_request("GET", url, headers=headers)
    try:
        return http.send(
            request,
            stream=True,
            auth=transport._auth(True) if authenticated else None,
            follow_redirects=False,
        )
    except httpx.TransportError as exc:
        raise MediaRetry("Inbound media is temporarily unavailable") from exc


def _download(sdk, company, url, message_sid, sid, remaining):
    """Read at most ``remaining`` bytes without leaving the resource scope."""
    if remaining <= 0:
        return None
    current = url
    on_cdn = False
    for _ in range(6):
        response = _open(sdk, current, authenticated=not on_cdn)
        try:
            status = response.status_code
            if status in (301, 302, 303, 307, 308):
                location = response.headers.get("location", "")
                if not location or on_cdn:
                    return None  # the media host does not redirect again
                current = urljoin(current, location)
                # Never follow a cross-host or path-changing redirect, except to
                # the provider's media host. The new target is validated before
                # any request is made to it.
                if _media_sid(company, current, message_sid) == sid:
                    continue
                if _media_host(company, current):
                    on_cdn = True
                    continue
                return None
            if not 200 <= status < 300:
                raise voiceml.ApiError(f"HTTP {status}", status_code=status)
            length = response.headers.get("content-length", "")
            try:
                too_large = int(length) > remaining
            except (TypeError, ValueError):
                too_large = False
            if too_large:
                return None
            encoding = response.headers.get("content-encoding", "identity")
            if encoding.strip().lower() not in ("", "identity"):
                return None
            content = bytearray()
            # Iterate the raw stream directly: Response.iter_bytes() may
            # prefetch a later chunk to fill its decoder buffer.
            for chunk in response.stream:
                if len(content) + len(chunk) > remaining:
                    return None
                content.extend(chunk)
            return bytes(content), response.headers
        finally:
            response.close()
    return None


def fetch(company, url, message_sid, declared_type=None, remaining=MAX_MEDIA_BYTES):
    """Return a validated Medium, or None for a permanent unusable item.

    Only the configured provider host and the current account/message/media
    path are fetched. Redirects are followed only to that exact resource;
    cross-host and path-changing redirects are refused before another request.
    Downloads are bounded by ``remaining`` bytes, including chunked responses.
    Provider 400/401/403/404/410 responses are permanent misses; other
    failures roll back the webhook so the provider can retry it. Authentication
    and permission failures (401/403) are permanent: retrying with the same
    credentials will never succeed.
    """
    sid = _media_sid(company, url, message_sid)
    if not sid:
        return None
    declared = _mimetype(declared_type)
    if declared and declared not in EXTENSIONS:
        return None
    try:
        with client.client(company) as sdk:
            downloaded = _download(sdk, company, url, message_sid, sid, remaining)
        if downloaded is None:
            return None
    except (UserError, voiceml.VoiceMLError) as exc:
        if _status(exc) in (400, 401, 403, 404, 410):
            return None
        raise MediaRetry("Inbound media is temporarily unavailable") from exc
    except httpx.TransportError as exc:
        raise MediaRetry("Inbound media is temporarily unavailable") from exc
    content, headers = downloaded
    actual = _mimetype(headers.get("content-type")) or declared
    if not content or actual not in EXTENSIONS or (declared and actual != declared):
        return None
    return Medium(sid, content, actual, EXTENSIONS[actual])
