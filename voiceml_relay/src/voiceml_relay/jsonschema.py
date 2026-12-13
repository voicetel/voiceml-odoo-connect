"""The keywords the tool schemas use; Odoo checks the same values again."""

from __future__ import annotations

import re
from typing import Any

# The same keywords as voiceml_connector/tools/jsonschema.py; any other is refused.
KNOWN = {
    "$schema",
    "title",
    "description",
    "type",
    "enum",
    "const",
    "required",
    "properties",
    "additionalProperties",
    "items",
    "minLength",
    "maxLength",
    "pattern",
    "minimum",
    "maximum",
    "maxItems",
    "oneOf",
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


def _check_one_of(value: Any, schema: dict[str, Any], path: str) -> None:
    matches = 0
    for option in schema["oneOf"]:
        try:
            validate(value, option, path)
            matches += 1
        except SchemaError:
            continue
    if matches != 1:
        raise SchemaError(f"{path}: must match exactly one allowed form")


def _check_scalar(value: Any, schema: dict[str, Any], path: str) -> None:
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaError(f"{path}: too short")
        if len(value) > schema.get("maxLength", len(value)):
            raise SchemaError(f"{path}: too long")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise SchemaError(f"{path}: has an invalid format")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(f"{path}: must be at least {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(f"{path}: must be at most {schema['maximum']}")


def _check_container(value: Any, schema: dict[str, Any], path: str) -> None:
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", len(value)):
            raise SchemaError(f"{path}: too many items")
        for index, item in enumerate(value if "items" in schema else ()):
            validate(item, schema["items"], f"{path}[{index}]")
    elif isinstance(value, dict):
        for key in schema.get("required", ()):
            if key not in value:
                raise SchemaError(f"{path}: missing {key}")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                validate(item, properties[key], f"{path}.{key}")
            elif schema.get("additionalProperties", True) is False:
                raise SchemaError(f"{path}: unexpected key {key!r}")


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> Any:
    """Return ``value`` if it matches ``schema``, else raise SchemaError."""
    if unknown := set(schema) - KNOWN:
        raise SchemaError(f"{path}: unsupported schema keywords {sorted(unknown)}")
    if "oneOf" in schema:
        _check_one_of(value, schema, path)
    types: Any = schema.get("type")
    if types is not None:
        names = types if isinstance(types, list) else [types]
        if not any(_fits(value, name) for name in names):
            raise SchemaError(f"{path}: must be {' or '.join(names)}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: must be one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        raise SchemaError(f"{path}: must be {schema['const']!r}")
    _check_scalar(value, schema, path)
    _check_container(value, schema, path)
    return value
