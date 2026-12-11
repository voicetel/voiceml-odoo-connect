"""The JSON Schema keywords this module's schemas use, and nothing more.

Supported: type, enum, const, required, properties, additionalProperties
(boolean), items, minLength, maxLength, pattern, minimum, maximum, maxItems,
oneOf. Any other keyword is refused so a schema never silently loses a rule.
"""

import re

_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}
_KNOWN = {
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


class SchemaError(ValueError):
    """The value does not match the schema; the message names the path."""


def _type_ok(value, name):
    if isinstance(value, bool) and name in ("integer", "number"):
        return False
    return isinstance(value, _TYPES[name])


def _check_one_of(value, schema, path):
    matches = 0
    for option in schema["oneOf"]:
        try:
            validate(value, option, path)
            matches += 1
        except SchemaError:
            continue
    if matches != 1:
        raise SchemaError(f"{path}: must match exactly one allowed form")


def _check_scalar(value, schema, path):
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


def _check_container(value, schema, path):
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


def validate(value, schema, path="$"):
    unknown = set(schema) - _KNOWN
    if unknown:
        raise SchemaError(f"{path}: unsupported schema keywords {sorted(unknown)}")
    if "oneOf" in schema:
        _check_one_of(value, schema, path)
    types = schema.get("type")
    if types is not None:
        names = types if isinstance(types, list) else [types]
        if not any(_type_ok(value, name) for name in names):
            raise SchemaError(f"{path}: must be {' or '.join(names)}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: must be one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        raise SchemaError(f"{path}: must be {schema['const']!r}")
    _check_scalar(value, schema, path)
    _check_container(value, schema, path)
    return value
