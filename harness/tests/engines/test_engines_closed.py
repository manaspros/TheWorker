"""Nothing of the person's other sessions, apps and hooks reaches a run of ours."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from engine_support import collect, finish_of
from test_engines_adapters import Fake

import theworker_harness
from theworker_harness.types import Access, Note

pytest_plugins = ("test_engines_adapters",)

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
    assert fake.seen["settings"] == {"crossSessionInbound": "refuse"}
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


STARTS = {
    "claude": {"engines/claude.py:_argv": _run, "engines/claude_reader.py:_argv": _read},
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
        assert fake.seen.get("settings") == {"crossSessionInbound": "refuse"}, place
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
