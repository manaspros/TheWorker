"""What a subtask finds out in its own worktree belongs to the project, as far as the files agree."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest
from core_support import has, make, start_repo

from theworker_harness.context.findings import Findings
from theworker_harness.context.tools import context_tools
from theworker_harness.core import life, orchestrate, tasks
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.types import Finding, ToolContext, ToolError

ASKED = "Which port is used?"


@dataclass
class Family:
    home: Home
    parent: Path
    one: Path
    two: Path
    ids: list[str]

    def report(self, folder: Path, path: str = "port.txt", quote: str = "port = 81") -> Finding:
        return Findings(self.home.db).report(
            ToolContext("r1", self.home.owner, folder, "workspace_write", task_id="t"),
            ASKED,
            {
                "status": "found",
                "answer": "81",
                "evidence": [{"path": path, "line": 1, "quote": quote}],
            },
            ["text 'port'"],
        )

    def known(self, folder: Path, owner: str | None = None) -> list[str]:
        found = Findings(self.home.db).current(owner or self.home.owner, folder)
        return [f.id for f in found]


async def split(home: Home, parent_id: str, *names: str) -> list[str]:
    parts = [Part(name, name, has("done.txt")) for name in names]
    ids = orchestrate.split(home, home.owner, parent_id, parts)
    for one in ids:
        assert await orchestrate.prepare(home, life.load(home.db.read(), one)) is None
    return ids


@pytest.fixture
async def family(home: Home, workspace: Path) -> Family:
    start_repo(workspace, {"port.txt": "port = 81\n", "sub/port.txt": "port = 81\n"})
    ids = await split(home, make(home, workspace), "one", "two")
    one, two = (tasks.get(home, home.owner, i).workspace for i in ids)
    assert len({one, two, workspace}) == 3
    return Family(home, workspace, one, two, ids)


async def test_the_parent_and_the_siblings_find_it(family: Family) -> None:
    made = family.report(family.one)
    assert family.known(family.one) == [made.id]
    assert family.known(family.parent) == [made.id]
    assert family.known(family.two) == [made.id]
    for folder in (family.parent, family.two):
        ctx = ToolContext("r2", family.home.owner, folder, "read_only", task_id="other")
        tools = {t.name: t for t in context_tools(family.home)}
        assert made.id in tools["recall"].handler(ctx, {"id": made.id})
        assert "Already known" in tools["find"].handler(ctx, {"question": ASKED})
    # And the other way round.
    ours = family.report(family.parent, "sub/port.txt")
    assert family.known(family.two) == [ours.id]


async def test_a_grandchild_belongs_to_the_same_project(family: Family) -> None:
    (deep,) = await split(family.home, family.ids[0], "deeper")
    folder = tasks.get(family.home, family.home.owner, deep).workspace
    made = family.report(folder)
    assert family.known(family.parent) == family.known(family.two) == [made.id]


async def test_each_reader_compares_with_its_own_copy(family: Family) -> None:
    (family.one / "port.txt").write_text("port = 99\n", "utf-8")
    made = family.report(family.one, quote="port = 99")
    assert family.known(family.one) == [made.id]
    assert family.known(family.parent) == [], "it has not been merged"
    assert family.known(family.two) == []
    (family.parent / "port.txt").write_bytes((family.one / "port.txt").read_bytes())
    assert family.known(family.parent) == [made.id]
    (family.one / "port.txt").write_text("port = 7\n", "utf-8")
    assert family.known(family.one) == []


async def test_other_line_ends_are_not_other_content(family: Family) -> None:
    """Git may write a worktree's files with the line ends of the computer."""
    (family.one / "port.txt").write_bytes(b"port = 81\r\n")
    (family.two / "port.txt").write_bytes(b"port = 81\n")
    (family.parent / "port.txt").write_bytes(b"port = 81\n")
    made = family.report(family.one)
    assert family.known(family.two) == family.known(family.parent) == [made.id]
    (family.two / "port.txt").write_bytes(b"port = 81\nport = 82\n")
    assert family.known(family.two) == []


async def test_nobody_else_and_no_other_folder_gets_it(family: Family, tmp_path: Path) -> None:
    made = family.report(family.one)
    with family.home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('b', 'B', '2027')")
    recall = next(t for t in context_tools(family.home) if t.name == "recall").handler
    for folder in (family.one, family.two, family.parent):
        assert family.known(folder, owner="b") == []
        theirs = ToolContext("r", "b", folder, "read_only")
        with pytest.raises(ToolError):
            recall(theirs, {"id": made.id})
    other = tmp_path / "other"
    other.mkdir()
    (other / "port.txt").write_bytes((family.one / "port.txt").read_bytes())
    assert family.known(other) == []
    # Another owner's own finding, made in our worktree's folder, does not reach our project.
    theirs = ToolContext("r", "b", family.one, "read_only")
    claim = {
        "status": "found",
        "answer": "81",
        "evidence": [{"path": "port.txt", "line": 1, "quote": "port = 81"}],
    }
    Findings(family.home.db).report(theirs, "What do they ask?", claim, ["a"])
    assert family.known(family.parent) == [made.id]
    assert family.known(family.parent, owner="b") == []
