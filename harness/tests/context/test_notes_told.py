"""Notes of a task reach its next run, inside a limit."""

from __future__ import annotations

import re
from pathlib import Path

from theworker_harness.context.messages import tokens
from theworker_harness.context.tools import context_tools
from theworker_harness.core import life, prompts, tasks
from theworker_harness.home import Home
from theworker_harness.types import ToolContext

LIMIT = 800


def note(home: Home, folder: Path, scope: str, text: str, owner: str | None = None) -> None:
    ctx = ToolContext("r1", owner or home.owner, folder, "read_only", task_id=scope)
    tool = next(t for t in context_tools(home) if t.name == "note")
    tool.handler(ctx, {"text": text})


def told(home: Home, task_id: str, *, tools: bool = True) -> str:
    task = life.load(home.db.read(), task_id)
    _, prompt = prompts.build(home, task, reason="", tools=tools)
    found = re.search(r"Notes of earlier runs[^\n]*:\n<(data-\w+)>.*?</\1>", prompt, re.S)
    return found[0] if found else ""


def test_the_next_run_is_told_the_notes_newest_first(home: Home, workspace: Path) -> None:
    task_id = tasks.create(home, home.owner, "Fix the printer", workspace)
    assert told(home, task_id) == ""
    note(home, workspace, task_id, "We keep port 81.")
    note(home, workspace, task_id, "The driver is the old one.")
    block = told(home, task_id)
    assert 0 < block.index("The driver is the old one.") < block.index("We keep port 81.")
    assert "did not fit" not in block

    other = tasks.create(home, home.owner, "Something else", workspace)
    note(home, workspace, task_id, "Theirs.", owner="someone-else")
    assert told(home, other) == ""
    assert "Theirs." not in told(home, task_id)


def test_many_and_long_notes_stay_inside_the_limit(home: Home, workspace: Path) -> None:
    task_id = tasks.create(home, home.owner, "Fix the printer", workspace)
    for n in range(40):
        note(home, workspace, task_id, f"Note {n}. " + "पंक्ति " * 500)
    for tools in (True, False):
        block = told(home, task_id, tools=tools)
        assert tokens(block) <= LIMIT
        shown = re.findall(r"Note (\d+)\.", block)
        assert shown[0] == "39", "the newest is there, however long it is"
        assert shown == sorted(shown, key=int, reverse=True)
        assert "(cut" in block
        assert f"{40 - len(shown)} older" in block
        assert ("recall" in block) == tools


def test_the_tool_promises_what_happens(home: Home) -> None:
    tool = next(t for t in context_tools(home) if t.name == "note")
    assert "newest" in tool.description
    assert "Later runs of this task see it." not in tool.description
