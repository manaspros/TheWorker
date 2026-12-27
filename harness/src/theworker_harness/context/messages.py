"""One conversation in a form no provider owns. Each model client renders it its own way."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["person", "harness", "agent", "tools"]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: Mapping[str, Any]
    problem: str = ""  # why the arguments could not be read


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    text: str
    ok: bool = True


@dataclass(frozen=True)
class Original:
    """What the provider sent, to be sent back unchanged. Only the same provider reads it."""

    provider: str
    content: Any
    bound: bool = True  # valid only behind the exact messages it was made with


@dataclass(frozen=True)
class Message:
    role: Role
    text: str = ""
    calls: tuple[ToolCall, ...] = ()
    results: tuple[ToolResult, ...] = ()
    original: Original | None = field(default=None, compare=False)


def tokens(text: str) -> int:
    """A rough count for limits and displays. Bills come from the provider's own numbers."""
    return math.ceil(len(text.encode("utf-8", "replace")) / 4)


_LETTERS = re.compile(rb"[A-Za-z]+")
_SPACES = re.compile(rb" +")


def most_tokens(text: str) -> int:
    """A count that no usual tokenizer passes, for what a request can cost at the most. Two letters
    of a word share a token at least, a space belongs to the word after it, and every other byte
    counts as one."""
    data = text.encode("utf-8", "replace")
    saved = sum(len(run) // 2 for run in _LETTERS.findall(data))
    return len(data) - saved - sum(len(run) - len(run) // 4 for run in _SPACES.findall(data))


def message_tokens(message: Message) -> int:
    parts = [message.text, *(r.text for r in message.results)]
    parts += [f"{c.name}{json.dumps(dict(c.input), ensure_ascii=False)}" for c in message.calls]
    return sum(tokens(p) for p in parts) + 4


def to_json(message: Message) -> dict[str, Any]:
    out: dict[str, Any] = {"role": message.role, "text": message.text}
    if message.calls:
        out["calls"] = [
            {"id": c.id, "name": c.name, "input": dict(c.input), "problem": c.problem}
            for c in message.calls
        ]
    if message.results:
        out["results"] = [
            {"call_id": r.call_id, "text": r.text, "ok": r.ok} for r in message.results
        ]
    if message.original:
        out["original"] = {
            "provider": message.original.provider,
            "content": message.original.content,
            "bound": message.original.bound,
        }
    return out


def from_json(data: Mapping[str, Any]) -> Message:
    original = data.get("original")
    return Message(
        role=data["role"],
        text=data["text"],
        calls=tuple(ToolCall(**c) for c in data.get("calls", ())),
        results=tuple(ToolResult(**r) for r in data.get("results", ())),
        original=Original(**original) if original else None,
    )
