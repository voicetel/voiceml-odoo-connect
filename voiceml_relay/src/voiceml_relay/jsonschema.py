"""The keywords the tool schemas use; Odoo checks the same values again."""

from __future__ import annotations

import re
from typing import Any

# Every keyword voiceml_relay_start can send, and the inert documentation ones.
KNOWN = {
    "type",
    "required",
    "properties",
    "additionalProperties",
    "minLength",
    "maxLength",
    "pattern",
    "minimum",
    "title",
    "description",
}
TYPES: dict[str, Any] = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


class SchemaError(ValueError):
    """The value does not match the schema; the message names the path."""


def _fits(value: Any, kind: str) -> bool:
    return isinstance(value, TYPES[kind]) and not (
        isinstance(value, bool) and kind in ("integer", "number")
    )


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> Any:
    """Return ``value`` if it matches ``schema``, else raise SchemaError."""
    if unknown := set(schema) - KNOWN:
        raise SchemaError(f"{path}: unsupported keyword {sorted(unknown)}")
    kinds: Any = schema.get("type")
    if kinds and not any(
        _fits(value, kind) for kind in (kinds if isinstance(kinds, list) else [kinds])
    ):
        raise SchemaError(f"{path}: must be {kinds}")
    if isinstance(value, str):
        ok = (
            schema.get("minLength", 0)
            <= len(value)
            <= schema.get("maxLength", len(value))
        )
        if not ok or ("pattern" in schema and not re.search(schema["pattern"], value)):
            raise SchemaError(f"{path}: has an invalid format")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", value):
            raise SchemaError(f"{path}: must be at least {schema['minimum']}")
    if isinstance(value, dict):
        missing = [key for key in schema.get("required", ()) if key not in value]
        if missing:
            raise SchemaError(f"{path}: missing {missing[0]}")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                validate(item, properties[key], f"{path}.{key}")
            elif schema.get("additionalProperties", True) is False:
                raise SchemaError(f"{path}: unexpected key {key!r}")
    return value
