"""The provider profile: the only place provider differences live."""

import json
from pathlib import Path

from odoo.exceptions import UserError

from .jsonschema import SchemaError, validate

_DATA = Path(__file__).resolve().parent.parent / "data"


def load(path=_DATA / "provider_profiles.json"):
    """Return (profiles, error): the validated profiles, or None and a reason."""
    try:
        schema = json.loads((_DATA / "provider_profiles.schema.json").read_text())
        return validate(json.loads(Path(path).read_text()), schema), None
    except (OSError, ValueError, SchemaError) as exc:
        return None, f"{Path(path).name}: {exc}"


PROFILES, ERROR = load()


def get(env, provider):
    """The active provider's profile; refuses every call if the file is invalid."""
    if ERROR:
        raise UserError(
            env._(
                "The VoiceML provider profile is invalid, calls are blocked: %s", ERROR
            )
        )
    if provider not in PROFILES:
        raise UserError(env._("Unknown VoiceML provider %s.", provider))
    return PROFILES[provider]
