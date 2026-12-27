"""The conversation. The ledger keeps everything; the view is what the model is sent.

The view grows, or has old results replaced in place. Nothing before the first change is ever
touched, so a provider's cache and signed thinking for that part stay valid.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import IO, Any

from . import clean
from .messages import Message, ToolCall, ToolResult, from_json, message_tokens, to_json

# How many real tokens there are to one of our estimated ones, until a provider has counted. On
# source code it was 1.46 (benchmark round 3).
_RATIO = 1.5


@dataclass(frozen=True)
class Cut:
    messages: int
    tokens_removed: int  # an estimate, less what was put in their place


class Session:
    """Messages of one conversation, on disk if it has a path."""

    def __init__(self, path: Path | None = None) -> None:
        self.view: list[Message] = []
        self.setup: Mapping[str, Any] = {}
        self.ratio = _RATIO
        self._ledger: list[dict[str, Any]] = []
        self._file: IO[str] | None = None
        if path is not None:
            self._open(path)

    @classmethod
    def look(cls, path: Path) -> Session:
        """A copy in memory of a conversation that may be going on. The file is only read, and a
        line that is being written now is left out."""
        found = cls()
        for line in path.read_bytes().splitlines(keepends=True):
            if not line.endswith(b"\n"):
                break
            found._apply(json.loads(line))
        return found

    @property
    def ledger(self) -> Sequence[Mapping[str, Any]]:
        return self._ledger

    def begin(self, setup: Mapping[str, Any]) -> None:
        """Record the system prompt and tools of this run.

        Signed thinking is valid only behind the exact system prompt and tools it was made with.
        If they changed since the last run, the older thinking is left out of the view.
        """
        if self.setup != setup:
            self._write({"type": "setup", "setup": dict(setup)})
        self.answer_open_calls("The run stopped before this call returned. Its effect is unknown.")

    def add(self, message: Message) -> None:
        """Keys are hidden here, so neither the file nor the view ever holds one."""
        self._write({"type": "message", "message": to_json(clean.message(message))})

    def measured(self, input_tokens: int) -> None:
        """What the provider counted for the view as it is now, with the system prompt and tools."""
        self._write({"type": "measured", "input_tokens": input_tokens})

    def size(self) -> float:
        """About how many tokens the view is for the provider."""
        return self.ratio * sum(map(message_tokens, self.view))

    def rewrite(self, texts: Mapping[tuple[int, int], str]) -> Cut | None:
        """Give results a new text, each named by its message and its place in that message.

        Every call keeps its result. Thinking that was signed over an old text is left out, as
        its provider asks for when history changes; the ledger still has it.
        """
        before = sum(map(message_tokens, self.view))
        if not texts:
            return None
        changes = [[i, j, clean.text(text)] for (i, j), text in sorted(texts.items())]
        self._write({"type": "rewrite", "results": changes})
        return Cut(len(changes), before - sum(map(message_tokens, self.view)))

    def open_calls(self) -> tuple[ToolCall, ...]:
        """Calls of the last message that have no result yet."""
        return self.view[-1].calls if self.view else ()

    def answer_open_calls(self, text: str) -> None:
        if calls := self.open_calls():
            self.add(Message("tools", results=tuple(ToolResult(c.id, text, False) for c in calls)))

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def _write(self, entry: dict[str, Any]) -> None:
        if self._file is not None:
            self._file.write(json.dumps(entry, separators=(",", ":")) + "\n")
            self._file.flush()
        self._apply(entry)

    def _apply(self, entry: dict[str, Any]) -> None:
        self._ledger.append(entry)
        match entry["type"]:
            case "setup":
                self.view = [replace(m, original=None) for m in self.view]
                self.setup = entry["setup"]
            case "message":
                self.view.append(from_json(entry["message"]))
            case "measured":
                estimate = sum(map(message_tokens, self.view))
                # In a short view the system prompt and tools are most of what was counted.
                self.ratio = min(max(entry["input_tokens"] / max(estimate, 1), 0.75), 2.0)
            case "rewrite":
                for i, j, text in entry["results"]:
                    results = list(self.view[i].results)
                    results[j] = replace(results[j], text=text)
                    self.view[i] = replace(self.view[i], results=tuple(results))
                first = min(i for i, _, _ in entry["results"])
                self.view[first:] = [
                    replace(m, original=None) if m.original and m.original.bound else m
                    for m in self.view[first:]
                ]
            case "cut":  # written by versions that let the model report a search and drop it
                del self.view[entry["to"] :]

    def _open(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        good = 0
        if path.exists():
            for line in path.read_bytes().splitlines(keepends=True):
                try:
                    entry = json.loads(line)
                except ValueError:
                    break
                if not line.endswith(b"\n"):
                    break
                self._apply(entry)
                good += len(line)
            os.truncate(path, good)  # a line that a crash left half written
        self._file = path.open("a", encoding="utf-8", newline="\n")


def session_path(folder: Path, session_id: str) -> Path:
    if not re.fullmatch(r"s_[0-9a-f]{20}", session_id):
        raise ValueError("not a session of this engine")
    return folder / f"{session_id}.jsonl"
