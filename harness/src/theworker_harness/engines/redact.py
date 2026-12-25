"""Keys never leave the engine layer: not in text, tool calls, output, errors or notes.

Two nets. The exact values of variables whose name says they hold a secret, from this process
and from what an engine was given. And the common shapes of keys, for one an engine read from a
file. A key the harness has never seen, in a shape not listed here, gets through.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import aclosing
from dataclasses import replace
from typing import Any

from ..types import EngineEvent, Finished, Note, Started, TextDelta, ToolFinished, ToolStarted

HIDDEN = "[hidden]"
_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.IGNORECASE)
_SHORTEST = 8
_SHAPES = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"(?:sk|rk)[-_](?=[A-Za-z_\-]*\d)[A-Za-z0-9_\-]{16,}"  # OpenAI, Anthropic, Stripe, Sarvam
    r"|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_\-]{20,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_\-]{35}"
    r"|xox[abprs]-[A-Za-z0-9\-]{10,}"
    r"|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{36}"
    r"|eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"
    r")"
    # No quote inside, so that a match cannot run from one JSON string into the next.
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[^\"]*?-----END [A-Z ]*PRIVATE KEY-----"
)
_BEARER = re.compile(r"(\b[Bb]earer\s+)(?=[A-Za-z_\-.~+/]*\d)[A-Za-z0-9_\-.~+/]{20,}=*")
_OPEN_BEARER = re.compile(r"\b[Bb]earer\s+$")
_HOLD_LIMIT = 8_192
_HOLD_KEPT = 1_024


class Redactor:
    def __init__(self, *environments: Mapping[str, str]) -> None:
        """`environments` are what engines were given; this process's own is always included."""
        values = {
            value.strip()
            for env in (os.environ, *environments)
            for name, value in env.items()
            if _SECRET_NAME.search(name) and _could_be_a_secret(value.strip())
        }
        # A JSON line holds the escaped form.
        values |= {json.dumps(value)[1:-1] for value in values}
        self._values = sorted(values, key=len, reverse=True)

    def text(self, text: str) -> str:
        for value in self._values:
            text = text.replace(value, HIDDEN)
        return _BEARER.sub(rf"\g<1>{HIDDEN}", _SHAPES.sub(HIDDEN, text))

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            return {self.value(key): self.value(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.value(item) for item in value]
        return value

    def event(self, event: EngineEvent) -> EngineEvent:
        match event:
            case TextDelta(text):
                return TextDelta(self.text(text))
            case ToolStarted():
                return replace(event, input=self.value(event.input))
            case ToolFinished():
                return replace(event, output=self.text(event.output))
            case Note():
                return replace(event, data=self.value(event.data))
            case Finished():
                error = None if event.error is None else self.text(event.error)
                return replace(event, text=self.text(event.text), error=error)
            case Started():
                return event


class TextGate:
    """Cleans events one by one. Text arrives in pieces that can split a key, so the last,
    unfinished word is held until a space, a tool call or the finish."""

    def __init__(self, redactor: Redactor) -> None:
        self._redactor = redactor
        self._held = ""

    def push(self, event: EngineEvent) -> list[EngineEvent]:
        if isinstance(event, TextDelta):
            self._held += event.text
            return self._release()
        if isinstance(event, Note):  # may come between two pieces of one word
            return [self._redactor.event(event)]
        return [*self.flush(), self._redactor.event(event)]

    def flush(self) -> list[EngineEvent]:
        """What is still held: call at the end of a stream."""
        held, self._held = self._held, ""
        return [TextDelta(self._redactor.text(held))] if held else []

    def _release(self) -> list[EngineEvent]:
        cut = self._safe_cut()
        out, self._held = self._redactor.text(self._held[:cut]), self._held[cut:]
        if len(self._held) > _HOLD_LIMIT:
            cleaned = self._redactor.text(self._held)
            out, self._held = out + cleaned[:-_HOLD_KEPT], cleaned[-_HOLD_KEPT:]
        return [TextDelta(out)] if out else []

    def _safe_cut(self) -> int:
        """Up to where no key can still be arriving."""
        held = self._held
        cut = max(held.rfind(space) for space in " \n\t\r") + 1
        if bearer := _OPEN_BEARER.search(held[:cut]):
            cut = bearer.start()
        # A key with spaces in it (a PEM block) must not be split by the cut.
        for match in _SHAPES.finditer(held):
            if match.start() < cut < match.end():
                cut = match.start()
        begin = held.rfind("-----BEGIN ")
        end = held.find("-----END ", begin)
        if begin >= 0 and (end < 0 or "-----" not in held[end + 9 :]):
            cut = min(cut, begin)
        for value in self._redactor._values:  # a value with spaces in it
            if any(c.isspace() for c in value):
                for size in range(min(len(value) - 1, cut), 0, -1):
                    if held[:cut].endswith(value[:size]):
                        cut -= size
                        break
        return cut


async def redacted(
    events: AsyncIterator[EngineEvent], redactor: Redactor | None = None
) -> AsyncGenerator[EngineEvent, None]:
    """The events of any engine, cleaned. Closing this closes `events`."""
    gate = TextGate(redactor or Redactor())
    async with aclosing(events) as source:  # type: ignore[type-var]
        async for event in source:
            for cleaned in gate.push(event):
                yield cleaned
        for cleaned in gate.flush():
            yield cleaned


def _could_be_a_secret(value: str) -> bool:
    # A count such as MAX_TOKENS, or a path such as SSH_KEY_PATH, is not one.
    if len(value) < _SHORTEST or value.isdigit():
        return False
    return not (os.path.isabs(value) and os.path.exists(value))
