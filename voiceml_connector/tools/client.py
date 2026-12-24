"""The one place a VoiceML REST client is made."""

import logging
from contextlib import contextmanager

import httpx
import voiceml

from odoo.exceptions import UserError

from . import profile

_logger = logging.getLogger(__name__)
TIMEOUT = 15.0
# tests replace this with an httpx.Client on an httpx.MockTransport
HTTP_CLIENT = None


def _http_client():
    """The HTTP client of one API session: it asks for uncompressed answers.

    VoiceTel passes a request for a call or a queue to the node that runs it,
    and an answer the other node compressed is compressed again on the way
    back under one ``Content-Encoding``: the JSON then fails to decode, and a
    caller is refused at enqueue as by the provider. Uncompressed answers are
    small and avoid it (callBroadcast ``relayToPeer`` with ``WrapGzip``).
    """
    return httpx.Client(timeout=TIMEOUT, headers={"Accept-Encoding": "identity"})


def _trusted_user(env):
    user = env.user
    return bool(
        user
        and (
            user.has_group("base.group_system")
            or user.has_group("voiceml_connector.group_voiceml_admin")
        )
    )


def _detail(exc):
    return str(getattr(exc, "message", "") or exc)[:300]


def error_message(env, exc):
    """An actionable SDK error message; raw details are for system admins only."""
    messages = (
        (
            voiceml.AuthenticationError,
            env._("The provider rejected the Account SID or API key."),
        ),
        (
            voiceml.PermissionDeniedError,
            env._("The account is not allowed to do this."),
        ),
        (voiceml.NotFoundError, env._("The provider does not know this resource.")),
        (voiceml.GoneError, env._("The provider no longer has this resource.")),
        (
            voiceml.RateLimitError,
            env._("The provider is rate limiting requests; try later."),
        ),
        (
            voiceml.APIConnectionError,
            env._("Could not reach the provider; check the API host."),
        ),
        (voiceml.ServerError, env._("The provider failed to answer; try later.")),
    )
    for cls, message in messages:
        if isinstance(exc, cls):
            return message
    trusted = _trusted_user(env)
    if isinstance(exc, voiceml.ApiError):
        _logger.debug("VoiceML API error: %s", exc, exc_info=exc)
        if trusted:
            return env._("The provider refused the request: %s", _detail(exc))
        return env._("The provider refused the request.")
    _logger.debug("VoiceML client error: %s", exc, exc_info=exc)
    if trusted:
        return env._("Voice provider client error: %s", _detail(exc))
    return env._("Voice provider client error.")


@contextmanager
def client(company, voice=False):
    """A voiceml.Client for ``company``; SDK errors become UserErrors.

    ``voice`` is for the v1 Voice resources (``sdk.voice_v1``), which the provider
    may serve from a host of their own.
    """
    company.ensure_one()
    settings = company.sudo()
    current = profile.get(company.env, settings.voiceml_provider)
    host = settings.voiceml_api_host or current["api_host"]
    if voice and host == current["api_host"]:  # another host serves everything
        host = current["voice_host"]
    if not settings.voiceml_account_sid or not settings.voiceml_api_key:
        raise UserError(company.env._("Set the Account SID and API key first."))
    own = None if HTTP_CLIENT else _http_client()
    try:
        with voiceml.Client(
            account_sid=settings.voiceml_account_sid,
            api_key=settings.voiceml_api_key,
            base_url=f"https://{host}",
            timeout=TIMEOUT,
            http_client=HTTP_CLIENT or own,
        ) as sdk:
            yield sdk
    except voiceml.VoiceMLError as exc:
        raise UserError(error_message(company.env, exc)) from exc
    finally:
        # an injected client is not closed by the SDK
        if own is not None:
            own.close()
