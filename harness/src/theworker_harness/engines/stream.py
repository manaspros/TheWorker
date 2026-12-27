"""What the process-based engines share: run a program, translate its lines, finish once."""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..home import Home
from ..types import EngineEvent, Finished, Note, Usage
from . import memory
from .process import LINE_LIMIT, ChildProcess
from .redact import Redactor, TextGate

# How an engine starts our MCP server. The command line owns the entry because it may import core.
MCP_COMMAND = (sys.executable, "-m", "theworker_harness.cli", "mcp")
MCP_NAME = "worker"
REFUSAL = "no tool works in a copy"  # what each call of a copy is answered with
OUTPUT_LIMIT = 2_000
_NOTE_LIMIT = 50


@dataclass(frozen=True)
class Outcome:
    exit_code: int
    timed_out: bool
    stderr: str


class Translator:
    """Turns one program's output into events. One instance per run."""

    stop_reason: str | None = None  # set to make the harness stop the program

    def feed(self, line: str) -> list[EngineEvent]:
        raise NotImplementedError

    def finish(self, outcome: Outcome) -> Finished:
        raise NotImplementedError


class JsonTranslator(Translator):
    """One JSON object per line. Unreadable lines and unknown events are noted, not fatal."""

    def __init__(self) -> None:
        self._noted = 0

    def feed(self, line: str) -> list[EngineEvent]:
        if not line.strip():
            return []
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            record = None
        if not isinstance(record, dict):
            return self.note("unreadable_output", line=line[:200])
        try:
            return self.translate(record)
        except (AttributeError, KeyError, TypeError, ValueError):
            return self.note("unexpected_event", type=str(record.get("type")))

    def translate(self, record: dict[str, Any]) -> list[EngineEvent]:
        raise NotImplementedError

    def note(self, kind: str, **data: Any) -> list[EngineEvent]:
        self._noted += 1
        return [Note(kind, data)] if self._noted <= _NOTE_LIMIT else []


def failure(
    outcome: Outcome, error: str | None, *, text: str = "", usage: Usage | None = None
) -> Finished:
    """The finish of a run that did not succeed. Without `usage`, the tokens are unknown."""
    if outcome.timed_out:
        status, reason = "timeout", "the run passed its time limit and was stopped"
    else:
        status = "error"
        reason = error or f"the engine exited with code {outcome.exit_code} without finishing"
        if outcome.stderr and outcome.exit_code != 0:
            reason = f"{reason}: {outcome.stderr[-800:]}"
    return Finished(
        status=status,  # type: ignore[arg-type]
        text=text,
        usage=usage or Usage(known=False),
        exit_code=outcome.exit_code,
        error=reason,
    )


def shorten(value: object, limit: int = OUTPUT_LIMIT) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + " ..."


async def run_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    prompt: str | None,
    timeout_s: float,
    translator: Translator,
    line_limit: int = LINE_LIMIT,
) -> AsyncIterator[EngineEvent]:
    """Exactly one `Finished`, last, unless the caller closes the iterator or cancels.

    The process tree is dead before `Finished` is yielded. Keys are removed from everything
    yielded (see `redact`).
    """
    redactor = Redactor(env)
    gate = TextGate(redactor)
    try:
        process = await ChildProcess.start(
            argv,
            cwd=cwd,
            env=env,
            prompt=prompt,
            timeout_s=timeout_s,
            line_limit=line_limit,
        )
    except (OSError, ValueError) as error:
        yield Finished(status="error", text="", error=f"could not start {argv[0]}: {error}")
        return
    async with process:
        async for line in process.lines():
            if line.truncated:
                yield Note("long_line_cut", {"limit": line_limit})
            for event in translator.feed(redactor.text(line.text)):
                for cleaned in gate.push(event):
                    yield cleaned
            if translator.stop_reason:
                process.kill()
                break
        code = await process.wait()
        outcome = Outcome(code, process.timed_out, redactor.text(process.stderr_tail))
    try:
        finished = translator.finish(outcome)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        finished = failure(outcome, f"could not read the engine's result: {error}")
    if translator.stop_reason:
        finished = replace(finished, status="error", error=translator.stop_reason)
    finished = replace(finished, peak_mb=process.peak_mb)
    if process.over_memory:  # whatever it had said before: its work may not be whole
        finished = replace(
            finished,
            status="error",
            error=memory.over(process.limit_mb),
            stopped=None,
            retry_at=None,
            over_memory=True,
        )
    for cleaned in gate.push(finished):
        yield cleaned


class Totals:
    """Both CLIs report running totals on a resumed session; this remembers the last ones."""

    def __init__(self, engine: str, home: Home | None) -> None:
        self._prefix = f"engine.{engine}.session."
        self._home = home
        self._memory: dict[str, str] = {}

    def get(self, session_id: str) -> dict[str, float] | None:
        key = self._prefix + session_id
        raw = self._home.setting(key) if self._home else self._memory.get(key)
        return json.loads(raw) if raw else None

    def put(self, session_id: str, totals: Mapping[str, float]) -> None:
        key = self._prefix + session_id
        if self._home:
            self._home.set_setting(key, json.dumps(dict(totals)))
        else:
            self._memory[key] = json.dumps(dict(totals))
