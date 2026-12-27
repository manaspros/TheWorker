"""The three process engines against a fake CLI that replays real, redacted streams."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from engine_support import FIXTURES, HERE, collect, finish_of, pid_alive

from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.command import PRESETS, CommandEngine, CommandSpec, preset
from theworker_harness.home import Home
from theworker_harness.types import (
    Access,
    Engine,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Usage,
)

_FAKE = str(HERE / "fake_cli.py")
_SECRET = "sk-ant-not-a-real-key-0123456789"
ENGINES = ["claude", "codex", "command"]


@dataclass
class Fake:
    folder: Path
    home: Home
    workspace: Path

    def engine(self, kind: str, behaviour: str = "replay", **options: Any) -> Engine:
        command = [sys.executable, _FAKE, behaviour, str(self.folder)]
        if kind == "claude":
            return ClaudeEngine(self.home, command=command, **options)
        if kind == "codex":
            return CodexEngine(self.home, command=command, **options)
        return CommandEngine("mine", CommandSpec(argv=tuple(command), **options))

    def replay(self, fixture: str, run: int = 0) -> None:
        """One run of a fixture; a fixture with a resume holds two."""
        ends = {"result", "turn.completed"}
        runs: list[list[str]] = [[]]
        for line in (FIXTURES / f"{fixture}.jsonl").read_text("utf-8").splitlines():
            runs[-1].append(line)
            if json.loads(line)["type"] in ends:
                runs.append([])
        (self.folder / "replay.jsonl").write_text("\n".join(runs[run]) + "\n", "utf-8")

    def request(self, access: Access = "read_only", **changes: Any) -> RunRequest:
        return replace(
            RunRequest(run_id="run_1", prompt="do it", cwd=self.workspace, access=access),
            **changes,
        )

    @property
    def seen(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads((self.folder / "seen.json").read_text("utf-8"))
        return found

    async def gone(self) -> bool:
        pid = int((self.folder / "grandchild.pid").read_text("utf-8"))
        for _ in range(100):
            if not pid_alive(pid):
                return True
            await asyncio.sleep(0.02)
        return False


@pytest.fixture
def fake(tmp_path: Path, home: Home, workspace: Path) -> Fake:
    folder = tmp_path / "fake"
    folder.mkdir()
    (folder / "features.txt").write_text("hooks   stable   true\n", "utf-8")
    return Fake(folder, home, workspace)


def _fixture_for(kind: str) -> str:
    return "codex_tools" if kind == "codex" else "claude_tools"


# --- real streams ---------------------------------------------------------------------------------


async def test_claude_stream_becomes_events_usage_and_cost(fake: Fake) -> None:
    fake.replay("claude_tools")
    events = await collect(fake.engine("claude").run(fake.request()))
    finished = finish_of(events)
    assert (finished.status, finished.text) == ("ok", "BLUEBIRD-7")
    assert finished.usage == Usage(6 + 7344 + 14020, 14020, 364)
    assert finished.cost_microusd == 1792
    assert isinstance(events[0], Started)
    assert events[0].model == "claude-haiku-5-5"
    names = [e.name for e in events if isinstance(e, ToolStarted)]
    assert names == ["mcp__worker__find", "mcp__worker__propose_next", "Bash"]
    assert [e.ok for e in events if isinstance(e, ToolFinished)] == [True, True, False]
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "BLUEBIRD-7"
    assert not [e for e in events if isinstance(e, Note) and e.kind != "rate_limit"]


async def test_claude_says_when_a_second_model_answers(fake: Fake) -> None:
    """Counts by model need it. A subagent's model is not the one that leads the work."""
    fake.replay("claude_tools")
    file = fake.folder / "replay.jsonl"
    lines = [json.loads(line) for line in file.read_text("utf-8").splitlines()]
    answers = [r for r in lines if r["type"] == "assistant"]
    answers[-1]["message"]["model"] = "claude-other-1"
    for parent, expected in (("toolu_9", []), (None, ["claude-other-1"])):
        answers[-1]["parent_tool_use_id"] = parent
        file.write_text("\n".join(map(json.dumps, lines)), "utf-8")
        events = await collect(fake.engine("claude").run(fake.request()))
        found = [e.data["model"] for e in events if isinstance(e, Note) and e.kind != "rate_limit"]
        assert found == expected


async def test_claude_says_when_another_model_answers_than_the_one_it_named(fake: Fake) -> None:
    """At its start it says one, and every answer is from another: then it is a run of neither."""
    fake.replay("claude_tools")
    file = fake.folder / "replay.jsonl"
    lines = [json.loads(line) for line in file.read_text("utf-8").splitlines()]
    noise = [{"type": "system", "subtype": f"new_{n}"} for n in range(60)]
    haiku = "claude-haiku-5-5"
    for named, answered, expected in (
        (haiku, "claude-sonnet-5-6", ["claude-sonnet-5-6"]),
        (haiku, f"{haiku}-20261001", []),
        (f"{haiku}[1m]", haiku, []),
        (f"us.anthropic.{haiku}-20261001-v1:0", haiku, []),
        (f"{haiku}@20261001", haiku, []),
        ("arn:aws:bedrock:us-east-1:1:profile/x", haiku, []),  # it does not say which model it is
        (haiku, "<synthetic>", []),  # Claude Code wrote it itself
        # A family name, and names with their provider in front.
        ("haiku", "claude-sonnet-5-6", ["claude-sonnet-5-6"]),
        ("haiku[1m]", "claude-sonnet-5-6", ["claude-sonnet-5-6"]),
        ("haiku", haiku, []),
        ("haiku", "my-deployment", []),  # it does not say which model it is
        (f"anthropic/{haiku}", haiku, []),
        ("openrouter/anthropic/claude-haiku-5.5", haiku, []),
        (f"bedrock/eu.anthropic.{haiku}-20261001-v1:0", f"anthropic/{haiku}", []),
        (f"anthropic/{haiku}", "anthropic/claude-sonnet-5-6", ["anthropic/claude-sonnet-5-6"]),
    ):
        for record in lines:
            if record["type"] == "assistant":
                record["message"]["model"] = answered
        lines[0]["model"] = named
        # However much else there is to note, this is always told.
        file.write_text("\n".join(map(json.dumps, [lines[0], *noise, *lines[1:]])), "utf-8")
        events = await collect(fake.engine("claude").run(fake.request()))
        found = [
            e.data["model"] for e in events if isinstance(e, Note) and e.kind == "another_model"
        ]
        assert found == expected, named


async def test_claude_resume_reports_this_runs_cost(fake: Fake) -> None:
    fake.replay("claude_resume", 0)
    first = finish_of(await collect(fake.engine("claude").run(fake.request())))
    fake.replay("claude_resume", 1)
    # A new engine object: the earlier total must come from the database.
    events = await collect(fake.engine("claude").run(fake.request(session_id="session_2")))
    second = finish_of(events)
    assert first.cost_microusd == 1682
    assert second.cost_microusd == 1769 - 1682
    assert second.usage == Usage(2 + 40 + 7698, 7698, 4)
    assert fake.seen["args"][-2:] == ["--resume", "session_2"]


async def test_claude_resume_of_an_unknown_session_has_unknown_cost(fake: Fake) -> None:
    fake.replay("claude_resume", 1)
    request = fake.request(session_id="never-seen")
    assert finish_of(await collect(fake.engine("claude").run(request))).cost_microusd is None


async def test_codex_stream_and_resume_report_per_run_usage(fake: Fake) -> None:
    fake.replay("codex_resume", 0)
    events = await collect(fake.engine("codex").run(fake.request("workspace_write")))
    first = finish_of(events)
    assert (first.status, first.text, first.cost_microusd) == ("ok", "done", None)
    assert first.usage == Usage(22524, 19362, 156)
    command = next(
        e for e in events if isinstance(e, ToolStarted) and e.name == "command_execution"
    )
    assert "done.txt" in command.input["command"]
    session = next(e.session_id for e in events if isinstance(e, Started))
    assert session

    fake.replay("codex_resume", 1)
    second = await collect(fake.engine("codex").run(fake.request(session_id=session)))
    assert finish_of(second).usage == Usage(34073 - 22524, 30710 - 19362, 161 - 156)
    args = fake.seen["args"]
    assert args.index("--sandbox") < args.index("resume") < args.index("--json")
    assert args[-2:] == [session, "-"]


async def test_codex_mcp_calls_look_like_claudes(fake: Fake) -> None:
    fake.replay("codex_tools")
    events = await collect(fake.engine("codex").run(fake.request()))
    started = [e for e in events if isinstance(e, ToolStarted)]
    assert {"mcp__worker__find", "mcp__worker__propose_next", "exec"} == {e.name for e in started}
    find = next(e for e in started if e.name == "mcp__worker__find")
    result = next(e for e in events if isinstance(e, ToolFinished) and e.id == find.id)
    assert result.ok
    assert result.output.startswith("found: the launch code")
    assert not [e for e in events if isinstance(e, Note)]
    assert finish_of(events).text == "BLUEBIRD-7"


async def test_codex_is_stopped_after_the_turn_limit(fake: Fake) -> None:
    fake.replay("codex_tools")
    events = await collect(fake.engine("codex").run(fake.request(max_turns=2)))
    finished = finish_of(events)
    assert finished.status == "error"
    assert "turn limit" in (finished.error or "")


# --- exactly one finish ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ENGINES)
@pytest.mark.parametrize("behaviour", ["replay", "die", "garbage", "silent", "hang"])
async def test_HE06_every_run_ends_with_exactly_one_finish(
    fake: Fake, kind: str, behaviour: str
) -> None:
    fake.replay(_fixture_for(kind))
    timeout = 2 if behaviour == "hang" else 60
    events = await collect(fake.engine(kind, behaviour).run(fake.request(timeout_s=timeout)))
    finished = finish_of(events)
    expected = {"replay": "ok", "die": "error", "garbage": "ok", "hang": "timeout"}.get(behaviour)
    if behaviour == "silent":
        expected = "ok" if kind == "command" else "error"
    assert finished.status == expected, finished.error
    if behaviour == "die":
        assert finished.exit_code == 3


@pytest.mark.parametrize("kind", ENGINES)
async def test_HE06_a_missing_program_still_finishes(fake: Fake, kind: str) -> None:
    engines: dict[str, Engine] = {
        "claude": ClaudeEngine(command="no-such-claude"),
        "codex": CodexEngine(command="no-such-codex"),
        "command": CommandEngine("x", CommandSpec(argv=("no-such-tool",))),
    }
    engine = engines[kind]
    finished = finish_of(await collect(engine.run(fake.request())))
    assert finished.status == "error"
    assert "not installed or not on PATH" in (finished.error or "")
    assert not engine.probe().available


async def test_HE06_a_missing_workspace_still_finishes(fake: Fake) -> None:
    request = fake.request(cwd=fake.workspace / "gone")
    finished = finish_of(await collect(fake.engine("claude").run(request)))
    assert finished.status == "error"


# --- no child left --------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ENGINES)
async def test_HE04_timeout_leaves_no_child(fake: Fake, kind: str) -> None:
    fake.replay(_fixture_for(kind))
    events = await collect(fake.engine(kind, "hang").run(fake.request(timeout_s=2)))
    assert finish_of(events).status == "timeout"
    assert await fake.gone()


@pytest.mark.parametrize("kind", ENGINES)
async def test_HE04_closing_the_iterator_leaves_no_child(fake: Fake, kind: str) -> None:
    fake.replay(_fixture_for(kind))
    events = fake.engine(kind, "hang").run(fake.request())
    async for event in events:
        if not isinstance(event, Note):  # the program is running and has spoken
            break
    await events.aclose()  # type: ignore[attr-defined]
    assert await fake.gone()


@pytest.mark.parametrize("kind", ENGINES)
async def test_HE04_cancelling_the_task_leaves_no_child(fake: Fake, kind: str) -> None:
    fake.replay(_fixture_for(kind))
    started = asyncio.Event()

    async def run() -> None:
        async for event in fake.engine(kind, "hang").run(fake.request()):
            if not isinstance(event, Note):
                started.set()

    task = asyncio.create_task(run())
    await asyncio.wait_for(started.wait(), 20)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await fake.gone()


async def test_HE04_a_finished_run_leaves_no_child(fake: Fake) -> None:
    fake.replay("claude_tools")
    async with asyncio.timeout(20):
        events = await collect(fake.engine("claude", "linger").run(fake.request()))
    assert finish_of(events).status == "ok"
    assert await fake.gone()


# --- environment, command line and access ---------------------------------------------------------

_UNRELATED = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "SARVAM_API_KEY",
    "AWS_SECRET_ACCESS_KEY",
    "GITHUB_TOKEN",
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "CODEX_THREAD_ID",
)


@pytest.mark.parametrize("kind", ENGINES)
async def test_HE07_no_unrelated_secret_reaches_the_engine(
    fake: Fake, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in _UNRELATED:
        monkeypatch.setenv(name, _SECRET)
    fake.replay(_fixture_for(kind))
    await collect(fake.engine(kind).run(fake.request()))
    assert not set(_UNRELATED) & set(fake.seen["env"])
    assert _SECRET not in json.dumps(fake.seen)


async def test_HE07_a_named_key_is_passed_and_kept_out_of_errors(
    fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", _SECRET)
    fake.replay("claude_tools")
    engine = fake.engine("claude", "die", pass_env=["ANTHROPIC_API_KEY"])
    finished = finish_of(await collect(engine.run(fake.request())))
    assert fake.seen["env"]["ANTHROPIC_API_KEY"] == _SECRET
    assert "[hidden]" in (finished.error or "")
    assert _SECRET not in (finished.error or "")


async def test_prompts_and_the_run_token_stay_off_the_command_line(fake: Fake) -> None:
    tool_env = {"WORKER_HOME": "h", "WORKER_RUN_TOKEN": "tok-123456789"}
    request = fake.request(prompt="PROMPT-€", system="SYSTEM-TEXT", tool_env=tool_env)
    for kind in ("claude", "codex"):
        fake.replay(_fixture_for(kind))
        await collect(fake.engine(kind).run(request))
        line = " ".join(fake.seen["args"])
        assert "PROMPT" not in line
        assert "SYSTEM-TEXT" not in line
        assert "tok-123456789" not in line
        assert "PROMPT-€" in fake.seen["prompt"]
        if kind == "claude":
            assert fake.seen["system"] == "SYSTEM-TEXT"
            assert fake.seen["mcp"]["mcpServers"]["worker"]["env"] == tool_env
        else:
            assert fake.seen["prompt"].startswith("SYSTEM-TEXT")
            assert fake.seen["env"]["WORKER_RUN_TOKEN"] == "tok-123456789"


@pytest.mark.parametrize("kind", ["claude", "codex"])
async def test_R18_what_an_engine_starts_can_see_that_it_is_of_a_run(fake: Fake, kind: str) -> None:
    fake.replay(_fixture_for(kind))
    request = fake.request(tool_env={"WORKER_RUN_TOKEN": "tok-123456789"})
    await collect(fake.engine(kind).run(request))
    assert fake.seen["env"]["WORKER_RUN_ID"] == request.run_id
    if kind == "codex":  # the token stays hidden from its commands, and this one does not
        (hidden,) = [a for a in fake.seen["args"] if "shell_environment_policy.exclude" in a]
        assert "WORKER_RUN_TOKEN" in hidden
        assert "WORKER_RUN_ID" not in hidden


@dataclass(frozen=True)
class _WithCommands(RunRequest):
    allow_commands: tuple[tuple[str, ...], ...] = ()


async def test_claude_access_levels(fake: Fake) -> None:
    async def args(request: RunRequest) -> list[str]:
        fake.replay("claude_tools")
        await collect(fake.engine("claude").run(request))
        found: list[str] = fake.seen["args"]
        return found

    def value(found: list[str], flag: str) -> str:
        return found[found.index(flag) + 1]

    read = await args(fake.request("read_only"))
    assert value(read, "--setting-sources") == ""
    assert "--strict-mcp-config" in read
    assert "--restricted" in read
    assert value(read, "--permission-mode") == "dontAsk"
    assert value(read, "--tools") == "Read,Grep,Glob"
    assert "--allowedTools" not in read

    write = await args(fake.request("workspace_write"))
    assert value(write, "--tools") == "Read,Grep,Glob,Edit,Write"

    commands = (("pytest", "-q"), ("sh", "-c", "rm *"), ("uv", "run", "a b"))
    with_commands = await args(
        _WithCommands("r", "p", fake.workspace, "workspace_write", allow_commands=commands)
    )
    assert value(with_commands, "--tools").endswith(",Bash")
    allowed = with_commands[with_commands.index("--allowedTools") + 1 :]
    assert "Bash(pytest -q)" in allowed
    assert "Bash(uv run 'a b')" in allowed
    assert not any("*" in rule for rule in allowed)

    full = await args(fake.request("full"))
    assert value(full, "--permission-mode") == "bypassPermissions"
    assert "--restricted" not in full


async def test_codex_access_levels(fake: Fake) -> None:
    for access, sandbox in [
        ("read_only", "read-only"),
        ("workspace_write", "workspace-write"),
        ("full", "danger-full-access"),
    ]:
        fake.replay("codex_tools")
        await collect(fake.engine("codex").run(fake.request(access)))  # type: ignore[arg-type]
        args = fake.seen["args"]
        assert args[args.index("--sandbox") + 1] == sandbox
        assert 'approval_policy="never"' in args
        assert "--ignore-user-config" in args
        assert "--ignore-rules" in args
        assert ("--web-search" in args) == (access != "full")
        windows = sys.platform == "win32" and access == "workspace_write"
        assert ('windows.sandbox="unelevated"' in args) == windows


# --- any command ----------------------------------------------------------------------------------


async def test_HE03_a_plain_command_works_as_an_engine(fake: Fake) -> None:
    code = "import sys, pathlib; pathlib.Path('out.txt').write_text(sys.stdin.read()); print('ok')"
    engine = CommandEngine("writer", CommandSpec(argv=(sys.executable, "-c", code)))
    events = await collect(engine.run(fake.request("workspace_write")))
    finished = finish_of(events)
    assert (finished.status, finished.text, finished.cost_microusd) == ("ok", "ok", None)
    assert (fake.workspace / "out.txt").read_text("utf-8") == "do it"
    assert Note("access_not_enforced", {"asked": "workspace_write"}) in events
    assert engine.probe().available


async def test_HE03_prompt_as_a_file_json_lines_and_model(fake: Fake) -> None:
    rows = [
        {"type": "message", "role": "user", "content": "echo"},
        {"type": "message", "role": "assistant", "content": "hello "},
        {"type": "message", "role": "assistant", "content": "there"},
    ]
    (fake.folder / "replay.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    engine = CommandEngine(
        "j",
        CommandSpec(
            argv=(sys.executable, _FAKE, "replay", str(fake.folder), "{prompt_file}"),
            prompt="file",
            output="jsonl",
            text_key="content",
            text_when={"type": "message", "role": "assistant"},
            model_args=("-m", "{model}"),
        ),
    )
    finished = finish_of(await collect(engine.run(fake.request("full", model="m1"))))
    assert finished.text == "hello there"
    assert fake.seen["prompt_file"] == "do it"
    assert fake.seen["prompt"] == ""
    assert fake.seen["args"][-2:] == ["-m", "m1"]
    assert not Path(fake.seen["args"][0]).exists(), "the prompt file is removed"


async def test_a_command_refuses_an_access_level_it_has_no_arguments_for(fake: Fake) -> None:
    engine = fake.engine("command", access_args={"full": ("--yes",)})
    finished = finish_of(await collect(engine.run(fake.request("read_only"))))
    assert finished.status == "error"
    assert "full" in (finished.error or "")
    assert not (fake.folder / "seen.json").exists()


def test_every_preset_is_valid_and_says_it_is_untested() -> None:
    for name in PRESETS:
        spec = preset(name)
        assert "untested" in spec.detail
        assert "untested" in CommandEngine(name, spec).probe().detail


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node to start an npm shim")
async def test_an_engine_behind_an_npm_shim_runs_without_cmd(fake: Fake, tmp_path: Path) -> None:
    script = tmp_path / "npm" / "node_modules" / "t" / "cli.js"
    script.parent.mkdir(parents=True)
    script.write_text("console.log(process.argv.slice(2).join('|'))", "utf-8")
    shim = tmp_path / "npm" / "t.cmd"
    shim.write_text('"%_prog%"  "%dp0%\\node_modules\\t\\cli.js" %*\r\n', "utf-8")
    shim.chmod(0o755)
    engine = CommandEngine("t", CommandSpec(argv=(str(shim), "a&b", "%PATH%", '"q"')))
    finished = finish_of(await collect(engine.run(fake.request("full"))))
    assert finished.text == 'a&b|%PATH%|"q"'


async def test_claude_refusals_in_a_real_stream_are_failed_tool_calls(fake: Fake) -> None:
    fake.replay("claude_denied")
    events = await collect(fake.engine("claude").run(fake.request("workspace_write")))
    assert finish_of(events).status == "ok"
    names = {e.id: e.name for e in events if isinstance(e, ToolStarted)}
    results = [(names[e.id], e.ok) for e in events if isinstance(e, ToolFinished)]
    assert results == [("Bash", True), ("Bash", False), ("Write", False)]
