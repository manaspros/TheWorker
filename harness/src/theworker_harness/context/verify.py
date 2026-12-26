"""Quotes are checked against the file by code. Nothing a model or a file says can pass a check."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Literal

from ..types import Evidence, ToolError
from . import clean
from .workspace import TextFile, read_text

State = Literal["ok", "stale", "wrong", "missing"]

MAX_QUOTE_LINES = 20
MAX_QUOTE_CHARS = 2_000
_LEAST_CHARS = 4


class QuoteError(ToolError):
    """The quote is not in the file."""


def check(evidence: Evidence, workspace: Path, seen: dict[str, str | None] | None = None) -> State:
    """Whether the evidence still holds in the file as it is now. `seen` keeps the hash of each file
    for the next call, so that a file that has changed is read once and not for each finding."""
    if seen is not None and evidence.path in seen:
        known = seen[evidence.path]
        if known != evidence.file_sha256:
            return "missing" if known is None else "stale"
    try:
        file = read_text(workspace, evidence.path)
    except ToolError:
        file = None
    if seen is not None:
        seen[evidence.path] = None if file is None else file.sha256
    if file is None:
        return "missing"
    if file.sha256 != evidence.file_sha256:
        return "stale"
    lines = "\n".join(file.lines[evidence.start - 1 : evidence.end])
    return "ok" if clean.stands(evidence.quote, lines) else "wrong"


def prove(workspace: Path, path: str, start: int, quote: str) -> Evidence:
    """Find the quote in the file and return the file's own text as evidence.

    `start` is where the model says it is. Models miscount lines, so a quote that is in exactly
    one other place gets its line numbers from the file. A quote that is nowhere is refused.
    """
    file = read_text(workspace, path)
    quote = clean.lines(quote)
    wanted = [_plain(line) for line in quote.strip().split("\n")]
    if sum(len(line) for line in wanted) < _LEAST_CHARS:
        raise QuoteError(f"The quote {quote!r} is too short. Quote whole lines of {file.path}.")
    if len(wanted) > MAX_QUOTE_LINES or len(quote) > MAX_QUOTE_CHARS:
        raise QuoteError(f"Quote at most {MAX_QUOTE_LINES} lines of {file.path}.")
    places = [i for i in range(len(file.lines) - len(wanted) + 1) if _matches(file, i, wanted)]
    if start - 1 in places:
        first = start - 1
    elif len(places) == 1:
        first = places[0]
    elif places:
        shown = ", ".join(str(p + 1) for p in places[:5])
        raise QuoteError(f"That quote is on several lines of {file.path} ({shown}). Say which.")
    else:
        raise QuoteError(f"That quote is not in {file.path}. Copy the line exactly.")
    return lines_of(file, first + 1, first + len(wanted), quote.strip())


def lines_of(file: TextFile, start: int, end: int, part: str = "") -> Evidence:
    """Whole lines, or only `part` of them when the lines are very long."""
    whole = "\n".join(file.lines[start - 1 : end])
    quote = whole if len(whole) <= MAX_QUOTE_CHARS else part or whole[:MAX_QUOTE_CHARS]
    if quote not in whole:
        raise QuoteError(f"That quote is not in {file.path}. Copy the line exactly.")
    return Evidence(path=file.path, start=start, end=end, quote=quote, file_sha256=file.sha256)


def _plain(line: str) -> str:
    return unicodedata.normalize("NFC", line).strip()


def _matches(file: TextFile, at: int, wanted: list[str]) -> bool:
    for offset, line in enumerate(wanted):
        there = _plain(file.lines[at + offset])
        if line not in there or (not line and there):
            return False
    return True
