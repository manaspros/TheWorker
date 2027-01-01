"""Nothing of the person's other sessions, apps and hooks reaches a run of ours."""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from engine_support import collect, finish_of, pid_alive
from test_engines_adapters import Fake

import theworker_harness
from theworker_harness.engines.claude_copy import ClaudeCopy, Last
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.process import clean_env, output_of
from theworker_harness.types import Access, Note

pytest_plugins = ("test_engines_adapters",)

FAKE_CLI = str(Path(__file__).with_name("fake_cli.py"))

# As `codex features list` of 0.180.0 writes them, without most of its lines.
FEATURES = """\
apps                                     stable             true
apps_mcp_path_override                   removed            false
browser_use                              stable             true
computer_use                             stable             true
goals                                    stable             true
hooks                                    stable             true
multi_agent                              deprecated         true
multi_agent_v2                           stable             false
plugin_hooks                             removed            false
plugins                                  stable             true
shell_tool                               stable             true
"""
EVERY = [
    (access, session, tools)
    for access in ("read_only", "workspace_write", "full")
    for session in (None, "00000000-0000-4000-8000-000000000000")
    for tools in ({}, {"WORKER_RUN_TOKEN": "tok-123456789"})
]


def switched_off(args: list[str]) -> list[str]:
    return [args[i + 1] for i, part in enumerate(args) if part == "--disable"]


@pytest.mark.parametrize(("access", "session", "tools"), EVERY)
async def test_claude_refuses_messages_of_other_sessions(
    fake: Fake, access: Access, session: str | None, tools: dict[str, str]
) -> None:
    fake.replay("claude_tools")
    request = fake.request(access, session_id=session, tool_env=tools)
    assert finish_of(await collect(fake.engine("claude").run(request))).status == "ok"
    settings = dict(fake.seen["settings"])
    # With full access there is also the hook that holds what cannot be undone, and nothing else.
    hooks = settings.pop("hooks", None)
    assert (hooks is not None) == (access == "full")
    if hooks is not None:
        assert [entry["matcher"] for entry in hooks["PreToolUse"]] == ["Bash|PowerShell|Monitor"]
        assert "theworker_harness.hold_hook" in hooks["PreToolUse"][0]["hooks"][0]["args"]
    assert settings == {"crossSessionInbound": "refuse"}
    assert fake.seen["args"].count("--settings") == 1


@pytest.mark.parametrize(("access", "session", "tools"), EVERY)
async def test_codex_starts_without_the_persons_apps_plugins_hooks_and_agents(
    fake: Fake, access: Access, session: str | None, tools: dict[str, str]
) -> None:
    (fake.folder / "features.txt").write_text(FEATURES, "utf-8")
    fake.replay("codex_tools")
    request = fake.request(access, session_id=session, tool_env=tools)
    events = await collect(fake.engine("codex").run(request))
    assert finish_of(events).status == "ok"
    args = fake.seen["args"]
    assert set(switched_off(args)) == {
        "apps", "browser_use", "computer_use", "hooks", "multi_agent", "multi_agent_v2", "plugins",
    }  # fmt: skip
    if session:
        assert args.index("--disable") < args.index("resume")
    assert not [e for e in events if isinstance(e, Note) and e.kind == "features_not_switched_off"]


async def test_a_codex_that_lacks_a_feature_is_not_given_its_name(fake: Fake) -> None:
    """Codex refuses to start on `--disable` with a name that it does not know."""
    (fake.folder / "features.txt").write_text("hooks   experimental   true\n", "utf-8")
    fake.replay("codex_tools")
    await collect(fake.engine("codex").run(fake.request()))
    assert switched_off(fake.seen["args"]) == ["hooks"]


async def test_a_codex_that_cannot_list_its_features_runs_and_says_so(fake: Fake) -> None:
    (fake.folder / "features.txt").unlink()
    fake.replay("codex_tools")
    events = await collect(fake.engine("codex").run(fake.request()))
    assert finish_of(events).status == "ok"
    assert "--disable" not in fake.seen["args"]
    assert [e.kind for e in events if isinstance(e, Note)].count("features_not_switched_off") == 1


async def test_codex_is_asked_once_for_the_same_program(fake: Fake) -> None:
    """The question comes before the time limit of a run starts, so it must not come each time."""
    fake.replay("codex_tools")
    bin_ = fake.folder / "codex" / "bin"
    bin_.mkdir(parents=True)
    program = bin_ / "codex.py"
    shutil.copy(Path(__file__).with_name("fake_cli.py"), program)
    about = bin_.parent / "package.json"
    about.write_text('{"version": "0.180.0"}', "utf-8")
    command = [sys.executable, str(program), "replay", str(fake.folder)]
    engine = CodexEngine(fake.home, command=command)

    async def asked_after_a_run() -> int:
        await collect(engine.run(fake.request()))
        return len((fake.folder / "asked.txt").read_text())

    assert await asked_after_a_run() == 1
    assert await asked_after_a_run() == 1
    assert switched_off(fake.seen["args"]) == ["hooks"]

    # An update. npm gives all files the same old date, and the first file is often the same.
    (fake.folder / "features.txt").write_text("apps   stable   true\n", "utf-8")
    about.write_text('{"version": "0.181.0"}', "utf-8")
    assert await asked_after_a_run() == 2
    assert switched_off(fake.seen["args"]) == ["apps"]
    with program.open("a") as file:
        file.write("# changed\n")
    assert await asked_after_a_run() == 3
    assert await asked_after_a_run() == 3

    # A program behind a launcher can change without a trace. Then the run fails, once.
    (fake.folder / "replay.jsonl").write_text("", "utf-8")
    assert await asked_after_a_run() == 3
    assert await asked_after_a_run() == 4


async def test_a_codex_that_could_not_say_is_asked_again(fake: Fake) -> None:
    (fake.folder / "features.txt").rename(fake.folder / "later.txt")
    fake.replay("codex_tools")
    engine = fake.engine("codex")
    await collect(engine.run(fake.request()))
    (fake.folder / "later.txt").rename(fake.folder / "features.txt")
    await collect(engine.run(fake.request()))
    assert switched_off(fake.seen["args"]) == ["hooks"]


@pytest.mark.parametrize("hangs", [True, False])
def test_a_short_question_ends_in_time_with_all_that_it_started(
    tmp_path: Path, hangs: bool
) -> None:
    """Its child holds the pipe open, which once made a limit of 3 s last 26 s."""
    code = (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(25)'])\n"
        f"pathlib.Path({str(tmp_path / 'pid')!r}).write_text(str(child.pid))\n"
        "print('0.180.0', flush=True); print('more', file=sys.stderr, flush=True)\n"
        f"time.sleep({25 if hangs else 0})\n"
    )
    began = time.monotonic()
    if hangs:
        with pytest.raises(subprocess.TimeoutExpired):
            output_of([sys.executable, "-c", code], clean_env(), timeout_s=3)
    else:
        assert output_of([sys.executable, "-c", code], clean_env()) == (0, "0.180.0\nmore")
    assert time.monotonic() - began < 15
    pid = int((tmp_path / "pid").read_text())
    for _ in range(100):
        if not pid_alive(pid):
            return
        time.sleep(0.05)
    pytest.fail("what it started still runs")


def starts() -> dict[str, list[str]]:
    """Every function of ours that writes a command line for a `claude` or `codex` that works, and
    is not only asked for its version, its sign-in or its features."""
    root = Path(theworker_harness.__file__).parent
    found: dict[str, list[str]] = {"claude": [], "codex": []}
    for file in root.rglob("*.py"):
        for function in ast.walk(ast.parse(file.read_text("utf-8"))):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for line in ast.walk(function):
                if not isinstance(line, ast.List | ast.Tuple):
                    continue
                words = [x.value for x in line.elts if isinstance(x, ast.Constant)]
                command = any(
                    isinstance(x, ast.Starred) and ast.unparse(x.value).endswith("command")
                    for x in line.elts
                )
                named = {"claude", "codex"} & {w for w in words if isinstance(w, str)}
                place = f"{file.relative_to(root).as_posix()}:{function.name}"
                if {"-p", "--print"} & {*words} and (command or isinstance(line, ast.List)):
                    found["claude"].append(place)
                elif "exec" in words and (command or named):
                    found["codex"].append(place)
    return found


async def _run(fake: Fake, name: str) -> None:
    fake.replay(f"{name}_tools")
    await collect(fake.engine(name).run(fake.request()))


async def _read(fake: Fake, name: str) -> None:
    fake.replay(f"{name}_tools")
    (reader,) = fake.engine(name).readers()  # type: ignore[attr-defined]
    await reader.read("x", "y", timeout_s=30, max_microusd=1)


async def _copy(fake: Fake, name: str) -> None:
    fake.replay(f"{name}_tools")
    last = Last("claude-opus-5-6", 1_000, 300, 0)
    command = (sys.executable, FAKE_CLI, "replay", str(fake.folder))
    access = ("--restricted", "--permission-mode", "dontAsk", "--tools", "Read")
    copy = ClaudeCopy(
        command, clean_env(), "s", "run_1", fake.workspace, last, access, (), ("x",), fake.folder
    )
    await copy.ask("y", timeout_s=30, max_microusd=1)


STARTS = {
    "claude": {
        "engines/claude.py:_argv": _run,
        "engines/claude_reader.py:_argv": _read,
        "engines/claude_copy.py:_argv": _copy,
    },
    "codex": {"engines/codex.py:_argv": _run},
}


async def test_every_start_of_an_engine_is_closed_to_the_persons_other_sessions(fake: Fake) -> None:
    """A new place that starts one is not in the list above, and has to be added to be tried."""
    (fake.folder / "features.txt").write_text(FEATURES, "utf-8")
    assert {name: sorted(places) for name, places in starts().items()} == {
        name: sorted(places) for name, places in STARTS.items()
    }
    for place, start in STARTS["claude"].items():
        await start(fake, "claude")
        args = fake.seen["args"]
        settings = fake.seen["settings"]
        # Only a copy is offered tools that none may run. The one hook is ours.
        assert (settings.pop("hooks", None) is not None) == (start is _copy), place
        assert settings == {"crossSessionInbound": "refuse"}, place
        assert args[args.index("--setting-sources") + 1] == "", place
        assert "--strict-mcp-config" in args, place
    for place, start in STARTS["codex"].items():
        await start(fake, "codex")
        assert {"--ignore-user-config", "--ignore-rules"} <= {*fake.seen["args"]}, place
        assert {"apps", "hooks", "plugins"} <= {*switched_off(fake.seen["args"])}, place


def test_only_one_place_writes_each_command_line() -> None:
    """So that a new way to start an engine cannot forget the above."""
    source = Path(theworker_harness.__file__).parent
    written: dict[str, list[str]] = {"--setting-sources": [], "--ignore-user-config": []}
    for file in source.rglob("*.py"):
        text = file.read_text("utf-8")
        for flag, places in written.items():
            places += [file.name] * len(re.findall(f'"{flag}"', text))
    assert written == {"--setting-sources": ["claude.py"], "--ignore-user-config": ["codex.py"]}
