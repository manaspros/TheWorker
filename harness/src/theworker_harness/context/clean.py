"""Keys are hidden before anything is stored or sent to a model.

What a key looks like is decided by `engines.redact`. Files are hidden line by line, so that line
numbers and quotes stay true.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from ..engines.redact import HIDDEN as HIDDEN
from ..engines.redact import Redactor
from .messages import Message, ToolCall, ToolResult

_key_variables: set[str] = set()


def hide_variable(name: str) -> None:
    """Treat this environment variable as a key, whatever its name looks like."""
    _key_variables.add(name)


def redactor() -> Redactor:
    named = {f"KEY {name}": os.environ.get(name, "") for name in _key_variables}
    return _redactor(frozenset(os.environ.items()), frozenset(named.items()))


@lru_cache(maxsize=1)
def _redactor(_own: frozenset[tuple[str, str]], named: frozenset[tuple[str, str]]) -> Redactor:
    return Redactor(dict(named))


def text(given: str) -> str:
    return redactor().text(given)


def value(given: Any) -> Any:
    return redactor().value(given)


def lines(given: str) -> str:
    """As `text`, but a key of several lines is hidden on each of them: the line count stays."""
    cleaned = text(given)
    if cleaned.count("\n") == given.count("\n"):
        return cleaned
    first, *others = cleaned.split(HIDDEN)
    out, at = [first], len(first)
    for number, piece in enumerate(others, 1):
        last = number == len(others)
        there = len(given) - len(piece) if last else given.find(piece, at + 1)
        out += ["\n".join([HIDDEN] * (given.count("\n", at, there) + 1)), piece]
        at = there + len(piece)
    return "".join(out)


def has_key(given: str) -> bool:
    return text(given) != given


def message(given: Message) -> Message:
    """The same object if it holds no key: signed thinking must go back byte for byte."""
    cleaned = Message(
        given.role,
        text(given.text),
        tuple(ToolCall(c.id, c.name, value(c.input), text(c.problem)) for c in given.calls),
        tuple(ToolResult(r.call_id, text(r.text), r.ok) for r in given.results),
    )
    original = given.original
    if cleaned == given and (original is None or value(original.content) == original.content):
        return given
    return cleaned


def stands(quote: str, there: str) -> bool:
    """Whether a stored quote is in these lines, where either may hide a key the other shows.

    The process that checks a quote may know other keys than the one that stored it.
    """
    first, *others = lines(quote).split(HIDDEN)
    at = there.find(first)
    end = at + len(first)
    for piece in others:
        if at < 0:
            break
        at = there.find(piece, end + 1)
        end = at + len(piece)
    return at >= 0
