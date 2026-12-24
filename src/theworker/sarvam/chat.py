"""Sarvam 105B, called directly. Token Factory models share the endpoint and this client.

Docs: api-reference/chat/chat-completions-v2
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from theworker.sarvam import prices
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.tools import Tool, by_name, run_tool
from theworker.sarvam.transport import API, Bill, Json, Transport

URL = f"{API}/v2/chat/completions"
MODEL = "sarvam-105b"


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int = 0


@dataclass(frozen=True)
class JsonReply:
    data: Any
    usage: Usage
    request_id: str | None


@dataclass(frozen=True)
class TextReply:
    text: str
    usage: Usage
    request_id: str | None


@dataclass(frozen=True)
class LoopReply:
    text: str
    tools_used: tuple[str, ...]
    tokens: int
    # DONE, or the cap that ended the loop: STEP_CAP, TOKEN_CAP, TIME_CAP.
    ended: str
    request_ids: tuple[str, ...]


class UnusableJson(BadReply):
    """The model answered and was billed, but not with JSON. A token count still needs `usage`."""

    def __init__(self, code: str, usage: Usage, request_id: str | None) -> None:
        super().__init__(code, status=200, request_id=request_id)
        self.usage = usage


class Chat:
    def __init__(self, transport: Transport, model: str = MODEL, product: str = "chat") -> None:
        if model not in prices.CHAT:
            raise BadInput("NO_PRICE_FOR_MODEL")
        self._transport = transport
        self._product = product
        self.model = model

    def complete_json(
        self,
        system: str,
        user: str,
        schema: Json,
        max_tokens: int,
        *,
        purpose: str = "COMPLETE_JSON",
    ) -> JsonReply:
        """Raises UnusableJson if the reply was cut off or is not JSON. The caller validates it."""
        wanted = {"name": "reply", "strict": True, "schema": schema}
        message, usage, request_id, finish = self._send(
            _messages(system, user),
            max_tokens,
            purpose,
            response_format={"type": "json_schema", "json_schema": wanted},
        )
        if finish == "length":
            raise UnusableJson("CUT_OFF", usage, request_id)
        try:
            data = json.loads(message.get("content") or "")
        except (ValueError, TypeError):
            raise UnusableJson("NOT_JSON", usage, request_id) from None
        return JsonReply(data, usage, request_id)

    def complete_text(
        self, system: str, user: str, max_tokens: int, *, purpose: str, temperature: float = 0.6
    ) -> TextReply:
        message, usage, request_id, _ = self._send(
            _messages(system, user), max_tokens, purpose, temperature=temperature
        )
        text = (message.get("content") or "").strip()
        if not text:
            raise BadReply("EMPTY_REPLY", status=200, request_id=request_id)
        return TextReply(text, usage, request_id)

    def run_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[Tool],
        *,
        purpose: str,
        max_steps: int = 6,
        max_tokens: int = 400,
        token_cap: int = 20_000,
        seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> LoopReply:
        known = by_name(tools)
        messages = _messages(system, user)
        offered = [{"type": "function", "function": t.spec.declaration()} for t in tools]
        stop_at = clock() + seconds
        used: list[str] = []
        request_ids: list[str] = []
        tokens = 0

        def ended(why: str, text: str = "") -> LoopReply:
            return LoopReply(text, tuple(used), tokens, why, tuple(request_ids))

        for _ in range(max_steps):
            if clock() >= stop_at:
                return ended("TIME_CAP")
            if tokens >= token_cap:
                return ended("TOKEN_CAP")
            message, usage, request_id, _finish = self._send(
                messages, max_tokens, purpose, tools=offered, parallel_tool_calls=False
            )
            tokens += usage.prompt_tokens + usage.completion_tokens
            if request_id:
                request_ids.append(request_id)
            calls = message.get("tool_calls") or []
            if not calls:
                return ended("DONE", (message.get("content") or "").strip())
            messages.append(
                {"role": "assistant", "content": message.get("content"), "tool_calls": calls}
            )
            for call in calls:
                try:
                    name, raw = call["function"]["name"], call["function"]["arguments"]
                    call_id = call["id"]
                except (KeyError, TypeError):
                    raise BadReply("BAD_TOOL_CALL", status=200, request_id=request_id) from None
                output, _ok = run_tool(known, name, raw)
                used.append(name if name in known else "UNKNOWN_TOOL")
                messages.append({"role": "tool", "tool_call_id": call_id, "content": output})
        return ended("STEP_CAP")

    def _send(
        self, messages: list[Json], max_tokens: int, purpose: str, **options: Any
    ) -> tuple[Json, Usage, str | None, str]:
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            # Said out loud: left out or null, the model may reason, and that is billed as output.
            "reasoning_effort": "none",
            "temperature": 0,
            **options,
        }
        price = prices.CHAT[self.model]
        most = prices.most_tokens(json.dumps(body, ensure_ascii=False))

        def actual(reply: Json) -> Any:
            u = _usage(reply)
            return price.cost(u.prompt_tokens, u.completion_tokens, u.cached_tokens)

        bill = Bill(self._product, self.model, purpose, price.cost(most, max_tokens), actual)
        reply = self._transport.paid(bill, "POST", URL, json=body)
        try:
            choice = reply.body["choices"][0]
            message = choice["message"]
            usage = _usage(reply.body)
            finish = str(choice["finish_reason"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise BadReply("NO_CHOICE", status=200, request_id=reply.request_id) from None
        if not isinstance(message, dict):
            raise BadReply("NO_CHOICE", status=200, request_id=reply.request_id)
        return message, usage, reply.request_id, finish


def _messages(system: str, user: str) -> list[Json]:
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _usage(body: Json) -> Usage:
    raw = body["usage"]
    # The docs say this object is null on a cache miss.
    cached = (raw.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return Usage(int(raw["prompt_tokens"]), int(raw["completion_tokens"]), int(cached))
