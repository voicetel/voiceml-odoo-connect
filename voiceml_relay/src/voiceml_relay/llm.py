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
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> AsyncIterator[Event]:
        """Yield every text delta, then the whole reply with its tool calls."""
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            body["tools"] = [{"type": "function", "function": tool} for tool in tools]
        try:
            async with self._http.stream(
                "POST",
                self._url,
                json=body,
                headers={"Authorization": f"Bearer {self._key}"},
            ) as response:
                response.raise_for_status()
                content: list[str] = []
                calls: dict[int, dict[str, Any]] = {}
                seen = [False]  # any event, or the [DONE] sentinel, was received
                async for chunk in self._sse(response, seen):
                    if not chunk.get("choices"):
                        continue
                    delta = chunk["choices"][0].get("delta") or {}
                    if delta.get("content"):
                        content.append(delta["content"])
                        yield ("delta", delta["content"])
                    for call in delta.get("tool_calls") or ():
                        target = calls.setdefault(
                            call.get("index", 0),
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if call.get("id"):
                            target["id"] = call["id"]
                        for name in ("name", "arguments"):
                            value = (call.get("function") or {}).get(name)
                            if value:
                                target["function"][name] += value
                if not seen[0]:
                    raise LLMError("unreadable model stream")
        except httpx.HTTPError as exc:
            raise LLMError(f"model request failed ({type(exc).__name__})") from exc
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise LLMError("unreadable model stream") from exc
        yield (
            "reply",
            {
                "content": "".join(content),
                "tool_calls": [calls[i] for i in sorted(calls)],
            },
        )

    async def _sse(
        self, response: httpx.Response, seen: list[bool]
    ) -> AsyncIterator[dict[str, Any]]:
        """The JSON object of every server-sent event, stopping at [DONE]."""
        data: list[str] = []
        async for line in response.aiter_lines():
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                raw, data = "\n".join(data), []
                seen[0] = True
                if raw.strip() == "[DONE]":
                    return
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
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            return ""
