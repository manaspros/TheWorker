"""The conversation. The ledger keeps everything; the view is what the model is sent.

The view only grows, or loses its tail. Nothing before a cut is ever touched, so a provider's
cache and signed thinking for that part stay valid.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import IO, Any

from . import clean
from .messages import Message, ToolCall, ToolResult, from_json, message_tokens, to_json


@dataclass(frozen=True)
class Cut:
    messages: int
    tokens_removed: int  # an estimate, less what was put in their place
    finding_ids: tuple[str, ...]


class Session:
    """Messages of one conversation, with at most one open mark.

    The mark sits before the first message of a run of read-only calls. A person's message, a
    note from the harness, a write, an approval or a finding closes it: nothing before such a
    message can be cut any more.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.view: list[Message] = []
        self.setup: Mapping[str, Any] = {}
        self._mark: int | None = None
        self._ledger: list[dict[str, Any]] = []
        self._removed: dict[str, ToolResult] = {}
        self._file: IO[str] | None = None
        if path is not None:
            self._open(path)

    @property
    def ledger(self) -> Sequence[Mapping[str, Any]]:
        return self._ledger

    @property
    def mark(self) -> int | None:
        return self._mark

    def begin(self, setup: Mapping[str, Any]) -> None:
        """Record the system prompt and tools of this run.

        Signed thinking is valid only behind the exact system prompt and tools it was made with.
        If they changed since the last run, the older thinking is left out of the view.
        """
        if self.setup != setup:
            self._write({"type": "setup", "setup": dict(setup)})
        self.answer_open_calls("The run stopped before this call returned. Its effect is unknown.")

    def add(self, message: Message, *, cuttable: bool = False) -> None:
        """`cuttable`: a read-only call or its results, which a later finding may replace.

        Keys are hidden here, so neither the file nor the view ever holds one.
        """
        message = clean.message(message)
        self._write({"type": "message", "message": to_json(message), "cuttable": cuttable})

    def open_calls(self) -> tuple[ToolCall, ...]:
        """Calls of the last message that have no result yet."""
        return self.view[-1].calls if self.view else ()

    def answer_open_calls(self, text: str) -> None:
        if calls := self.open_calls():
            self.add(Message("tools", results=tuple(ToolResult(c.id, text, False) for c in calls)))

    def span_tokens(self) -> int:
        """Size of what a cut would remove now."""
        return 0 if self._mark is None else sum(map(message_tokens, self.view[self._mark :]))

    def span(self) -> list[tuple[ToolCall, ToolResult]]:
        """The finished calls a cut would remove now, with their results."""
        return [] if self._mark is None else _pairs(self.view[self._mark :])

    def removed_look(self, call: ToolCall) -> ToolResult | None:
        """What the same call returned before a cut took it out of the view.

        Only since the person's last message: a new request may well need the same text.
        """
        return self._removed.get(_same(replace(call, input=clean.value(call.input))))

    def cut(self, findings: Mapping[str, str], tool: str) -> Cut | None:
        """Replace the open run of searches by its findings (ID to text).

        The findings come back as calls to `tool` with their results, a pair every provider
        accepts, and never as an instruction. Returns None, and changes nothing, if there is
        nothing to cut or if the findings would take as much room as the search.
        """
        if self._mark is None or not findings:
            return None
        calls = tuple(ToolCall(f"call_{i}", tool, {"id": i}) for i in findings)
        results = tuple(ToolResult(f"call_{i}", text) for i, text in findings.items())
        return self._put_instead(calls, results, tuple(findings))

    def shorten(self, results: Sequence[ToolResult]) -> Cut | None:
        """Replace the open run of searches by the same calls with `results`, one for each call of
        `span()` in order. For the end of a turn: what was done stays visible, its text goes.
        """
        # New IDs: some servers use the same ones in every message, and here they share one.
        at = len(self._ledger)
        done = [
            (replace(call, id=f"call_{at}_{n}"), replace(result, call_id=f"call_{at}_{n}"))
            for n, ((call, _), result) in enumerate(zip(self.span(), results, strict=True))
        ]
        if not done:
            return None
        return self._put_instead(tuple(c for c, _ in done), tuple(r for _, r in done), ())

    def _put_instead(
        self,
        calls: tuple[ToolCall, ...],
        results: tuple[ToolResult, ...],
        findings: tuple[str, ...],
    ) -> Cut | None:
        pair = (Message("agent", calls=calls), Message("tools", results=results))
        saved = self.span_tokens() - sum(map(message_tokens, pair))
        if saved <= 0:
            return None
        mark = len(self.view) if self._mark is None else self._mark
        removed = len(self.view) - mark
        self._write({"type": "cut", "to": mark, "findings": list(findings)})
        for message in pair:
            self.add(message)
        return Cut(removed, saved, findings)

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
                if entry["message"]["role"] == "person":
                    self._removed.clear()
                if not entry["cuttable"]:
                    self._mark = None
                elif self._mark is None:
                    self._mark = len(self.view)
                self.view.append(from_json(entry["message"]))
            case "cut":
                gone = _pairs(self.view[entry["to"] :])
                self._removed |= {_same(call): result for call, result in gone}
                del self.view[entry["to"] :]
                self._mark = None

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


def _pairs(messages: Sequence[Message]) -> list[tuple[ToolCall, ToolResult]]:
    return [
        (call, result)
        for asked, answered in pairwise(messages)
        for call in asked.calls
        for result in answered.results
        if result.call_id == call.id
    ]


def _same(call: ToolCall) -> str:
    return json.dumps([call.name, dict(call.input)], sort_keys=True)


def session_path(folder: Path, session_id: str) -> Path:
    if not re.fullmatch(r"s_[0-9a-f]{20}", session_id):
        raise ValueError("not a session of this engine")
    return folder / f"{session_id}.jsonl"
