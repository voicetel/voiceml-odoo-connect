"""An OpenAI-compatible /chat/completions endpoint, used as a stream."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

HISTORY = 24  # dialogue messages the model sees at most
CHARS = 4000  # longest single message kept
SUMMARY_TOKENS = 120
SUMMARY_PROMPT = (
    "Summarize this phone call for the contact's log in at most two sentences."
)
Event = tuple[str, Any]  # ("delta", text) while speaking, then ("reply", {...})


class LLMError(Exception):
    """The model endpoint failed, or answered something unreadable."""


def _text(value: Any) -> str:
    """A string field of a delta; anything but a string or null is unreadable."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError("not a string")
    return value


class _Calls:
    """The tool calls of one reply, put together from their streamed parts."""

    def __init__(self) -> None:
        self._calls: list[dict[str, Any]] = []
        self._indexed: dict[int, dict[str, Any]] = {}

    def _new(self) -> dict[str, Any]:
        call = {
            "id": "",
            "type": "function",
            "function": {"name": "", "arguments": ""},
        }
        self._calls.append(call)
        return call

    def _target(self, index: Any, ident: str) -> dict[str, Any]:
        if isinstance(index, int):
            if index not in self._indexed:
                self._indexed[index] = self._new()
            return self._indexed[index]
        if index is not None:
            raise TypeError("not an index")
        # no index: a part naming another call id starts the next call
        if not self._calls or (ident and ident != self._calls[-1]["id"]):
            return self._new()
        return self._calls[-1]

    def add(self, part: dict[str, Any]) -> None:
        ident = _text(part.get("id"))
        target = self._target(part.get("index"), ident)
        if ident:
            target["id"] = ident
        function = part.get("function") or {}
        name = _text(function.get("name"))
        if name != target["function"]["name"]:  # a repeated name is not a part
            target["function"]["name"] += name
        target["function"]["arguments"] += _text(function.get("arguments"))

    def made(self) -> list[dict[str, Any]]:
        """Every call in order; one the endpoint gave no id is given one."""
        for number, call in enumerate(self._calls):
            call["id"] = call["id"] or f"call_relay_{number}"
        return self._calls


class LLM:
    def __init__(
        self,
        timeout: float,
        base_url: str,
        model: str,
        key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = key
        self._http = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        words_only: bool = False,
    ) -> AsyncIterator[Event]:
        """Yield every text delta, then the whole reply with its tool calls.

        ``words_only`` still names the tools, which a history holding tool
        messages needs, but tells the model not to call any.
        """
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            body["tools"] = [{"type": "function", "function": tool} for tool in tools]
            if words_only:
                body["tool_choice"] = "none"
        content: list[str] = []
        calls = _Calls()
        try:
            async with self._http.stream(
                "POST",
                self._url,
                json=body,
                headers={"Authorization": f"Bearer {self._key}"},
            ) as response:
                response.raise_for_status()
                async for chunk in self._sse(response):
                    if chunk.get("error"):
                        raise LLMError("the model stream reported an error")
                    if not chunk.get("choices"):
                        continue
                    delta = chunk["choices"][0].get("delta") or {}
                    token = _text(delta.get("content"))
                    if token:
                        content.append(token)
                        yield ("delta", token)
                    for call in delta.get("tool_calls") or ():
                        calls.add(call)
            said, made = "".join(content), calls.made()
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise LLMError(f"model request failed ({type(exc).__name__})") from exc
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError("unreadable model stream") from exc
        if not said.strip() and not made:
            raise LLMError("empty model reply")
        yield ("reply", {"content": said, "tool_calls": made})

    async def _sse(self, response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
        """The JSON object of every server-sent event, stopping at [DONE]."""
        data: list[str] = []
        async for line in response.aiter_lines():
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                raw, data = "\n".join(data), []
                if raw.strip() == "[DONE]":
                    return
                chunk = json.loads(raw)
                if isinstance(chunk, dict):
                    yield chunk
        # a stream may end without [DONE], or without the last blank line
        raw = "\n".join(data).strip()
        if raw and raw != "[DONE]":
            chunk = json.loads(raw)
            if isinstance(chunk, dict):
                yield chunk

    async def summarize(self, messages: list[dict[str, Any]]) -> str:
        """A bounded summary of the call; empty when the model gives none."""
        # words only: a call cut short by a tool leaves tool calls unanswered,
        # and a strict endpoint refuses such a history
        talk = [
            {"role": message["role"], "content": message["content"]}
            for message in messages
            if message["role"] != "tool" and message.get("content")
        ]
        body = {
            "model": self._model,
            "messages": talk[-HISTORY:] + [{"role": "user", "content": SUMMARY_PROMPT}],
            "max_tokens": SUMMARY_TOKENS,
            "stream": False,
        }
        try:
            response = await self._http.post(
                self._url,
                json=body,
                headers={"Authorization": f"Bearer {self._key}"},
            )
            response.raise_for_status()
            return str(response.json()["choices"][0]["message"]["content"] or "")[
                :CHARS
            ]
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
        ):
            return ""
