"""Bounded authenticated downloads of call recording audio."""

import re
from urllib.parse import urljoin, urlsplit

import httpx
import voiceml
from voiceml.exceptions import from_response

from . import media

MAX_REDIRECTS = 5
RECORDING_SID = re.compile(r"^RE[0-9A-Za-z]{32}$")
DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url):
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or DEFAULT_PORTS.get(parts.scheme)


def _open(sdk, url, send_auth):
    """Open a streaming GET through the SDK transport's HTTP client."""
    transport = media._transport(sdk)
    http = transport._http
    request = http.build_request(
        "GET",
        url,
        headers=transport._headers("audio/*, */*", json_body=False),
    )
    try:
        return http.send(
            request,
            stream=True,
            auth=transport._auth(send_auth),
            follow_redirects=False,
        )
    except httpx.TransportError as exc:
        raise voiceml.APIConnectionError(str(exc), status_code=0) from exc


def fetch(sdk, recording_sid, maximum):
    """Return the recording bytes, or None when it exceeds ``maximum``.

    Redirects are followed manually up to five hops, dropping authentication
    when the origin changes and refusing an https-to-http downgrade. The body
    is streamed and the response closed as soon as the size limit is exceeded.
    """
    if not RECORDING_SID.fullmatch(recording_sid or "") or maximum <= 0:
        return None
    url = (
        f"{sdk.base_url.rstrip('/')}/2010-04-01/Accounts/"
        f"{sdk.account_sid}/Recordings/{recording_sid}.wav"
    )
    current, send_auth = url, True
    for _ in range(MAX_REDIRECTS + 1):
        response = _open(sdk, current, send_auth)
        try:
            status = response.status_code
            if status in (301, 302, 303, 307, 308):
                location = response.headers.get("location", "")
                if not location:
                    # not a size problem: a try that counts, and a later retry
                    raise voiceml.ApiError("redirect without a location")
                target = urljoin(current, location)
                target_parts = urlsplit(target)
                if (
                    target_parts.scheme not in ("http", "https")
                    or not target_parts.hostname
                    or urlsplit(current).scheme == "https"
                    and target_parts.scheme != "https"
                ):
                    raise voiceml.ApiError("redirect to an unusable location")
                if _origin(current) != _origin(target):
                    send_auth = False
                current = target
                continue
            if not 200 <= status < 300:
                raise from_response(status, None, None, f"HTTP {status}")
            length = response.headers.get("content-length", "")
            try:
                declared = int(length)
            except (TypeError, ValueError):
                declared = None
            if declared is not None and declared > maximum:
                return None
            encoding = response.headers.get("content-encoding", "identity")
            if encoding.strip().lower() not in ("", "identity"):
                raise voiceml.ApiError(
                    "Unsupported content encoding", status_code=status
                )
            content = bytearray()
            for chunk in response.stream:
                if len(content) + len(chunk) > maximum:
                    return None
                content.extend(chunk)
            return bytes(content)
        finally:
            response.close()
    raise voiceml.ApiError("too many redirects", status_code=0)
