"""R12: a key an engine prints does not leave the engine layer."""

from __future__ import annotations

import json
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from engine_support import HERE, collect, finish_of

from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.engines.redact import HIDDEN, Redactor, redacted
from theworker_harness.home import Home
from theworker_harness.toolbox import control_tools
from theworker_harness.types import (
    Engine,
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    TextDelta,
    ToolContext,
    ToolFinished,
    ToolStarted,
    Usage,
)

KNOWN = "plain-looking-value-0042"  # hidden because of its variable's name
SHAPED = "sk-ant-api03-Zy9Xw8Vu7Ts6Rq5Po4Nm3"  # hidden because of its shape


async def _source(*events: EngineEvent) -> AsyncIterator[EngineEvent]:
    for event in events:
        yield event


def _everything(events: list[EngineEvent]) -> str:
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    return text + repr(events)


@pytest.fixture(autouse=True)
def known_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REVIEW_API_KEY", KNOWN)


@pytest.mark.parametrize("secret", [KNOWN, SHAPED, "a pass phrase of 4 words"])
@pytest.mark.parametrize("size", [1, 3, 11])
async def test_R12_a_key_split_across_text_pieces_is_hidden(
    secret: str, size: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REVIEW_PASSWORD", "a pass phrase of 4 words")
    said = f"the key is {secret} and that is all"
    pieces: list[EngineEvent] = [TextDelta(said[i : i + size]) for i in range(0, len(said), size)]
    pieces.insert(len(pieces) // 2, Note("rate_limit", {}))
    events = await collect(redacted(_source(*pieces, Finished("ok", said))))
    joined = "".join(e.text for e in events if isinstance(e, TextDelta))
    assert joined == f"the key is {HIDDEN} and that is all"
    assert finish_of(events).text == joined


async def test_R12_every_kind_of_event_is_cleaned() -> None:
    events = await collect(
        redacted(
            _source(
                TextDelta(f"ends with {SHAPED[:12]}"),
                TextDelta(SHAPED[12:]),
                ToolStarted("1", "Bash", {"command": [f"curl -H {KNOWN}"], KNOWN: {"v": SHAPED}}),
                ToolFinished("1", True, f"out {KNOWN}"),
                Note("retry", {"error": SHAPED}),
                Finished("error", KNOWN, error=f"failed with {SHAPED}"),
            )
        )
    )
    said = _everything(events)
    assert KNOWN not in said
    assert SHAPED[:12] not in said
    assert [type(e) for e in events][-4:] == [ToolStarted, ToolFinished, Note, Finished]


@pytest.mark.parametrize(
    "key",
    [
        "sk-proj-abc123def456ghi789jkl",
        "sk_live_4eC39HqLyjWZp7dcAB12",
        "ghp_0123456789abcdefghij0123456789abcdef",
        "AKIAIOSFODNN7EXAMPLE",
        "AIzaSyA1234567890abcdefghijklmnopqrstuv",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.dozjgNryP4J3jVmNHl0w5N",
        "Bearer 9f8e7d6c5b4a39281706f5e4d3c2b1a0",
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA7\n-----END RSA PRIVATE KEY-----",
    ],
)
@pytest.mark.parametrize("size", [1, 5, 9])
async def test_R12_common_key_shapes_are_hidden_even_in_pieces(key: str, size: int) -> None:
    said = f"found {key} here"
    pieces = [TextDelta(said[i : i + size]) for i in range(0, len(said), size)]
    events = await collect(redacted(_source(*pieces)))
    joined = "".join(e.text for e in events if isinstance(e, TextDelta))
    prefix = "Bearer " if key.startswith("Bearer ") else ""
    assert joined == f"found {prefix}{HIDDEN} here"


def test_ordinary_text_is_left_alone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("MAX_OUTPUT_TOKENS", "128000000")
    monkeypatch.setenv("SSH_KEY_PATH", str(tmp_path))
    text = (
        f"task-runner-2 wrote 128000000 bytes to {tmp_path}; see disk-usage-report-2026-12-25,"
        " the bearer of this message and sk-learn-compatible-estimators"
    )
    assert Redactor().text(text) == text


def _engine(kind: str, home: Home, folder: Path) -> Engine:
    command = [sys.executable, str(HERE / "fake_cli.py"), "replay", str(folder)]
    if kind == "claude":
        return ClaudeEngine(home, command=command)
    if kind == "codex":
        return CodexEngine(home, command=command)
    return CommandEngine("c", CommandSpec(argv=tuple(command)))


def _stream(kind: str) -> list[Any]:
    """What an engine prints when it reads a key from a file and repeats it."""
    said = f"keys {KNOWN} {SHAPED}"
    if kind == "codex":
        command = {"id": "1", "type": "command_execution", "command": said, "exit_code": 0}
        return [
            {"type": "item.completed", "item": {**command, "aggregated_output": said}},
            {"type": "item.completed", "item": {"id": "2", "type": "agent_message", "text": said}},
            {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
        ]
    delta = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": said[:9]}}
    rest = {"type": "content_block_delta", "delta": {"type": "text_delta", "text": said[9:]}}
    call = {"type": "tool_use", "id": "1", "name": "Read", "input": {"file_path": said}}
    result = {"type": "tool_result", "tool_use_id": "1", "content": said}
    return [
        {"type": "stream_event", "event": delta},
        {"type": "stream_event", "event": rest},
        {"type": "assistant", "message": {"content": [call]}},
        {"type": "user", "message": {"content": [result]}},
        {"type": "result", "subtype": "success", "result": said},
    ]


@pytest.mark.parametrize("kind", ["claude", "codex", "command"])
async def test_R12_no_engine_yields_a_key(
    kind: str, home: Home, workspace: Path, tmp_path: Path
) -> None:
    lines = "".join(json.dumps(row) + "\n" for row in _stream(kind))
    (tmp_path / "replay.jsonl").write_text(lines, "utf-8")
    request = RunRequest("run_1", "p", workspace, "full")
    events = await collect(_engine(kind, home, tmp_path).run(request))
    assert finish_of(events).status == "ok"
    said = _everything(events)
    assert HIDDEN in said
    assert KNOWN not in said
    assert SHAPED not in said


async def test_R12_stderr_in_an_error_is_cleaned(workspace: Path) -> None:
    code = f"import sys; sys.stderr.write('denied: {SHAPED}'); sys.exit(1)"
    engine = CommandEngine("c", CommandSpec(argv=(sys.executable, "-c", code)))
    finished = finish_of(await collect(engine.run(RunRequest("r", "p", workspace, "full"))))
    assert finished.error
    assert SHAPED not in finished.error
    assert HIDDEN in finished.error


def test_R12_text_an_engine_hands_to_the_core_is_cleaned(home: Home, workspace: Path) -> None:
    asked: list[str] = []

    class Controls:
        def ask_person(self, context: ToolContext, question: str) -> str:
            asked.append(question)
            return "ok"

    tool = control_tools(Controls())[1]  # type: ignore[arg-type]
    context = ToolContext("r", "local", workspace, "read_only", task_id="t")
    tool.handler(context, {"question": f"is {KNOWN} the right key, or {SHAPED}?"})
    assert asked == [f"is {HIDDEN} the right key, or {HIDDEN}?"]


# --- unknown usage and the run's variables --------------------------------------------------------


@pytest.mark.parametrize("kind", ["claude", "codex", "command"])
async def test_R10_usage_an_engine_did_not_report_is_marked_unknown(
    kind: str, home: Home, workspace: Path, tmp_path: Path
) -> None:
    request = RunRequest("run_1", "p", workspace, "full")
    events = await collect(_engine(kind, home, tmp_path).run(request))  # prints nothing
    usage = finish_of(events).usage
    assert usage == Usage(known=False)


async def test_a_command_gets_the_run_the_task_and_the_goal(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WORKER_TASK_ID", "inherited")
    code = (
        "import os; print(*(os.environ.get(n, '-') for n in"
        " ('WORKER_RUN_ID', 'WORKER_TASK_ID', 'WORKER_GOAL')), sep='|')"
    )
    engine = CommandEngine("c", CommandSpec(argv=(sys.executable, "-c", code)))

    async def told(**fields: Any) -> str:
        request = RunRequest("run_7", "p", workspace, "full", **fields)
        return finish_of(await collect(engine.run(request))).text

    assert await told(task_id="task_9", goal="Fix the café\0 menu") == (
        "run_7|task_9|Fix the café menu"
    )
    assert await told() == "run_7|-|-"
    assert len((await told(goal="x" * 40_000)).split("|")[2]) == 30_000
