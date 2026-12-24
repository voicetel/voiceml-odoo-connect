"""An OpenAI-compatible /chat/completions endpoint, used as a stream."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

HISTORY = 24  # dialogue messages the model sees at most
CHARS = 4000  # longest single message kept
SUMMARY_TOKENS = 120
SUMMARY_PROMPT = (
    "Summarize this phone call for the contact's log in at most two sentences."
)
MAX_SSE_EVENT_BYTES = 65536  # raw bytes of one event, including line breaks
MAX_SSE_EVENT_LINES = 256  # lines belonging to one event
MAX_CONTENT_CHARS = 32768  # reply text kept while streaming
MAX_CONTENT_BYTES = 65536  # and its UTF-8 size
MAX_TOOL_CALLS = 16  # distinct tool calls in one reply
MAX_TOOL_ARGUMENT_BYTES = 16384  # UTF-8 bytes of one call's arguments
MAX_TOOL_ARGUMENTS_BYTES = 65536  # and of all calls in one reply
MAX_TOOL_NAME_BYTES = 512  # tool name assembled from streamed parts
MAX_TOOL_ID_BYTES = 256  # tool call id carried by the endpoint
MAX_SUMMARY_BYTES = 262144  # JSON response read for the call summary
Event = tuple[str, Any]  # ("delta", text) while speaking, then ("reply", {...})


def _loads(raw: bytes) -> Any:
    """JSON from the model; nested deeper than Python parses is not JSON."""
    try:
        return json.loads(raw)
    except RecursionError as exc:
        raise LLMError("model sent JSON nested too deeply") from exc


class LLMError(Exception):
    """The model endpoint failed, or answered something unreadable."""


def _text(value: Any) -> str:
    """A string field of a delta; anything but a string or null is unreadable."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError("not a string")
    return value


@dataclass
class _Call:
    """One tool call, plus the bounded sizes used while assembling it."""

    data: dict[str, Any]
    name_bytes: int = 0
    argument_bytes: int = 0


class _Calls:
    """The tool calls of one reply, put together from their streamed parts."""

    def __init__(self) -> None:
        self._calls: list[_Call] = []
        self._indexed: dict[int, _Call] = {}
        self._argument_bytes = 0

    def _new(self) -> _Call:
        if len(self._calls) >= MAX_TOOL_CALLS:
            raise LLMError("model reply has too many tool calls")
        call = _Call(
            {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""},
            }
        )
        self._calls.append(call)
        return call

    def _target(self, index: Any, ident: str) -> _Call:
        if type(index) is int:
            target = self._indexed.get(index)
            if target is None:
                target = self._indexed[index] = self._new()
            return target
        if index is not None:
            raise TypeError("not an index")
        # no index: a part naming another call id starts the next call
        if not self._calls or (ident and ident != self._calls[-1].data["id"]):
            return self._new()
        return self._calls[-1]

    def add(self, part: dict[str, Any]) -> None:
        ident = _text(part.get("id"))
        if len(ident.encode("utf-8")) > MAX_TOOL_ID_BYTES:
            raise LLMError("model tool call id is too long")
        target = self._target(part.get("index"), ident)
        if ident:
            target.data["id"] = ident
        function = part.get("function") or {}
        name = _text(function.get("name"))
        current_name = target.data["function"]["name"]
        if name != current_name:  # a repeated name is not a part
            size = len(name.encode("utf-8"))
            if target.name_bytes + size > MAX_TOOL_NAME_BYTES:
                raise LLMError("model tool call name is too long")
            target.name_bytes += size
            target.data["function"]["name"] = current_name + name
        arguments = _text(function.get("arguments"))
        size = len(arguments.encode("utf-8"))
        if (
            target.argument_bytes + size > MAX_TOOL_ARGUMENT_BYTES
            or self._argument_bytes + size > MAX_TOOL_ARGUMENTS_BYTES
        ):
            raise LLMError("model tool call arguments are too large")
        if size:
            target.argument_bytes += size
            self._argument_bytes += size
            target.data["function"]["arguments"] += arguments

    def made(self) -> list[dict[str, Any]]:
        """Every call in order; one the endpoint gave no id is given one."""
        calls = []
        for number, call in enumerate(self._calls):
            data = call.data
            data["id"] = data["id"] or f"call_relay_{number}"
            calls.append(data)
        return calls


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
        content_chars = 0
        content_bytes = 0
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
                        content_chars += len(token)
                        content_bytes += len(token.encode("utf-8"))
                        if (
                            content_chars > MAX_CONTENT_CHARS
                            or content_bytes > MAX_CONTENT_BYTES
                        ):
                            raise LLMError("model reply content is too large")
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

    async def _lines(self, response: httpx.Response) -> AsyncIterator[bytes]:
        """Raw lines with a bound on the pending buffer before a newline."""
        pending = bytearray()
        async for chunk in response.aiter_bytes():
            start = 0
            while True:
                newline = chunk.find(b"\n", start)
                end = len(chunk) if newline == -1 else newline
                if len(pending) + end - start > MAX_SSE_EVENT_BYTES:
                    raise LLMError("model SSE event is too large")
                pending.extend(chunk[start:end])
                if newline == -1:
                    break
                if pending.endswith(b"\r"):
                    pending.pop()
                line = bytes(pending)
                pending.clear()
                yield line
                start = newline + 1
        if pending:
            if pending.endswith(b"\r"):
                pending.pop()
            yield bytes(pending)

    async def _sse(self, response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
        """The JSON object of every server-sent event, stopping at [DONE]."""
        data: list[bytes] = []
        lines = 0
        event_bytes = 0
        async for line in self._lines(response):
            if not line:  # the event delimiter
                if data:
                    raw = b"\n".join(data)
                    if raw.strip() == b"[DONE]":
                        return
                    chunk = _loads(raw)
                    if isinstance(chunk, dict):
                        yield chunk
                data = []
                lines = 0
                event_bytes = 0
                continue
            size = len(line) + 1  # the line and its line break
            if lines >= MAX_SSE_EVENT_LINES or event_bytes + size > MAX_SSE_EVENT_BYTES:
                raise LLMError("model SSE event is too large")
            lines += 1
            event_bytes += size
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
        # a stream may end without [DONE], or without the last blank line
        if data:
            raw = b"\n".join(data)
            if raw.strip() != b"[DONE]":
                chunk = _loads(raw)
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
            async with self._http.stream(
                "POST",
                self._url,
                json=body,
                headers={"Authorization": f"Bearer {self._key}"},
            ) as response:
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(raw) + len(chunk) > MAX_SUMMARY_BYTES:
                        raise LLMError("model summary response is too large")
                    raw.extend(chunk)
            return str(json.loads(raw)["choices"][0]["message"]["content"] or "")[
                :CHARS
            ]
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            LLMError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
        ):
            return ""
