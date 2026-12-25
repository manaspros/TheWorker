"""Any command as an engine.

The command runs with the person's own rights. The harness cannot limit what it reads or
writes. When a config names arguments per access level, a level with none is refused.

An exit code of 69 or 75 (`unavailable` and `try again` in sysexits.h) says that its provider is
down. Else what it wrote to stderr may say why it was refused (see refusal.py).

It gets WORKER_RUN_ID, and WORKER_TASK_ID and WORKER_GOAL when the run has them. A command reports
no token count, so usage is unknown.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from ..types import Capabilities, EngineEvent, Finished, Note, RunRequest, TextDelta, Usage
from .process import clean_env, resolve_program
from .refusal import by_words, retry_time
from .stream import JsonTranslator, Outcome, Translator, failure, run_process

_TRY_LATER = (69, 75)
_TEXT_LIMIT = 100_000
_GOAL_LIMIT = 30_000  # Windows holds 32,767 characters in one variable


@dataclass(frozen=True)
class CommandSpec:
    """`argv` and `model_args` may use {prompt_file}, {model} and {cwd}.

    The prompt is never put on the command line: it goes to stdin, or to a file that
    {prompt_file} names. For `jsonl` output, `text_key` is the dotted path to the text of a line,
    and `text_when` lists values a line must have for its text to count.
    """

    argv: tuple[str, ...]
    prompt: Literal["stdin", "file"] = "stdin"
    output: Literal["text", "jsonl"] = "text"
    text_key: str = "text"
    text_when: Mapping[str, str] = field(default_factory=dict)
    model_args: tuple[str, ...] = ()
    access_args: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    env: tuple[str, ...] = ()
    detail: str = ""

    def __post_init__(self) -> None:
        if not self.argv:
            raise ValueError("argv is empty")
        if self.prompt == "file" and not any("{prompt_file}" in part for part in self.argv):
            raise ValueError('prompt = "file" needs {prompt_file} in argv')
        if self.prompt not in ("stdin", "file") or self.output not in ("text", "jsonl"):
            raise ValueError('prompt is "stdin" or "file"; output is "text" or "jsonl"')


class CommandEngine:
    def __init__(self, name: str, spec: CommandSpec) -> None:
        self.name = name
        self.spec = spec

    def _env(self, request: RunRequest | None = None) -> dict[str, str]:
        # Output is read as UTF-8; Python programs on Windows would otherwise use the code page.
        extra = {"PYTHONIOENCODING": "utf-8"}
        if request:
            extra["WORKER_RUN_ID"] = request.run_id
            if request.task_id:
                extra["WORKER_TASK_ID"] = request.task_id
            if goal := request.goal.replace("\0", "")[:_GOAL_LIMIT]:
                extra["WORKER_GOAL"] = goal
        return clean_env(self.spec.env, extra)

    def probe(self) -> Capabilities:
        """Looks the program up. It is not run: an unknown command might do work on any argument."""
        try:
            path = resolve_program(self.spec.argv[0], self._env())[-1]
        except OSError as error:
            return Capabilities(
                name=self.name, available=False, detail=f"{error}. {self.spec.detail}".strip()
            )
        parts = [self.spec.detail, "runs with your account's rights", path]
        return Capabilities(
            name=self.name,
            available=True,
            detail="; ".join(part for part in parts if part),
        )

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        spec = self.spec
        if spec.access_args and request.access not in spec.access_args:
            levels = ", ".join(spec.access_args)
            yield Finished(
                status="error",
                text="",
                error=f"{self.name} cannot work with {request.access} access. It allows: {levels}.",
            )
            return
        if not spec.access_args and request.access != "full":
            yield Note("access_not_enforced", {"asked": request.access})
        prompt = f"{request.system}\n\n{request.prompt}" if request.system else request.prompt
        with tempfile.TemporaryDirectory(prefix="worker-command-") as folder:
            values = {"{cwd}": str(request.cwd), "{model}": request.model or ""}
            if spec.prompt == "file":
                file = Path(folder) / "prompt.md"
                file.write_text(prompt, "utf-8")
                values["{prompt_file}"] = str(file)
            parts = [*spec.argv, *(spec.model_args if request.model else ())]
            parts += spec.access_args.get(request.access, ())
            events = run_process(
                [_fill(part, values) for part in parts],
                cwd=request.cwd,
                env=self._env(request),
                prompt=prompt if spec.prompt == "stdin" else None,
                timeout_s=request.timeout_s,
                translator=_Json(spec) if spec.output == "jsonl" else _Text(),
            )
            try:
                async for event in events:
                    yield event
            finally:
                await events.aclose()  # type: ignore[attr-defined]


def _fill(part: str, values: Mapping[str, str]) -> str:
    for name, value in values.items():
        part = part.replace(name, value)
    return part


def _finish(outcome: Outcome, text: str) -> Finished:
    if outcome.exit_code != 0 or outcome.timed_out:
        failed = failure(outcome, f"the command exited with code {outcome.exit_code}", text=text)
        if outcome.timed_out:
            return failed
        why = "down" if outcome.exit_code in _TRY_LATER else by_words(outcome.stderr)
        return replace(failed, stopped=why, retry_at=retry_time(outcome.stderr, datetime.now(UTC)))
    return Finished(status="ok", text=text, usage=Usage(known=False), exit_code=0)


class _Text(Translator):
    def __init__(self) -> None:
        self._text = ""

    def feed(self, line: str) -> list[EngineEvent]:
        self._text = (self._text + line + "\n")[-_TEXT_LIMIT:]
        return [TextDelta(line + "\n")]

    def finish(self, outcome: Outcome) -> Finished:
        return _finish(outcome, self._text.rstrip("\n"))


class _Json(JsonTranslator):
    def __init__(self, spec: CommandSpec) -> None:
        super().__init__()
        self._spec = spec
        self._text = ""

    def translate(self, record: dict[str, Any]) -> list[EngineEvent]:
        if any(record.get(key) != value for key, value in self._spec.text_when.items()):
            return []
        value: Any = record
        for key in self._spec.text_key.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        if not isinstance(value, str):
            return []
        self._text = (self._text + value)[-_TEXT_LIMIT:]
        return [TextDelta(value)]

    def finish(self, outcome: Outcome) -> Finished:
        return _finish(outcome, self._text)


def preset(name: str, **changes: Any) -> CommandSpec:
    """A preset with the person's own settings on top."""
    values: dict[str, Any] = {**json.loads(json.dumps(PRESETS[name])), **changes}
    for key in ("argv", "model_args", "env"):
        if key in values:
            values[key] = tuple(values[key])
    values["access_args"] = {
        level: tuple(args) for level, args in values.get("access_args", {}).items()
    }
    return CommandSpec(**values)


# None of these has been run through the harness. Flags are from each tool's documentation.
PRESETS: dict[str, dict[str, Any]] = {
    "gemini": {
        "argv": ["gemini", "--output-format", "stream-json"],
        "model_args": ["-m", "{model}"],
        "output": "jsonl",
        "text_key": "content",
        "text_when": {"type": "message", "role": "assistant"},
        "access_args": {
            "read_only": ["--approval-mode", "default"],
            "workspace_write": ["--approval-mode", "auto_edit"],
            "full": ["--approval-mode", "yolo"],
        },
        "env": ["GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_CLOUD_PROJECT"],
        "detail": "untested preset",
    },
    # opencode edits files without asking by default, so no lower level can be promised.
    "opencode": {
        "argv": ["opencode", "run", "--format", "json"],
        "model_args": ["--model", "{model}"],
        "output": "jsonl",
        "text_key": "part.text",
        "text_when": {"type": "text"},
        "access_args": {"full": ["--auto"]},
        "detail": "untested preset",
    },
    "aider": {
        "argv": [
            "aider",
            "--message-file",
            "{prompt_file}",
            "--no-auto-commits",
            "--no-suggest-shell-commands",
        ],
        "prompt": "file",
        "model_args": ["--model", "{model}"],
        "access_args": {
            "read_only": ["--dry-run"],
            "workspace_write": ["--yes-always"],
        },
        "detail": "untested preset",
    },
}
