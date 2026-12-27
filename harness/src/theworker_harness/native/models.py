"""Model clients. Each turns our messages into its provider's form and streams the answer back.

Rendering has no state and adds nothing that changes from call to call: the same messages give
the same bytes, which is what keeps a provider's cache valid.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable
from urllib.parse import urlsplit

import httpx

from ..context.messages import Message, Original, ToolCall, message_tokens, tokens
from ..types import TextDelta, ToolSpec, Usage
from .http import Key, ModelError, events, mid_answer

Stop = Literal["end", "tools", "length", "refused"]


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens, which is the same number as micro-dollars per token."""

    input: float
    cached: float
    output: float
    cache_write: float | None = None  # when writing to the cache has its own price

    def cost(self, usage: Usage, written: int = 0) -> int:
        fresh = usage.input_tokens - usage.cached_tokens - written
        write = self.input if self.cache_write is None else self.cache_write
        return round(
            fresh * self.input
            + written * write
            + usage.cached_tokens * self.cached
            + usage.output_tokens * self.output
        )


@dataclass(frozen=True)
class Reply:
    message: Message
    stop: Stop
    usage: Usage
    cost_microusd: int | None = None
    measured: bool = True  # False: the server gave no usage and these are our estimates


class ChatModel(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def priced(self) -> bool: ...

    def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        """Text as it arrives, then exactly one Reply, last. Raises ModelError."""
        ...


@runtime_checkable
class Brief(Protocol):
    def brief(self, max_tokens: int) -> ChatModel:
        """The same model for one short answer. The limit holds for its thinking too, which is off
        where the provider allows that. The settings of the agent's own requests do not raise it."""
        ...

    def capped(self, max_tokens: int) -> ChatModel | None:
        """The same model with a longest answer. Nothing else of a request changes, so that the
        provider finds the start of it in its cache. None: it is set to think longer than that."""
        ...


_LIMITS = {"max_tokens", "max_completion_tokens", "max_output_tokens", "n", "best_of"}


class OpenAICompatible:
    """Chat Completions, as spoken by OpenAI, Sarvam, OpenRouter, Ollama, vLLM and others.

    `extra` is added to every request, for example {"reasoning_effort": "none"}.
    """

    def __init__(
        self,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        *,
        key_env: str | None = "OPENAI_API_KEY",
        price: Price | None = None,
        max_tokens: int = 4096,
        extra: Mapping[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        window: int | None = None,
    ) -> None:
        self.window = window
        self.name = model
        self.price = price
        self.key = Key(key_env) if key_env else None
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._limit = {_limit_field(base_url): max_tokens}
        self._extra = dict(extra or {})
        self._provider = f"openai:{base_url.rstrip('/')}"
        self._transport = transport

    @property
    def priced(self) -> bool:
        return self.price is not None

    def capped(self, max_tokens: int) -> OpenAICompatible:
        short = copy.copy(self)
        short._limit = {name: min(max_tokens, own) for name, own in self._limit.items()}
        short._extra = {k: v for k, v in self._extra.items() if k not in _LIMITS}
        return short

    def brief(self, max_tokens: int) -> OpenAICompatible:
        short = self.capped(max_tokens)
        if short._extra.get("reasoning_effort") not in (None, "none", "minimal"):
            short._extra["reasoning_effort"] = "low"
        return short

    def body(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> dict[str, Any]:
        rendered: list[dict[str, Any]] = [{"role": "system", "content": system}] if system else []
        for message in messages:
            rendered += self._render(message)
        body: dict[str, Any] = {"model": self.name, "messages": rendered}
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": dict(t.schema),
                    },
                }
                for t in tools
            ]
        return {
            **body,
            **self._limit,
            "stream": True,
            "stream_options": {"include_usage": True},
            **self._extra,
        }

    def _render(self, message: Message) -> list[dict[str, Any]]:
        if message.role == "tools":
            return [
                {"role": "tool", "tool_call_id": r.call_id, "content": _result_text(r.text, r.ok)}
                for r in message.results
            ]
        if message.role != "agent":
            return [{"role": "user", "content": _said(message)}]
        if message.original and message.original.provider == self._provider:
            return [message.original.content]
        out: dict[str, Any] = {"role": "assistant", "content": message.text or None}
        if message.calls:
            out["tool_calls"] = [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {
                        "name": c.name,
                        "arguments": json.dumps(dict(c.input), ensure_ascii=False),
                    },
                }
                for c in message.calls
            ]
        return [out]

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        secret = self.key.read() if self.key else ""
        headers = {"authorization": f"Bearer {secret}"} if secret else {}
        text = ""
        parts: dict[int, dict[str, Any]] = {}
        finish: str | None = None
        counted: Mapping[str, Any] | None = None
        async for event in events(
            self._url, self.body(system, messages, tools), headers, secret, self._transport
        ):
            if event.get("error"):
                raise mid_answer(event["error"], secret)
            counted = event.get("usage") or counted
            for choice in event.get("choices") or ():
                delta = choice.get("delta") or {}
                if piece := delta.get("content"):
                    text += piece
                    yield TextDelta(piece)
                for call in delta.get("tool_calls") or ():
                    _merge_call(parts, call)
                finish = choice.get("finish_reason") or finish
        if finish is None:
            raise ModelError(
                "The model's answer broke off before its end. Run it again.", maybe_billed=True
            )
        calls, raw_calls = _calls([parts[i] for i in sorted(parts)])
        # Fields a server adds to a call, such as a signature, go back to it as they came.
        original: dict[str, Any] = {"role": "assistant", "content": text or None}
        if raw_calls:
            original["tool_calls"] = raw_calls
        message = Message(
            "agent", text, calls, original=Original(self._provider, original, bound=False)
        )
        stop: Stop = "tools" if calls else "end"
        if finish == "length":
            stop = "length"
        elif finish == "content_filter":
            stop = "refused"
        if counted is None:
            yield Reply(message, stop, _estimate(system, messages, tools, message), None, False)
            return
        details = counted.get("prompt_tokens_details") or {}
        usage = Usage(
            int(counted.get("prompt_tokens") or 0),
            int(details.get("cached_tokens") or 0),
            int(counted.get("completion_tokens") or 0),
        )
        yield Reply(message, stop, usage, self.price.cost(usage) if self.price else None)


def _limit_field(base_url: str) -> str:
    # OpenAI's reasoning models refuse the older name, and most other servers know only that one.
    host = urlsplit(base_url).hostname
    return "max_completion_tokens" if host == "api.openai.com" else "max_tokens"


def _merge_call(parts: dict[int, dict[str, Any]], delta: Mapping[str, Any]) -> None:
    # Some servers leave out the index and send each call whole.
    index = delta.get("index")
    if index is None:
        index = len(parts)
    call = parts.setdefault(index, {"id": "", "type": "function", "function": {}})
    function = call["function"]
    for key, value in delta.items():
        if key == "function":
            for name, piece in (value or {}).items():
                if name == "arguments" and isinstance(piece, str):
                    function["arguments"] = function.get("arguments", "") + piece
                elif piece is not None:
                    function[name] = piece
        elif key != "index" and value:
            call[key] = value


def _calls(raw: list[dict[str, Any]]) -> tuple[tuple[ToolCall, ...], list[dict[str, Any]]]:
    calls: list[ToolCall] = []
    sent: list[dict[str, Any]] = []
    for number, call in enumerate(raw):
        function = call["function"]
        call_id = call["id"] or f"call_{number}"
        arguments, problem = _arguments(function.get("arguments", ""))
        name = str(function.get("name") or "")
        calls.append(ToolCall(call_id, name, arguments, problem))
        # Some servers refuse a history that holds arguments they cannot parse.
        text = "{}" if problem or not function.get("arguments") else function["arguments"]
        sent.append({**call, "id": call_id, "function": {**function, "arguments": text}})
    return tuple(calls), sent


def _arguments(text: str) -> tuple[dict[str, Any], str]:
    if not text.strip():
        return {}, ""
    try:
        value = json.loads(text)
    except ValueError:
        return {}, f"The arguments were not valid JSON: {text[:200]}"
    if not isinstance(value, dict):
        return {}, "The arguments must be a JSON object."
    return value, ""


class Anthropic:
    """The Messages API over HTTP.

    Thinking blocks go back exactly as they came. `extra` is added to every request, for
    example {"output_config": {"effort": "low"}}.
    """

    VERSION = "2026-10-21"

    def __init__(
        self,
        model: str = "claude-opus-5-6",
        *,
        key_env: str = "ANTHROPIC_API_KEY",
        base_url: str = "https://api.anthropic.com",
        price: Price | None = None,
        max_tokens: int = 32_000,
        extra: Mapping[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        window: int | None = None,
    ) -> None:
        self.window = window
        self.name = model
        self.price = price
        self.key = Key(key_env)
        self._url = base_url.rstrip("/") + "/v1/messages"
        self._max_tokens = max_tokens
        self._extra = dict(extra or {})
        self._transport = transport
        # Caches up to the last block, so the next request finds all before it in the cache.
        self._cache: dict[str, Any] = {"cache_control": {"type": "ephemeral"}}

    @property
    def priced(self) -> bool:
        return self.price is not None

    def capped(self, max_tokens: int) -> Anthropic | None:
        thinks = self._extra.get("thinking")
        budget = thinks.get("budget_tokens") if isinstance(thinks, Mapping) else None
        if isinstance(budget, int) and budget >= max_tokens:
            return None
        return self._shorter(max_tokens)

    def _shorter(self, max_tokens: int) -> Anthropic:
        short = copy.copy(self)
        short._max_tokens = min(max_tokens, self._max_tokens)
        short._extra = {k: v for k, v in self._extra.items() if k not in _LIMITS}
        return short

    def brief(self, max_tokens: int) -> Anthropic:
        short = self._shorter(max_tokens)
        dropped = {"thinking", "cache_control", "output_config"}
        config = dict(short._extra.get("output_config") or {})
        config.pop("effort", None)
        short._extra = {k: v for k, v in short._extra.items() if k not in dropped}
        short._extra |= _still(self.name, config)
        short._cache = {}  # to write to it costs more, and nobody asks the same again
        return short

    def body(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.name,
            "max_tokens": self._max_tokens,
            "stream": True,
            **self._cache,
        }
        if system:
            body["system"] = [{"type": "text", "text": system, **self._cache}]
        if tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": dict(t.schema)}
                for t in tools
            ]
        body["messages"] = [self._render(m) for m in messages]
        return {**body, **self._extra}

    @staticmethod
    def _render(message: Message) -> dict[str, Any]:
        if message.role == "tools":
            return {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.text or "(no output)",
                        "is_error": not r.ok,
                    }
                    for r in message.results
                ],
            }
        if message.role != "agent":
            return {"role": "user", "content": [{"type": "text", "text": _said(message)}]}
        if message.original and message.original.provider == "anthropic":
            return {"role": "assistant", "content": message.original.content}
        blocks: list[dict[str, Any]] = []
        if message.text.strip():
            blocks.append({"type": "text", "text": message.text})
        blocks += [
            {"type": "tool_use", "id": c.id, "name": c.name, "input": dict(c.input)}
            for c in message.calls
        ]
        return {"role": "assistant", "content": blocks}

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        secret = self.key.read()
        headers = {"x-api-key": secret, "anthropic-version": self.VERSION}
        blocks: dict[int, dict[str, Any]] = {}
        arguments: dict[int, str] = {}
        counted: dict[str, int] = {}
        reason: str | None = None
        details: Mapping[str, Any] = {}
        async for event in events(
            self._url, self.body(system, messages, tools), headers, secret, self._transport
        ):
            kind = event.get("type")
            if kind == "error":
                raise mid_answer(event.get("error") or {}, secret)
            if kind == "message_start":
                _count(counted, event["message"].get("usage"))
            elif kind == "content_block_start":
                blocks[event["index"]] = dict(event["content_block"])
            elif kind == "content_block_delta":
                index, delta = event["index"], event["delta"]
                block = blocks[index]
                match delta["type"]:
                    case "text_delta":
                        block["text"] = block.get("text", "") + delta["text"]
                        yield TextDelta(delta["text"])
                    case "thinking_delta":
                        block["thinking"] = block.get("thinking", "") + delta["thinking"]
                    case "signature_delta":
                        block["signature"] = delta["signature"]
                    case "input_json_delta":
                        arguments[index] = arguments.get(index, "") + delta["partial_json"]
            elif kind == "message_delta":
                reason = event["delta"].get("stop_reason") or reason
                details = event["delta"].get("stop_details") or details
                _count(counted, event.get("usage"))
        if reason is None:
            raise ModelError(
                "The model's answer broke off before its end. Run it again.", maybe_billed=True
            )
        if reason == "schema_enforcement_failed":
            raise ModelError(
                "The model could not follow a tool's schema. Run it again.", maybe_billed=True
            )
        calls: list[ToolCall] = []
        for index in sorted(blocks):
            block = blocks[index]
            if block["type"] == "tool_use":
                value, problem = _arguments(arguments.get(index, ""))
                block["input"] = value or block.get("input") or {}
                calls.append(ToolCall(block["id"], block["name"], block["input"], problem))
        content = [blocks[i] for i in sorted(blocks)]
        text = "".join(b.get("text", "") for b in content if b["type"] == "text")
        written = counted.get("cache_creation_input_tokens", 0)
        cached = counted.get("cache_read_input_tokens", 0)
        usage = Usage(
            counted.get("input_tokens", 0) + written + cached,
            cached,
            counted.get("output_tokens", 0),
        )
        stop: Stop = "tools" if calls else "end"
        if reason in ("max_tokens", "model_context_window_exceeded"):
            stop = "length"
        elif reason == "refusal":
            stop = "refused"
            text = text or str(details.get("explanation") or "")
        yield Reply(
            Message("agent", text, tuple(calls), original=Original("anthropic", content)),
            stop,
            usage,
            self.price.cost(usage, written) if self.price else None,
        )


_ALWAYS_THINKS = re.compile(r"fable|mythos|opus-5-[56]|sonnet-5-6")
_CAN_BE_STILL = re.compile(r"haiku-5-5|(opus|sonnet)-5(-\d{8})?$")


def _still(model: str, config: dict[str, Any]) -> dict[str, Any]:
    """The settings with the least thinking that this model takes. Seen in Anthropic's documentation
    in December 2026. A name that is not known gets none, because a wrong one is refused."""
    added: dict[str, Any] = {}
    if _ALWAYS_THINKS.search(model):
        config = {**config, "effort": "low"}
    elif "sonnet-5-5" in model:
        added["thinking"] = {"type": "between_tools"}  # there are no tools, so it is off
    elif _CAN_BE_STILL.search(model):
        added["thinking"] = {"type": "disabled"}
    return added | ({"output_config": config} if config else {})


def _count(into: dict[str, int], usage: Mapping[str, Any] | None) -> None:
    """Counts in later events are running totals, so the newest one stands."""
    for name, value in (usage or {}).items():
        if isinstance(value, int):
            into[name] = value


Step = (
    str
    | ToolCall
    | Sequence[ToolCall]
    | Callable[[str, Sequence[Message], Sequence[ToolSpec]], "str | ToolCall | Sequence[ToolCall]"]
)


class Scripted:
    """Answers from a list, in order, with no network. The same script gives the same run.

    A step is the answer's text, one tool call, several calls, or a function that looks at the
    conversation and returns one of these. Usage is estimated from the text, and what repeats
    the start of the request before it counts as cached.
    """

    def __init__(
        self, steps: Sequence[Step], *, name: str = "scripted", price: Price | None = None
    ) -> None:
        self.name = name
        self.price = price
        self.requests: list[tuple[Message, ...]] = []
        self._steps = list(steps)
        self._at = 0

    def brief(self, max_tokens: int) -> Scripted:
        return self

    capped = brief

    @property
    def priced(self) -> bool:
        return self.price is not None

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        if self._at >= len(self._steps):
            raise ModelError("The script has no more steps.")
        step = self._steps[self._at]
        self._at += 1
        if callable(step) and not isinstance(step, ToolCall):
            step = step(system, messages, tools)
        before = self.requests[-1] if self.requests else ()
        self.requests.append(tuple(messages))
        if isinstance(step, str):
            message = Message("agent", step)
            for word in step.splitlines(keepends=True):
                yield TextDelta(word)
        else:
            message = Message("agent", calls=(step,) if isinstance(step, ToolCall) else tuple(step))
        usage = _estimate(system, messages, tools, message)
        fixed = usage.input_tokens - sum(map(message_tokens, messages))
        same = 0
        for old, new in zip(before, messages, strict=False):
            if old != new:
                break
            same += message_tokens(new)
        usage = Usage(usage.input_tokens, fixed + same if before else 0, usage.output_tokens)
        yield Reply(
            message,
            "tools" if message.calls else "end",
            usage,
            self.price.cost(usage) if self.price else None,
        )


def _estimate(
    system: str, messages: Sequence[Message], tools: Sequence[ToolSpec], answer: Message
) -> Usage:
    fixed = tokens(system) + sum(
        tokens(t.name + t.description + json.dumps(dict(t.schema))) for t in tools
    )
    return Usage(fixed + sum(map(message_tokens, messages)), 0, message_tokens(answer))


def _said(message: Message) -> str:
    return f"[Note from the harness] {message.text}" if message.role == "harness" else message.text


def _result_text(text: str, ok: bool) -> str:
    return text if ok else f"Error: {text}"
