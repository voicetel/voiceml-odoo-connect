"""Configuration and structured logging: everything comes from the environment."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit

LOG = "voiceml_relay"


class ConfigError(Exception):
    """The environment does not describe a runnable relay."""


@dataclass(frozen=True)
class Config:
    """What the relay needs to run; validated by :func:`load`."""

    bind: str
    odoo_url: str
    odoo_db: str
    odoo_key: str
    max_sessions: int
    idle_timeout: float
    max_frame_bytes: int
    timeout: float = 20.0  # seconds for each network phase of a request
    trusted_proxy: str = ""  # IP of the proxy whose single X-Real-IP is trusted


def _number(
    env: Mapping[str, str], name: str, default: float, minimum: float, maximum: float
) -> float:
    try:
        value = float(env.get(name) or default)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum:g} and {maximum:g}")
    return value


def split_bind(bind: str) -> tuple[str, int]:
    """``host:port`` as a pair; an IPv6 host is written ``[::1]:8765``."""
    host, _, port = bind.rpartition(":")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    elif ":" in host:
        host = ""  # an IPv6 address without brackets cannot be told from a port
    if not host or not port.isdecimal() or not int(port) < 65536:
        raise ConfigError("RELAY_BIND must be host:port, or [ipv6]:port")
    return host, int(port)


def load(environ: Mapping[str, str] | None = None) -> Config:
    """Read the environment; raise :class:`ConfigError` naming every problem."""
    env = os.environ if environ is None else environ
    bind = env.get("RELAY_BIND") or "127.0.0.1:8765"
    url = (env.get("RELAY_ODOO_URL") or "").rstrip("/")
    key = env.get("RELAY_ODOO_API_KEY") or ""
    trusted_proxy = env.get("RELAY_TRUSTED_PROXY") or ""
    problems = []
    parts = None
    try:
        parts = urlsplit(url)
        # a hostname and port are part of an origin; an odd one must not reach
        # the HTTP client unchallenged
        if parts.hostname:
            port = parts.port
            if port is not None and not 1 <= port <= 65535:
                raise ValueError("port out of range")
    except ValueError:
        problems.append("RELAY_ODOO_URL must be an http(s) origin")
    try:
        if not split_bind(bind)[1]:  # port 0 is for tests: any free port
            raise ConfigError("RELAY_BIND must name a port from 1 to 65535")
    except ConfigError as exc:
        problems.append(str(exc))
    extra = parts and (parts.path or parts.query or parts.fragment)
    if (
        not parts
        or parts.scheme not in ("http", "https")
        or not parts.netloc
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or extra
        or "?" in url
        or "#" in url
        or parts.netloc.endswith(":")
        or not re.fullmatch(r"[^@\s/?#]*", parts.netloc)
    ):
        problems.append("RELAY_ODOO_URL must be an http(s) origin")
    if not key:
        problems.append("RELAY_ODOO_API_KEY is required")
    if trusted_proxy:
        try:
            trusted_proxy = str(ip_address(trusted_proxy))
        except ValueError:
            problems.append("RELAY_TRUSTED_PROXY must be an IP address")
    try:
        config = Config(
            bind=bind,
            odoo_url=url,
            odoo_db=env.get("RELAY_ODOO_DB") or "",
            odoo_key=key,
            max_sessions=int(_number(env, "RELAY_MAX_SESSIONS", 100, 1, 100000)),
            idle_timeout=_number(env, "RELAY_IDLE_TIMEOUT", 60, 1, 3600),
            max_frame_bytes=int(
                _number(env, "RELAY_MAX_FRAME_BYTES", 65536, 1024, 16 * 2**20)
            ),
            timeout=_number(env, "RELAY_TIMEOUT", 20, 1, 300),
            trusted_proxy=trusted_proxy,
        )
    except ConfigError as exc:
        problems.append(str(exc))
    if problems:
        raise ConfigError("; ".join(problems))
    return config


class JsonFormatter(logging.Formatter):
    """One JSON object per line, with the event's fields beside it."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": round(record.created, 3),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        payload.update(getattr(record, "fields", {}))
        return json.dumps(payload, default=str)


def setup_logging() -> None:
    """One JSON object per line on stderr, at INFO level."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    logging.getLogger(LOG).addHandler(handler)
    logging.getLogger(LOG).setLevel(logging.INFO)
    logging.getLogger("websockets").setLevel(logging.WARNING)


def log(event: str, level: int = logging.INFO, **fields: Any) -> None:
    """Log ``event`` with structured ``fields``; never pass prompts or secrets."""
    logging.getLogger(LOG).log(level, event, extra={"fields": fields})
