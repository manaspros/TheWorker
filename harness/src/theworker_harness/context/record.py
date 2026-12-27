"""What an agent was told, said and did, made by code from what is stored about it.

One builder serves every source: our own log, and the session files of Claude Code and Codex. A
step is one tool call, counted from the start. Words belong to the step before them. What a tool
gave back, what it wrote and what the model thought are left out: that is most of the text, it can
be read again where it came from, and it is where other people's words are.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from . import clean
from .messages import tokens
from .search import words

Kind = Literal["told", "said", "did"]
MAX_TOKENS = 30_000  # of a record that a model reads
_PIECE = 1_500  # characters; a longer text becomes several lines, so that a part can be chosen
_LINE = 300  # characters of one tool call
_SHORTEST = 12  # characters of a quote that proves something
_SLACK_S = 0.5  # a log may be this much behind the file system
_TOLD_SHARE = 0.4

# What says in a few words what a call was about. The first that is there is shown.
_ABOUT = (
    "file_path",
    "notebook_path",
    "command",
    "pattern",
    "query",
    "question",
    "url",
    "path",
    "description",
    "goal",
    "reason",
    "skill",
)
_WRITES = {"Edit", "Write", "MultiEdit", "NotebookEdit", "write_file", "edit_file", "file_change"}
_PATHS = ("file_path", "notebook_path", "path")
_OURS = ("mcp__worker__", "mcp__worker-ask__")


@dataclass(frozen=True)
class Line:
    step: int
    kind: Kind
    text: str
    at: datetime | None = None


@dataclass(frozen=True)
class Quote:
    """Words that code found in the record, as they stand there."""

    step: int
    kind: Kind
    text: str


@dataclass(frozen=True)
class _Touched:
    at: datetime | None
    wrote: bool
    open: bool


@dataclass
class Record:
    lines: list[Line]
    steps: int
    last_at: datetime | None
    open_tool: str | None  # a call that has not ended
    connections: bool  # it used a tool of another service
    _touched: dict[str, _Touched] = field(repr=False, default_factory=dict)

    @property
    def last_said(self) -> str:
        """Its newest words, put together again if they were long."""
        said = [line for line in self.lines if line.kind == "said"]
        if not said:
            return ""
        found: list[str] = []
        for line in reversed(self.lines):
            if line.kind == "said" and line.step == said[-1].step:
                found.append(line.text)
            elif found:
                break
        return "\n".join(reversed(found))

    def view(self, question: str, room: int) -> str:
        """The record for a reader, in at most `room` tokens: what it was told, then the lines that
        share words with the question, then the newest ones."""
        shown = [_shown(line) for line in self.lines]
        cost = [tokens(text) + 1 for text in shown]
        gap = tokens(_gap(len(shown))) + 1
        asked = [w.casefold() for w in words(question)]
        near = [
            sum(w in line.text.casefold() for w in asked) if line.kind != "told" else 0
            for line in self.lines
        ]
        newest = range(len(shown) - 1, -1, -1)
        kept: set[int] = set()
        left = room - gap

        def take(numbers: Iterable[int], most: float) -> None:
            nonlocal left
            used = 0
            for n in numbers:
                need = cost[n] + gap  # a line that stands alone brings a note of a gap with it
                if n in kept or need > left or used + need > most:
                    continue
                kept.add(n)
                left -= need
                used += need

        if sum(cost) <= room:
            kept = set(range(len(shown)))
        else:
            told = [n for n, line in enumerate(self.lines) if line.kind == "told"]
            take([*told[:1], *reversed(told[1:])], room * _TOLD_SHARE)
            take(newest, room * 0.2)
            take(sorted((n for n in newest if near[n]), key=lambda n: -near[n]), room)
            take(newest, room)
        out: list[str] = []
        before = -1
        for n in sorted(kept):
            if n > before + 1:
                out.append(_gap(n - before - 1))
            out.append(shown[n])
            before = n
        if len(shown) > before + 1:
            out.append(_gap(len(shown) - before - 1))
        return "\n".join(out)

    def quoted(self, step: int, quote: str) -> Quote | None:
        """The quote, if these words stand in the record at this step. Spaces and line ends do not
        count. A few letters prove nothing, unless they are a whole line."""
        wanted = _plain(quote)
        if not wanted:
            return None
        for kind in ("said", "told", "did"):
            there = [_plain(x.text) for x in self.lines if x.step == step and x.kind == kind]
            whole = wanted in there
            if whole or (len(wanted) >= _SHORTEST and wanted in " ".join(there)):
                return Quote(step, kind, " ".join(quote.split()))
        return None

    def found(self, quote: str) -> Quote | None:
        """The newest line that holds these words, by the same rules as `quoted`."""
        wanted = _plain(quote)
        for line in reversed(self.lines) if wanted else ():
            there = _plain(line.text)
            if wanted == there or (len(wanted) >= _SHORTEST and wanted in there):
                return Quote(line.step, line.kind, " ".join(quote.split()))
        return None

    def wrote(self, folder: Path) -> list[str]:
        """Files in the folder that it wrote with a tool that names them. A command may have
        written others."""
        inside = self._inside(folder)
        return sorted(name for name, touched in inside.items() if touched.wrote)

    def changed(self, folder: Path) -> list[str]:
        """Files in the folder that it read or wrote, and that are different since. Somebody else
        changed them, or a command of its own did."""
        found = []
        for name, touched in sorted(self._inside(folder).items()):
            if touched.at is None or touched.open:
                continue
            try:
                state = (folder / name).stat()
            except FileNotFoundError:
                found.append(f"{name} (not there any more)")
                continue
            except (OSError, ValueError):  # ValueError: no file can have this name
                continue
            if state.st_mtime > touched.at.timestamp() + _SLACK_S:
                found.append(name)
        return found

    def _inside(self, folder: Path) -> dict[str, _Touched]:
        """By name in the folder. A path that leads out of it is never looked at."""
        root = os.path.abspath(folder)
        found: dict[str, _Touched] = {}
        for path, touched in self._touched.items():
            whole = os.path.normpath(os.path.join(root, path))
            try:
                name = os.path.relpath(whole, root)
            except ValueError:  # another drive
                continue
            if name == "." or name.split(os.sep)[0] == ".." or os.path.isabs(name):
                continue
            name = name.replace(os.sep, "/")
            before = found.get(name)
            found[name] = _Touched(
                touched.at, touched.wrote or (before is not None and before.wrote), touched.open
            )
        return found


class Builder:
    """Call these in the order in which things happened."""

    def __init__(self) -> None:
        self._lines: list[Line] = []
        self._steps = 0
        self._last: datetime | None = None
        self._open: dict[str, tuple[str, list[str]]] = {}
        self._connections = False
        self._touched: dict[str, _Touched] = {}

    def told(self, text: str, at: datetime | None) -> None:
        self._add("told", text, at)

    def said(self, text: str, at: datetime | None) -> None:
        self._add("said", text, at)

    def started(self, id_: str, name: str, given: Mapping[str, Any], at: datetime | None) -> None:
        self._steps += 1
        if (
            name.startswith("mcp__") and not name.startswith(_OURS)
        ) or "mcpresource" in name.lower():
            self._connections = True
        paths = _paths(given)
        about = ", ".join(paths) if name == "file_change" else _about(given)
        # One line, whatever is in a name or a path: a line of its own could pass for one of ours.
        text = " ".join(clean.text(f"{name}: {about}" if about else name).split())
        self._add("did", _cut(text), at)
        self._open[id_] = (_cut(text), paths)
        for path in paths:
            before = self._touched.get(path)
            wrote = name in _WRITES or (before is not None and before.wrote)
            self._touched[path] = _Touched(at, wrote, True)

    def finished(self, id_: str, at: datetime | None, ok: bool = True) -> None:
        _, paths = self._open.pop(id_, ("", []))
        self._last = at or self._last
        for path in paths:
            if ok:
                self._touched[path] = _Touched(at, self._touched[path].wrote, False)
            else:
                self._touched.pop(path, None)

    def ended(self) -> None:
        """The run is over, so no call of it is still open."""
        for id_ in list(self._open):
            self.finished(id_, None)

    def uses_connections(self) -> None:
        self._connections = True

    def record(self) -> Record:
        last = next(reversed(self._open.values()), None)
        return Record(
            list(self._lines),
            self._steps,
            self._last,
            last[0] if last else None,
            self._connections,
            dict(self._touched),
        )

    def _add(self, kind: Kind, text: str, at: datetime | None) -> None:
        self._last = at or self._last
        text = text if kind == "did" else clean.text(text)
        for piece in _pieces(text.strip()):
            self._lines.append(Line(self._steps, kind, piece, at))


def _about(given: Mapping[str, Any]) -> str:
    for key in _ABOUT:
        value = given.get(key)
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            value = " ".join(value)
        if isinstance(value, str) and value.strip():
            where = given.get("path")
            inside = key in ("pattern", "query") and isinstance(where, str) and where
            return " ".join(value.split()) + (f" in {where}" if inside else "")
    return ""


def _paths(given: Mapping[str, Any]) -> list[str]:
    changes = given.get("changes")
    if isinstance(changes, list):
        return [
            c["path"] for c in changes if isinstance(c, dict) and isinstance(c.get("path"), str)
        ]
    return [value for key in _PATHS if isinstance(value := given.get(key), str) and value][:1]


def _cut(text: str) -> str:
    return text if len(text) <= _LINE else text[: _LINE - 1] + "…"


def _pieces(text: str) -> list[str]:
    """Whole lines together, up to the length of a piece."""
    found: list[str] = []
    for line in text.splitlines():
        for start in range(0, max(len(line), 1), _PIECE):
            part = line[start : start + _PIECE]
            if found and start == 0 and len(found[-1]) + len(part) < _PIECE:
                found[-1] += "\n" + part
            else:
                found.append(part)
    return [piece for piece in found if piece.strip()]


def _shown(line: Line) -> str:
    """Our marks stand at the start of a line, and nothing else does."""
    return f"[step {line.step}, {line.kind}] " + line.text.replace("\n", "\n    ")


def _gap(count: int) -> str:
    return f"[{count} lines left out]"


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()
