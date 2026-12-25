"""Keys never leave the engine layer: not in text, tool calls, output, errors or notes.

Two nets. The exact values of variables whose name says they hold a secret, from this process
and from what an engine was given. And the common shapes of keys, for one an engine read from a
file. A key the harness has never seen, in a shape not listed here, gets through.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import AsyncGenerator, AsyncIterator, Iterable, Iterator, Mapping
from contextlib import aclosing
from dataclasses import replace
from typing import Any

from ..types import EngineEvent, Finished, Note, Started, TextDelta, ToolFinished, ToolStarted

HIDDEN = "[hidden]"
_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL", re.IGNORECASE)
_SHORTEST = 8
# Text comes from services and engines, so every pattern here must take linear time. A match may not
# start at many places and look at the same characters again from each. Where one pattern cannot do
# that, `_hide_word`, `_jwts` and `_pem_blocks` use several.
_SK = r"(?:sk|rk)[-_][A-Za-z0-9_\-]{16,}"  # OpenAI, Anthropic, Stripe, Sarvam: with a digit in it
_FIXED = (
    r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_\-]{20,}"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_\-]{35}"
    r"|xox[abprs]-[A-Za-z0-9\-]{10,}"
    r"|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{36}"
)
_WORDS = re.compile(rf"(?<![A-Za-z0-9])(?:(?P<sk>{_SK})|{_FIXED})")
_OTHER_WORDS = re.compile(rf"(?<![A-Za-z0-9])(?:{_FIXED})")
# A JWT is found by its second part, because each run of letters has one dot after it.
_JWT_PAYLOAD = re.compile(r"\.eyJ[A-Za-z0-9_\-]{8,}+")
_JWT_HEADER = re.compile(r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_\-]{8,}+")
_JWT_SIGNATURE = re.compile(r"\.[A-Za-z0-9_\-]*+")
_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_PEM_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
_BEARER = re.compile(r"(\b[Bb]earer\s++)(?=[A-Za-z_\-.~+/]*+\d)[A-Za-z0-9_\-.~+/]{20,}+=*+")
_OPEN_BEARER = re.compile(r"\b[Bb]earer\s++$")
# Longer than the keys above get, so what is this far from a cut was seen whole.
_MARGIN = 16_384
_HOLD_LIMIT = _MARGIN
_HOLD_KEPT = 1_024
_KEY_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-.~+/="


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
        text = _without(text, _pem_blocks(text))
        text = _without(text, _jwts(text))
        return _BEARER.sub(rf"\g<1>{HIDDEN}", _WORDS.sub(_hide_word, text))

    def ends(self, text: str, size: int) -> tuple[str, str, int]:
        """The first and last `size` characters, cleaned, and how many were left out between them.

        For text of any length: most of it is not looked at. A key that the cut goes through would
        not be recognised, so some more is cleaned than is given back.
        """
        margin = max(_MARGIN, *map(len, self._values), 0)
        if len(text) <= 2 * (size + margin):
            whole = self.text(text)
            if len(whole) <= 2 * size:
                return whole, "", 0
            return whole[:size], whole[-size:], len(whole) - 2 * size
        first, last = text[: size + margin], text[-size - margin :]
        # One word longer than the margin could be a key of any length, so none of it is given.
        before, behind = first.rstrip(_KEY_CHARS), last.lstrip(_KEY_CHARS)
        if len(first) - len(before) > margin:
            first = self.text(before)[:size]
        else:  # what is dropped here was at least as long before it was cleaned
            first = self.text(first)[:-margin][:size]
        if len(last) - len(behind) > margin:
            last = self.text(behind)[-size:]
        else:
            last = self.text(last)[margin:][-size:]
        return first, last, len(text) - 2 * size

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, Mapping):
            return self._mapping(value)
        if isinstance(value, list | tuple):
            return [self.value(item) for item in value]
        return value

    def _mapping(self, value: Mapping[Any, Any]) -> dict[Any, Any]:
        """Names that became the same are numbered, so that no entry is lost."""
        cleaned: dict[Any, Any] = {}
        seen: dict[Any, int] = {}
        for key, item in value.items():
            name = plain = self.value(key)
            while name in cleaned:
                seen[plain] = seen.get(plain, 1) + 1
                name = f"{plain} ({seen[plain]})"
            cleaned[name] = self.value(item)
        return cleaned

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
        for start, stop in _pem_blocks(held):
            if start < cut < stop:
                cut = start
        begin = held.rfind("-----BEGIN ")
        end = held.find("-----END ", begin)
        if begin >= 0 and (end < 0 or "-----" not in held[end + 9 :]):
            cut = min(cut, begin)
        for value in self._redactor._values:  # a value with spaces in it
            if any(c.isspace() for c in value):
                cut -= _begun(held[max(0, cut - len(value) + 1) : cut], value)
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


def _without(text: str, spans: Iterable[tuple[int, int]]) -> str:
    parts, at = [], 0
    for start, stop in spans:
        parts += [text[at:start], HIDDEN]
        at = stop
    return "".join([*parts, text[at:]]) if at else text


def _hide_word(match: re.Match[str]) -> str:
    word = match.group()
    if match["sk"] is None or any(c.isdigit() for c in word):
        return HIDDEN
    return _OTHER_WORDS.sub(HIDDEN, word)  # such as sk-learn-compatible-estimators


def _jwts(text: str) -> Iterator[tuple[int, int]]:
    """Hidden without its signature too: what it says can be private."""
    headers = _JWT_HEADER.finditer(text)
    header = next(headers, None)
    after = 0
    for payload in _JWT_PAYLOAD.finditer(text):
        while header is not None and (header.end() < payload.start() or header.start() < after):
            header = next(headers, None)
        if header is None:
            return
        if header.end() == payload.start():
            signature = _JWT_SIGNATURE.match(text, payload.end())
            after = signature.end() if signature else payload.end()
            yield header.start(), after


def _pem_blocks(text: str) -> Iterator[tuple[int, int]]:
    """No quote inside, so that a match cannot run from one JSON string into the next."""
    ends = _PEM_END.finditer(text)
    end = next(ends, None)
    quote = after = 0
    for begin in _PEM_BEGIN.finditer(text):
        while end is not None and end.start() < begin.end():
            end = next(ends, None)
        if end is None:
            return
        if begin.start() < after:
            continue
        if 0 <= quote < begin.end():
            quote = text.find('"', begin.end())
        if quote < 0 or quote > end.start():
            after = end.end()
            yield begin.start(), after


def _begun(tail: str, value: str) -> int:
    """How many characters at the end of `tail` are the beginning of `value`."""
    at = tail.find(value[0])
    while at >= 0:
        if value.startswith(tail[at:]):
            return len(tail) - at
        at = tail.find(value[0], at + 1)
    return 0


def _could_be_a_secret(value: str) -> bool:
    # A count such as MAX_TOKENS, or a path such as SSH_KEY_PATH, is not one.
    if len(value) < _SHORTEST or value.isdigit():
        return False
    return not (os.path.isabs(value) and os.path.exists(value))
