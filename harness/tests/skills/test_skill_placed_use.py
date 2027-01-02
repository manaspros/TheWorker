"""A placed copy that a run of this harness loads is a use (docs/SKILLS.md)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from measure_kit import Tools
from skill_helpers import approved, make_skill

from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.skills import place
from theworker_harness.types import Contract, FileCheck, ToolFinished, ToolStarted


def run_with(home: Home, workspace: Path, *events: ToolStarted | ToolFinished) -> int:
    (workspace / "there.txt").write_text("x", "utf-8")
    task = tasks.create(
        home,
        home.owner,
        "x",
        workspace,
        engine="fake",
        access="workspace_write",
        # Passing, or two failures would suspend the skill and take the placed copy away.
        contract=Contract(checks=[FileCheck(path="there.txt")]),
    )
    asyncio.run(tick.tick(home, {"fake": Tools(events=list(events))}))
    rows = home.db.read().execute("SELECT count(*) FROM skill_uses WHERE task_id = ?", (task,))
    return int(rows.fetchone()[0])


def load(tool: str, given: dict[str, str], ok: bool = True) -> tuple[ToolStarted, ToolFinished]:
    return ToolStarted("c1", tool, given), ToolFinished("c1", ok, "text")


def test_HS17_a_load_of_an_unchanged_placed_copy_counts(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    approved(home, make_skill(tmp_path / "in"))
    placed = place.place(home, "tidy-notes", "claude", project=workspace)
    path = str(placed.path / "SKILL.md")
    assert run_with(home, workspace, *load("Skill", {"skill": "tidy-notes"})) == 1
    assert run_with(home, workspace, *load("Read", {"file_path": path})) == 1
    relative = ".claude/skills/tidy-notes/SKILL.md"
    assert run_with(home, workspace, *load("read_file", {"path": relative})) == 1
    # A load that failed, another file, a command that only names it, and no load at all.
    assert run_with(home, workspace, *load("Skill", {"skill": "tidy-notes"}, ok=False)) == 0
    assert run_with(home, workspace, *load("Read", {"file_path": str(workspace / "a")})) == 0
    assert run_with(home, workspace, *load("shell", {"command": f"cat {path}"})) == 0
    assert run_with(home, workspace) == 0
    # Changed by hand: not these bytes any more.
    (placed.path / "SKILL.md").write_text("other", "utf-8")
    assert run_with(home, workspace, *load("Skill", {"skill": "tidy-notes"})) == 0
    assert run_with(home, workspace, *load("Read", {"file_path": path})) == 0
