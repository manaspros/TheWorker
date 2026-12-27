"""`worker remember`: a dated note that the search finds."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from theworker_harness.context.place import Reach, project_of, reach_of
from theworker_harness.context.records import Records, render
from theworker_harness.core import forget, notes, notices, prompts, tasks
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.types import ToolContext


def found(home: Home, words: str, reach: Reach | None = None, owner: str | None = None) -> str:
    return render(Records(home.db).search(owner or home.owner, words, reach or Reach()))


def test_HF07_a_note_is_found_by_the_person_and_by_an_agent_in_its_folder(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    notes.remember(home, home.owner, workspace, "  The billing port is 4117 ")
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    ctx = ToolContext("r", home.owner, workspace, "read_only", task_id=task)
    told = found(home, "billing port", reach_of(home.db, ctx))
    assert "the person wrote down: The billing port is 4117" in told
    other = tmp_path / "other"
    other.mkdir()
    elsewhere = Reach(project_of(home.db, home.owner, other))
    assert "4117" not in found(home, "billing port", elsewhere)
    assert "4117" not in found(home, "billing port", owner="p2")


def test_HF09_a_newer_note_comes_first_and_both_have_their_day(home: Home, workspace: Path) -> None:
    old = notes.remember(home, home.owner, workspace, "The billing port is 8080")
    with home.db.tx() as tx:
        tx.execute("UPDATE records SET at = '2026-01-02T09:00:00.000000Z' WHERE ref = ?", (old,))
    notes.remember(home, home.owner, workspace, "The billing port is 9090")
    told = found(home, "billing port")
    assert 0 < told.index("9090") < told.index("- 2026-01-02 the person") < told.index("8080")


def test_every_note_is_told_and_can_be_taken_back(home: Home, workspace: Path) -> None:
    note = notes.remember(home, home.owner, workspace, "The billing port is 4117")
    assert note in notices.recent(home, home.owner)[0].text
    assert "4117" not in notices.recent(home, home.owner)[0].text
    assert "4117" in found(home, "billing")
    forget.forget(home, "note", note)
    assert "4117" not in found(home, "billing")
    assert notices.recent(home, home.owner) == []


@pytest.mark.parametrize("text", ["", "  ", "x" * 2_001, "key sk-ant-api03-" + "Zq7x" * 12])
def test_what_a_note_does_not_take(home: Home, workspace: Path, text: str) -> None:
    with pytest.raises(CoreError):
        notes.remember(home, home.owner, workspace, text)
    assert not home.db.read().execute("SELECT 1 FROM notes").fetchone()


def test_HF09_in_1000_answers_the_newest_value_is_first_and_each_line_has_its_day(
    home: Home, workspace: Path
) -> None:
    """20 services, each changed four times through `worker remember`."""
    at = {}
    for change in range(5):
        for n in range(20):
            note = notes.remember(home, home.owner, workspace, f"service {n} port: v{n}x{change}")
            at[note] = f"2026-0{change + 1}-{n + 1:02}T09:00:00.000000Z"
    with home.db.tx() as tx:
        tx.executemany("UPDATE records SET at = ? WHERE ref = ?", [(d, i) for i, d in at.items()])
    asked = ("port of service {}", "service {} port", "which port has service {}?", "{} service")
    wrong = 0
    for n in range(20):
        for times in range(50):
            told = found(home, asked[times % 4].format(n))
            lines = [line for line in told.splitlines() if line.startswith("- ")]
            assert all(re.match(r"- 2026-0\d-\d\d the person wrote down: ", x) for x in lines)
            mine = [line for line in lines if f"v{n}x" in line]
            wrong += not mine[0].endswith(f"v{n}x4")
    assert wrong == 0


def test_HF08_a_prompt_is_the_same_with_and_without_a_record(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing of the record goes into a prompt by itself. An agent asks for it with `recall`."""
    monkeypatch.setattr("secrets.token_hex", lambda size: "0" * size)
    ident = tasks.create(home, home.owner, "Change the billing port", workspace)
    task = tasks.get(home, home.owner, ident)
    before = prompts.build(home, task, reason="", tools=True)
    notes.remember(home, home.owner, workspace, "The billing port is 4117")
    tasks.create(home, home.owner, "The billing port must stay below 5000", workspace)
    assert "4117" in found(home, "billing port")
    assert prompts.build(home, task, reason="", tools=True) == before
