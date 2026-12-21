"""Whether a URL is an http(s) origin that the HTTP client can be given."""

from __future__ import annotations

import ipaddress
import re

import httpx

# scheme, a host without anything a URL parser could read in two ways, a port
ORIGIN = re.compile(
    r"https?://(?P<host>\[[0-9a-f:.]+\]|[^\s\[\]:/?#@\\%]+)(?::(?P<port>[0-9]{1,5}))?",
    re.IGNORECASE,
)
# "_" is no hostname character, but names of containers have it
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,61}[a-z0-9])?", re.IGNORECASE)
MAX_NAME = 253


def _is_name(name: str) -> bool:
    """A DNS name in ASCII; one trailing dot, for the root, is allowed."""
    labels = name.removesuffix(".").split(".")
    return (
        len(name.removesuffix(".")) <= MAX_NAME
        and all(LABEL.fullmatch(label) for label in labels)
        # a number at the end makes it an IPv4 address, and this is not one
        and not labels[-1].isdigit()
    )


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def is_origin(url: str) -> bool:
    """Scheme, host and maybe a port, and nothing else.

    The host is the one the HTTP client reads from ``url``: an international name
    is checked in the form in which it is looked up.
    """
    found = ORIGIN.fullmatch(url)
    if not found:
        return False
    port = found["port"]
    if port is not None and not 1 <= int(port) <= 65535:
        return False
    try:
        host = httpx.URL(url).raw_host.decode("ascii")
    except (httpx.InvalidURL, UnicodeError):
        return False
    if found["host"].startswith("["):
        return _is_address(host.strip("[]"))
    return _is_address(host) or _is_name(host)
