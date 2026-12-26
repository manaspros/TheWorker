"""The tool `ask` as an engine has it: only with somebody to ask, and only while its run goes on."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest
from core_support import Fake, by_goal, has, make, writes

from theworker_harness import mcp_server
from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Scripted
from theworker_harness.toolbox import control_tools
from theworker_harness.types import RunRequest, ToolContext, ToolError, ToolSpec

pytest_plugins = ("core_fixtures",)


def names(home: Home, request: RunRequest) -> set[str]:
    """What `worker mcp` offers this run."""
    assert request.task_id is not None
    context = ToolContext(request.run_id, "local", request.cwd, request.access, request.task_id)
    return {t.name for t in mcp_server.offered(home, EngineControls(home), context)}


async def test_only_a_task_with_others_around_it_is_shown_the_tool(
    home: Home, workspace: Path
) -> None:
    seen: dict[str, set[str]] = {}

    def look(request: RunRequest) -> str:
        seen[request.goal] = names(home, request)
        return ""

    make(home, workspace)
    parent = make(home, workspace)
    orchestrate.split(home, "local", parent, [Part("one", "one", has("a"))])
    await tick.tick(home, {"fake": Fake(look)}, max_parallel=1)
    assert "ask" not in seen["Do the thing"]
    assert "ask" in seen["one"]
    assert "ask_person" in seen["Do the thing"]


async def test_the_built_in_engine_shows_it_by_the_same_rule(home: Home, workspace: Path) -> None:
    offered: list[set[str]] = []

    def look(_system: str, _messages: object, tools: Sequence[ToolSpec]) -> str:
        offered.append({tool.name for tool in tools})
        return "Nothing to do."

    engine = NativeEngine(
        home, Scripted([look] * 2), extra_tools=control_tools(EngineControls(home))
    )
    make(home, workspace)
    parent = make(home, workspace)
    orchestrate.split(home, "local", parent, [Part("one", "one", has("a"))])
    await tick.tick(home, {"native": engine}, max_parallel=1)
    assert ["ask" in tools for tools in offered] == [False, True]


async def test_the_tool_lists_shows_and_answers(home: Home, workspace: Path) -> None:
    said: dict[str, str] = {}
    (tool,) = [t for t in control_tools(EngineControls(home)) if t.name == "ask"]
    contexts = []

    def second(request: RunRequest) -> str:
        context = ToolContext(request.run_id, "local", workspace, request.access, request.task_id)
        contexts.append(context)
        said["list"] = tool.handler(context, {})
        said["state"] = tool.handler(context, {"agent": "a"})  # a whole title will do
        said["question"] = tool.handler(context, {"agent": ids[0], "question": "Why?"})
        said["tell"] = tool.handler(context, {"agent": str(parent), "tell": "The port moved."})
        for wrong in ({"question": "Why?"}, {"agent": "a", "question": "x", "tell": "y"}):
            with pytest.raises(ToolError):
                tool.handler(context, wrong)
        with pytest.raises(ToolError, match="limits"):
            tool.handler(context, {"agent": "a", "limits": 3})
        writes("b")(request)
        return ""

    def first(request: RunRequest) -> str:
        writes("a")(request)
        return "I chose blue, because red was sold out."

    parent = make(home, workspace)
    ids = orchestrate.split(
        home, "local", parent, [Part("a", "a", has("a")), Part("b", "b", has("b"), needs=("a",))]
    )
    await tick.tick(home, {"fake": by_goal(home, a=first, b=second)}, max_parallel=1)
    assert ids[0] in said["list"]
    assert "red was sold out" in said["state"]
    assert "was not answered" in said["question"]
    assert "person is told" in said["tell"]
    assert tasks.get(home, "local", ids[1]).status == "done"
    # When the run is over, its tools are too.
    with pytest.raises(ToolError):
        tool.handler(contexts[0], {"agent": ids[0]})
