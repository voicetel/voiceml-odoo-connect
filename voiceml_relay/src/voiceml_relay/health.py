"""Health probe of the container image: ask the relay on the address it binds."""

from __future__ import annotations

import ipaddress
import os
import sys
from collections.abc import Mapping
from http.client import HTTPConnection, HTTPException

from .config import ConfigError, split_bind

DEFAULT_BIND = "127.0.0.1:8765"  # as in config.load
TIMEOUT = 2.0  # below the --timeout of the image's HEALTHCHECK


def target(environ: Mapping[str, str]) -> tuple[str, int]:
    """The address to probe: the bound one, or the loopback of its wildcard."""
    host, port = split_bind(environ.get("RELAY_BIND") or DEFAULT_BIND)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host, port  # a name, resolved as the relay resolves it
    if address.is_unspecified:
        host = "127.0.0.1" if address.version == 4 else "::1"
    return host, port


def main() -> int:
    """Exit status for Docker: 0 when the relay answers ``/health``, 1 otherwise."""
    try:
        host, port = target(os.environ)
        # not urllib: a proxy set for the relay's own requests must not be asked
        connection = HTTPConnection(host, port, timeout=TIMEOUT)
        try:
            connection.request("GET", "/health")
            status = connection.getresponse().status
        finally:
            connection.close()
    except (ConfigError, HTTPException, OSError) as exc:
        print(f"voiceml-relay health: {exc or type(exc).__name__}", file=sys.stderr)
        return 1
    if status != 200:
        print(f"voiceml-relay health: status {status}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
