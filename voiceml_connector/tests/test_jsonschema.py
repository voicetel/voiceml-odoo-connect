from odoo.tests import BaseCase, tagged

from ..tools.jsonschema import SchemaError, validate

SCHEMA = {
    "type": "object",
    "required": ["name"],
    "additionalProperties": False,
    "properties": {
        "name": {
            "type": "string",
            "minLength": 2,
            "maxLength": 5,
            "pattern": "^[a-z]+$",
        },
        "count": {"type": "integer", "minimum": 1, "maximum": 3},
        "tags": {"type": "array", "maxItems": 2, "items": {"enum": ["a", "b"]}},
        "kind": {"const": "x"},
        "either": {"oneOf": [{"type": "string"}, {"type": "number"}]},
        "flag": {"type": ["boolean", "null"]},
    },
}


@tagged("post_install", "-at_install")
class TestJsonSchema(BaseCase):
    def test_valid(self):
        value = {"name": "abc", "count": 2, "tags": ["a"], "kind": "x", "either": 1.5}
        self.assertIs(validate(value, SCHEMA), value)

    def test_invalid(self):
        for value in (
            [],
            {},
            {"name": "a"},
            {"name": "abcdef"},
            {"name": "AB"},
            {"name": "ab", "count": 0},
            {"name": "ab", "count": 4},
            {"name": "ab", "count": True},
            {"name": "ab", "count": 1.5},
            {"name": "ab", "tags": ["a", "b", "a"]},
            {"name": "ab", "tags": ["c"]},
            {"name": "ab", "kind": "y"},
            {"name": "ab", "either": []},
            {"name": "ab", "flag": "no"},
            {"name": "ab", "other": 1},
        ):
            with self.subTest(value=value), self.assertRaises(SchemaError):
                validate(value, SCHEMA)

    def test_one_of_needs_exactly_one(self):
        schema = {"oneOf": [{"type": "integer"}, {"type": "number"}]}
        with self.assertRaises(SchemaError):
            validate(1, schema)
        validate(1.5, schema)

    def test_unknown_keyword_refused(self):
        with self.assertRaisesRegex(SchemaError, "unsupported"):
            validate("x", {"format": "email"})
