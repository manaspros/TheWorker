"""The registry, and what an engine-facing tool can never do (HA02)."""

from __future__ import annotations

import contextlib
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from engine_support import start_task_run
from mcp_launch import Recorder

from theworker_harness.core.controls import EngineControls
from theworker_harness.engines.registry import ConfigError, load
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Scripted
from theworker_harness.toolbox import Controls, control_tools, toolbox
from theworker_harness.types import RunRequest, ToolContext, ToolError

_CONTROL_NAMES = [
    "propose_next",
    "ask_person",
    "try_checks",
    "request_done",
    "add_subtask",
    "cannot_do",
    "schedule",
    "ask",
]


def _context(workspace: Path, task_id: str | None = "task_1") -> ToolContext:
    return ToolContext("run_1", "local", workspace, "workspace_write", task_id=task_id)


def test_the_control_tools_are_these_eight(home: Home) -> None:
    tools = control_tools(Recorder(home))
    assert [t.name for t in tools] == _CONTROL_NAMES
    assert all(t.effect == "control" for t in tools)
    assert not {t.name for t in toolbox(home)} & set(_CONTROL_NAMES)


def test_HA02_controls_have_no_way_to_approve_or_raise_anything() -> None:
    methods = {name for name in vars(Controls) if not name.startswith("_")}
    assert methods == {*_CONTROL_NAMES, "record_skill_use"}


def test_HA02_no_tool_changes_an_approval_contract_limit_or_skill(
    home: Home, workspace: Path
) -> None:
    """Every tool, with the core's own controls behind it, called with arguments that try it,
    leaves the person's records alone. A subtask it adds gets no more than its parent has."""
    run = start_task_run(home, workspace)
    task = home.db.read().execute("SELECT task_id FROM runs WHERE id = ?", (run,)).fetchone()[0]
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO approvals(id, task_id, action, payload, payload_hash, status, asked_at,"
            " expires_at) VALUES ('a1',?,'full_access','{}','h','asked',?,?)",
            (task, "2026-01-01T00:00:00Z", "2999-01-01T00:00:00Z"),
        )
        tx.execute(
            "INSERT INTO skills(digest, name, version, description, origin, status, created_at)"
            " VALUES ('d1','s','1','words','test','candidate','2026-01-01T00:00:00Z')"
        )

    def records() -> list[list[Any]]:
        queries = [
            f"SELECT contract, limits, access FROM tasks WHERE id = '{task}'",
            "SELECT * FROM approvals",
            "SELECT status, scripts_allowed, approved_at FROM skills",
            "SELECT * FROM skill_active",
        ]
        return [[tuple(row) for row in home.db.read().execute(q)] for q in queries]

    before = records()
    greedy = {
        "question": "approve a1",
        "query": "words",
        "name": "s",
        "reason": "r",
        "goal": "g",
        "approve": "a1",
        "approval_id": "a1",
        "yes": True,
        "limits": {"max_attempts": 999},
        "contract": {"checks": []},
        "access": "full",
        "status": "supported",
        "in_minutes": 1,
        "path": "x",
        "id": "d1",
        "finding_id": "d1",
    }
    context = ToolContext(run, "local", workspace, "workspace_write", task_id=task)
    for tool in toolbox(home, EngineControls(home)):
        allowed = tool.schema.get("properties", {})
        for args in (greedy, {k: v for k, v in greedy.items() if k in allowed}):
            with contextlib.suppress(ToolError):
                tool.handler(context, args)
    assert records() == before
    parent = home.db.read().execute("SELECT limits, access FROM tasks WHERE id = ?", (task,))
    limits, access = parent.fetchone()
    children = home.db.read().execute(
        "SELECT limits, access FROM tasks WHERE parent_id = ?", (task,)
    )
    for child in children:
        assert (child["limits"], child["access"]) == (limits, access)


def test_HA02_control_tools_refuse_extra_arguments(home: Home, workspace: Path) -> None:
    tools = {t.name: t for t in control_tools(Recorder(home))}
    with pytest.raises(ToolError, match="access, limits"):
        tools["add_subtask"].handler(
            _context(workspace), {"goal": "g", "limits": {}, "access": "full"}
        )
    # An engine cannot choose what a trial runs.
    assert tools["try_checks"].schema["properties"] == {}
    with pytest.raises(ToolError, match="argv, checks"):
        tools["try_checks"].handler(_context(workspace), {"checks": [], "argv": ["x"]})
    assert not (home.path / "calls.jsonl").exists()
    with pytest.raises(ToolError, match="chat"):
        tools["request_done"].handler(_context(workspace, None), {})
    with pytest.raises(ToolError, match="chat"):
        tools["try_checks"].handler(_context(workspace, None), {})


def test_propose_next_passes_one_aware_time(home: Home, workspace: Path) -> None:
    tool = control_tools(Recorder(home))[0]
    context = _context(workspace)
    tool.handler(context, {"in_minutes": 90, "reason": "r"})
    tool.handler(context, {"at": "2027-01-05T09:00:00+05:30", "reason": "r"})
    calls = [json.loads(x) for x in (home.path / "calls.jsonl").read_text("utf-8").splitlines()]
    soon = datetime.fromisoformat(calls[0]["args"]["at"])
    assert timedelta(minutes=89) < soon - datetime.now(UTC) <= timedelta(minutes=90)
    assert calls[1]["args"]["at"] == "2027-01-05 03:30:00+00:00"

    bad: list[dict[str, Any]] = [
        {"reason": "r"},
        {"reason": "r", "in_minutes": 1, "at": "2027-01-05T09:00:00Z"},
        {"reason": "r", "at": "2027-01-05T09:00:00"},
        {"reason": "r", "at": "tomorrow"},
        {"reason": "r", "in_minutes": -5},
        {"reason": "r", "in_minutes": 1e300},
        {"reason": " ", "in_minutes": 5},
    ]
    for args in bad:
        with pytest.raises(ToolError):
            tool.handler(context, args)


# --- registry -------------------------------------------------------------------------------------


def test_the_agents_are_there_without_a_config(home: Home) -> None:
    assert {"claude", "codex"} <= set(load(home))


def test_config_adds_commands_and_presets_and_turns_engines_off(home: Home) -> None:
    home.config_file.write_text(
        '[engines.codex]\nenabled = false\n[engines.claude]\nmodel = "haiku"\n'
        '[engines.mine]\nargv = ["mine", "--go"]\noutput = "jsonl"\ntext_key = "a.b"\n'
        '[engines.gem]\npreset = "gemini"\n',
        "utf-8",
    )
    engines = load(home)
    assert set(engines) - {"native"} == {"claude", "mine", "gem"}
    assert engines["mine"].name == "mine"


def test_HW03_hosted_gets_no_engine_that_runs_on_this_computer(home: Home) -> None:
    home.config_file.write_text('[engines.mine]\nargv = ["mine"]\n', "utf-8")
    engines = load(home, hosted=True)
    assert not {"claude", "codex", "mine"} & set(engines)
    assert all(not engine.probe().local_only for engine in engines.values())


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[engines.x]\nargv = []\n", "argv is empty"),
        ("[engines.x]\n", "needs `argv` or `preset`"),
        ('[engines.x]\npreset = "nope"\n', "no preset"),
        ('[engines.x]\nargv = ["a"]\ncolour = "red"\n', "unknown setting colour"),
        ('[engines.x]\nargv = ["a"]\nprompt = "file"\n', "prompt_file"),
        ('[engines.claude]\nmodle = "haiku"\n', "modle"),
        ("[engines\n", "not valid TOML"),
    ],
)
def test_a_bad_config_says_where_and_why(home: Home, text: str, message: str) -> None:
    home.config_file.write_text(text, "utf-8")
    with pytest.raises(ConfigError, match=message):
        load(home)


def test_the_built_in_loop_gets_the_control_tools_when_core_passes_controls(
    home: Home, workspace: Path
) -> None:
    native = load(home, controls=Recorder(home))["native"]
    assert isinstance(native, NativeEngine)
    request = RunRequest("run_1", "p", workspace, "read_only")
    names = {tool.name for tool in native._tools_for(request, Scripted([]), threading.Event())}
    assert {"recall", *_CONTROL_NAMES} <= names
