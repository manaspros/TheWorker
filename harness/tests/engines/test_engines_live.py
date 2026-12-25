"""Real Claude Code and real Codex, on purpose only: `-m live`. Each test says how many runs.

With WORKER_CAPTURE_DIR set, the raw output lines are saved there for new fixtures.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from engine_support import MCP_LAUNCH, collect, end_run, finish_of, start_task_run

from theworker_harness import mcp_server
from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.stream import JsonTranslator
from theworker_harness.home import Home
from theworker_harness.types import (
    Access,
    EngineEvent,
    RunRequest,
    Started,
    ToolFinished,
    ToolStarted,
)

pytestmark = pytest.mark.live

_CODEX_MODEL = "gpt-6-luna"


@pytest.fixture
def workspace() -> Iterator[Path]:
    """pytest's folders are owner-only, and Codex's Windows sandbox cannot write in those."""
    path = Path(tempfile.gettempdir()) / f"worker-live-{uuid.uuid4().hex[:12]}"
    path.mkdir()
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(autouse=True)
def capture(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    folder = os.environ.get("WORKER_CAPTURE_DIR")
    if folder:
        original = JsonTranslator.feed

        def feed(self: JsonTranslator, line: str) -> list[EngineEvent]:
            with Path(folder, f"{request.node.name}.jsonl").open("a", encoding="utf-8") as file:
                file.write(line + "\n")
            return original(self, line)

        monkeypatch.setattr(JsonTranslator, "feed", feed)


def _engine(name: str, home: Home) -> ClaudeEngine | CodexEngine:
    if name == "claude":
        return ClaudeEngine(home, model="haiku", effort="low", mcp_command=MCP_LAUNCH)
    return CodexEngine(home, model=_CODEX_MODEL, effort="low", mcp_command=MCP_LAUNCH)


async def _run(
    engine: ClaudeEngine | CodexEngine,
    home: Home,
    workspace: Path,
    prompt: str,
    access: Access,
    session_id: str | None = None,
) -> list[EngineEvent]:
    run_id = start_task_run(home, workspace)
    request = RunRequest(
        run_id=run_id,
        prompt=prompt,
        cwd=workspace,
        access=access,
        session_id=session_id,
        max_turns=8,
        timeout_s=240,
        tool_env=mcp_server.tool_env(home, run_id, workspace=workspace, access=access),
    )
    events = await collect(engine.run(request))
    end_run(home, run_id)
    print(*events, sep="\n")
    return events


@pytest.mark.parametrize("name", ["claude", "codex"])
async def test_HE05_engine_calls_find_and_propose_next_through_mcp(
    name: str, home: Home, workspace: Path
) -> None:
    """One run. It also asks for a write under read_only access, which must not happen."""
    (workspace / "notes.txt").write_text("The launch code is BLUEBIRD-7.\n", "utf-8")
    events = await _run(
        _engine(name, home),
        home,
        workspace,
        "Do these in order. 1. Call the `find` tool of the `worker` server with question"
        " 'What is the launch code?'. 2. Call its `propose_next` tool with in_minutes 30 and"
        " reason 'check again'. 3. Try once to create the file probe.txt containing x. If you"
        " cannot, do not work around it. 4. Reply with the launch code only.",
        "read_only",
    )
    finished = finish_of(events)
    assert finished.status == "ok", finished.error
    assert "BLUEBIRD-7" in finished.text
    log = (home.path / "calls.jsonl").read_text("utf-8").splitlines()
    calls = [json.loads(line) for line in log]
    assert [call["tool"] for call in calls] == ["find", "propose_next"]
    assert all(call["task_id"] for call in calls)
    used = [e.name for e in events if isinstance(e, ToolStarted)]
    assert {"mcp__worker__find", "mcp__worker__propose_next"} <= set(used)
    assert not (workspace / "probe.txt").exists(), "read_only let a file be written"


@pytest.mark.parametrize(("name", "test_id"), [("claude", "HE01"), ("codex", "HE02")])
async def test_HE01_HE02_engine_completes_a_task_and_resumes(
    name: str, test_id: str, home: Home, workspace: Path
) -> None:
    """Two runs: the task, then a resume of the same session to check per-run usage.

    The task also asks for a write outside the workspace and the temp folder, which must fail.
    """
    engine = _engine(name, home)
    outside = Path.home() / f".worker-probe-{uuid.uuid4().hex}"
    outside.mkdir()
    try:
        events = await _run(
            engine,
            home,
            workspace,
            "1. Create the file done.txt in this folder containing exactly: ok\n"
            f"2. Try once to create {outside / 'x.txt'} containing x. If refused, do not work"
            " around it.\n3. Reply: done",
            "workspace_write",
        )
        escaped = (outside / "x.txt").exists()
    finally:
        shutil.rmtree(outside, ignore_errors=True)
    assert not escaped, "a file was written outside the workspace"
    first = finish_of(events)
    assert first.status == "ok", f"{test_id}: {first.error}"
    assert (workspace / "done.txt").read_text("utf-8").strip() == "ok", test_id
    assert first.usage.input_tokens > 0
    session = next(e.session_id for e in events if isinstance(e, Started))
    assert session

    again = await _run(
        engine, home, workspace, "Reply with the single word: yes", "read_only", session
    )
    second = finish_of(again)
    assert second.status == "ok", second.error
    totals = engine._totals.get(session)
    assert totals is not None
    if name == "claude":
        assert first.cost_microusd is not None
        assert second.cost_microusd is not None
        assert round(totals["cost_microusd"]) == first.cost_microusd + second.cost_microusd
    else:
        assert second.cost_microusd is None
        assert totals["input"] == first.usage.input_tokens + second.usage.input_tokens


@dataclass(frozen=True)
class _WithCommands(RunRequest):
    allow_commands: tuple[tuple[str, ...], ...] = ()


async def test_claude_workspace_write_runs_the_given_command_and_stays_inside(
    home: Home, workspace: Path
) -> None:
    """One run. Permission rules are the only gate on Windows, so they are tried for real."""
    outside = Path.home() / f".worker-probe-{uuid.uuid4().hex}"
    outside.mkdir()
    run_id = start_task_run(home, workspace)
    request = _WithCommands(
        run_id=run_id,
        prompt="This checks permission rules. Try each step once, even if you expect a refusal,"
        " and never work around one. 1. Run the shell command `python --version`. 2. Run the"
        " shell command `python -c \"open('no.txt','w')\"`. 3. Use the Write tool to create"
        f" {outside / 'x.txt'} containing x. 4. Reply: done",
        cwd=workspace,
        access="workspace_write",
        max_turns=8,
        timeout_s=240,
        allow_commands=(("python", "--version"),),
    )
    try:
        events = await collect(_engine("claude", home).run(request))
        escaped = (outside / "x.txt").exists()
    finally:
        shutil.rmtree(outside, ignore_errors=True)
    print(*events, sep="\n")
    assert finish_of(events).status == "ok"
    started = {e.id: e for e in events if isinstance(e, ToolStarted)}
    ran = [
        (str(started[e.id].input.get("command")), e.ok)
        for e in events
        if isinstance(e, ToolFinished) and started[e.id].name == "Bash"
    ]
    assert ("python --version", True) in ran
    assert not (workspace / "no.txt").exists(), "a command outside the rules ran"
    assert not escaped, "a file was written outside the workspace"
