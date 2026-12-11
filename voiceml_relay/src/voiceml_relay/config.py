"""Configuration and structured logging: everything comes from the environment."""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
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
    timeout: float = 20.0  # seconds for one Odoo or model request


def _number(env: Mapping[str, str], name: str, default: float, minimum: float) -> float:
    try:
        value = float(env.get(name) or default)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if not value >= minimum:  # also refuses nan
        raise ConfigError(f"{name} must be at least {minimum:g}")
    return value


def load(environ: Mapping[str, str] | None = None) -> Config:
    """Read the environment; raise :class:`ConfigError` naming every problem."""
    env = os.environ if environ is None else environ
    bind = env.get("RELAY_BIND") or "127.0.0.1:8765"
    url = (env.get("RELAY_ODOO_URL") or "").rstrip("/")
    parts = urlsplit(url)
    key = env.get("RELAY_ODOO_API_KEY") or ""
    problems = []
    host, _, port = bind.rpartition(":")
    if not host or not port.isdigit() or not 0 < int(port) < 65536:
        problems.append("RELAY_BIND must be host:port")
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path:
        problems.append("RELAY_ODOO_URL must be an http(s) origin")
    if not key:
        problems.append("RELAY_ODOO_API_KEY is required")
    try:
        config = Config(
            bind=bind,
            odoo_url=url,
            odoo_db=env.get("RELAY_ODOO_DB") or "",
            odoo_key=key,
            max_sessions=int(_number(env, "RELAY_MAX_SESSIONS", 100, 1)),
            idle_timeout=_number(env, "RELAY_IDLE_TIMEOUT", 60, 1),
            max_frame_bytes=int(_number(env, "RELAY_MAX_FRAME_BYTES", 65536, 1024)),
            timeout=_number(env, "RELAY_TIMEOUT", 20, 1),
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
