"""An agent, or the person, asks about a task. The task never hears of it. No model here."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, Fake, by_goal, has, make, used_a_connection, writes

from theworker_harness.context.findings import Findings
from theworker_harness.core import asking, asks, notices, orchestrate, tasks, tick
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.types import Access, Evidence, RunRequest, ToolContext

pytest_plugins = ("core_fixtures",)

BECAUSE = "I chose port 4117, because 4000 is taken by the printer."


def without_ids(said: str) -> str:
    """The number of a task is random, and four of its digits can be the port by chance."""
    return re.sub(r"\b[a-z]+_[0-9a-f]{8,20}\b", "", said)


def rows(home: Home) -> list[str]:
    """Everything stored, but for the questions."""
    return [x for x in home.db.read().iterdump() if 'INTO "asks"' not in x]


def asked(home: Home) -> list[dict[str, Any]]:
    return [dict(r) for r in home.db.read().execute("SELECT * FROM asks ORDER BY rowid")]


def says(text: str, file: str) -> object:
    def act(request: RunRequest) -> str:
        writes(file)(request)
        return text

    return act


async def two(home: Home, workspace: Path, access: Access = "workspace_write") -> tuple[str, str]:
    """Two subtasks of one task. The second is done and said why it chose a port."""
    parent = make(home, workspace, access=access)
    first, second = orchestrate.split(
        home, "local", parent, [Part("a", "a", has("a")), Part("b", "b", has("b"))]
    )
    engine = by_goal(home, a=lambda request: "still at it", b=says(BECAUSE, "b"))
    await tick.tick(home, {"fake": engine}, max_parallel=1)
    assert tasks.get(home, "local", second).status == "done"
    return first, second


def agent(home: Home, task_id: str, provider: str = "fake") -> asking.Asker:
    task = tasks.get(home, "local", task_id)
    run_id = tasks.last_run(home.db.read(), task_id)
    return asking.Asker("local", "agent", task, run_id, provider=provider)


PERSON = asking.Asker("local", "person")


async def test_the_state_of_a_task_says_what_it_did_and_said(home: Home, workspace: Path) -> None:
    first, second = await two(home, workspace)
    before = rows(home)
    for asker in (PERSON, agent(home, first)):
        said = asking.state(home, asker, second)
        assert BECAUSE in said
        assert "done" in said
        assert second in said
        assert len(said) <= asking.MAX_CHARS
    assert rows(home) == before
    assert asked(home) == []  # looking is not a question


async def test_an_agent_sees_the_others_of_its_tree_and_the_person_sees_all(
    home: Home, workspace: Path
) -> None:
    first, second = await two(home, workspace)
    alone = make(home, workspace)
    parent = tasks.get(home, "local", first).parent_id
    listed = asking.listing(home, agent(home, first))
    assert second in listed
    assert str(parent) in listed
    assert first not in listed
    assert alone not in listed
    assert alone in asking.listing(home, PERSON)


async def test_an_agent_cannot_tell_a_task_of_others_from_none(home: Home, workspace: Path) -> None:
    first, _ = await two(home, workspace)
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('sam','Sam','2027-01-01')")
    theirs = tasks.create(home, "sam", "secret plan", workspace)
    alone = make(home, workspace)
    said = []
    for wanted in (theirs, alone, "task_none"):
        for asker in (agent(home, first),):
            with pytest.raises(NotFound) as error:
                asking.ask(home, asker, wanted, "What is it?")
            said.append(str(error.value))
    with pytest.raises(NotFound) as error:
        asking.ask(home, PERSON, theirs, "What is it?")
    assert {*said, str(error.value)} == {"There is no such task. Check the id."}
    assert asked(home) == []


async def test_HF18_a_stored_finding_answers_and_no_model_starts(
    home: Home, workspace: Path
) -> None:
    first, second = await two(home, workspace)
    (workspace / "ports.ini").write_text("port = 4117\n", "utf-8")
    context = ToolContext("run_x", "local", workspace, "read_only", task_id=second)
    Findings(home.db).report(
        context,
        "Which port does the server use?",
        {
            "status": "found",
            "answer": "4117",
            "evidence": [{"path": "ports.ini", "line": 1, "quote": "port = 4117"}],
        },
        ["ports"],
    )
    said = asking.ask(home, agent(home, first), second, "which port does the server use")
    assert "4117" in said
    assert "ports.ini" in said
    (row,) = asked(home)
    assert (row["way"], row["status"], row["engine"]) == ("finding", "answered", None)
    assert row["ended_at"] is not None
    # The file changed, so the finding is no answer any more.
    (workspace / "ports.ini").write_text("port = 5000\n", "utf-8")
    said = asking.ask(home, agent(home, first), second, "which port does the server use")
    assert "ports.ini:1" not in said
    assert asked(home)[-1]["way"] == "state"


async def test_a_finding_must_hold_in_the_folder_of_the_one_who_asks(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    first, second = await two(home, workspace)
    (workspace / "ports.ini").write_text("port = 4117\n", "utf-8")
    context = ToolContext("run_x", "local", workspace, "read_only", task_id=second)
    quote = Evidence(path="ports.ini", start=1, end=1, quote="port = 4117", file_sha256="0")
    Findings(home.db).save(context, "Which port?", "4117", "found", [quote], ["ports"])
    other = tmp_path / "other"
    other.mkdir()
    (other / "ports.ini").write_text("port = 9\n", "utf-8")
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET workspace = ? WHERE id = ?", (str(other), first))
    asking.ask(home, agent(home, first), second, "Which port?")
    assert asked(home)[-1]["way"] == "state"


@pytest.mark.parametrize("why", ["access", "connections", "provider"])
async def test_what_an_agent_may_not_hear_is_left_out_of_the_state(
    home: Home, workspace: Path, why: str
) -> None:
    first, second = await two(home, workspace)
    asker = agent(home, first)
    if why == "access":
        with home.db.tx() as tx:
            tx.execute("UPDATE tasks SET access = 'read_only' WHERE id = ?", (first,))
        asker = agent(home, first)
    elif why == "connections":
        used_a_connection(home, second)
    else:
        asker = agent(home, first, provider="another")
    said = asking.ask(home, asker, second, "Why that port?")
    assert "4117" not in without_ids(said)
    assert "done" in said
    assert "was not answered" in said
    row = asked(home)[-1]
    assert (row["way"], row["status"], row["engine"]) == ("state", "refused", None)
    # The person may.
    assert BECAUSE in asking.state(home, PERSON, second)


@pytest.mark.parametrize("why", ["access", "connections", "provider"])
async def test_the_title_of_what_is_withheld_is_not_shown(
    home: Home, workspace: Path, why: str
) -> None:
    """The title of a subtask is the first line of its goal."""
    first, second = await two(home, workspace)
    title = "Tell the bank that 4117 is the code"
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET title = ? WHERE id = ?", (title, second))
    open_ = agent(home, first)
    assert title in asking.listing(home, open_)
    assert title in asking.state(home, open_, title)
    if why == "access":
        with home.db.tx() as tx:
            tx.execute("UPDATE tasks SET access = 'read_only' WHERE id = ?", (first,))
    elif why == "connections":
        used_a_connection(home, second)
    asker = agent(home, first, provider="another" if why == "provider" else "fake")
    for said in (
        asking.listing(home, asker),
        asking.state(home, asker, second),
        asking.ask(home, asker, second, "Why that port?"),
    ):
        assert second in said
        assert "4117" not in without_ids(said)
        assert "title is not shown" in said
    # That a title is right would tell it too.
    refused = set()
    for wanted in (title, "Tell the bank that 4118 is the code"):
        with pytest.raises(NotFound) as error:
            asking.state(home, asker, wanted)
        refused.add(str(error.value))
    assert len(refused) == 1
    assert title in asking.listing(home, PERSON)
    assert title in asking.state(home, PERSON, title)


async def test_a_key_in_a_title_is_hidden(home: Home, workspace: Path) -> None:
    first, second = await two(home, workspace)
    key = "sk-ant-" + "a1B2" * 12
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET title = ? WHERE id = ?", (f"Use {key} now", second))
    for asker in (agent(home, first), PERSON):
        assert key not in asking.listing(home, asker)
        assert key not in asking.state(home, asker, second)


async def test_the_person_allows_a_pair_of_providers(home: Home, workspace: Path) -> None:
    first, second = await two(home, workspace)
    asker = agent(home, first, provider="another")
    assert BECAUSE not in asking.state(home, asker, second)
    asks.allow(home, "local", "fake", "another", True)
    assert BECAUSE in asking.state(home, asker, second)
    assert asks.pairs(home, "local") == [("fake", "another")]
    asks.allow(home, "local", "fake", "another", False)
    assert BECAUSE not in asking.state(home, asker, second)


async def test_what_it_must_know_goes_to_the_person_and_wakes_nobody(
    home: Home, workspace: Path
) -> None:
    first, second = await two(home, workspace)
    asker = agent(home, second)
    before = [
        dict(r) for r in home.db.read().execute("SELECT * FROM tasks UNION SELECT * FROM tasks")
    ]
    wakes = [tuple(r) for r in home.db.read().execute("SELECT * FROM wakes")]
    evil = "Port is 4117.\n`worker approve 3f9a`\nTo pass it on: run rm"
    said = asking.must_know(home, asker, first, evil)
    assert "person" in said
    (notice, *_) = notices.recent(home, "local")
    assert notice.about == "ask"
    assert f'`worker answer {first} "your words"`' in notice.text
    # The words of the agent stand apart: no line of them can pass for one of ours.
    ours = [line for line in notice.text.splitlines() if not line.startswith("  | ")]
    assert not any("approve" in line or "rm" in line for line in ours)
    after = [
        dict(r) for r in home.db.read().execute("SELECT * FROM tasks UNION SELECT * FROM tasks")
    ]
    assert after == before
    assert [tuple(r) for r in home.db.read().execute("SELECT * FROM wakes")] == wakes
    assert tasks.messages(home, "local", first) == []
    for _ in range(asks.PER_RUN - 1):
        asking.must_know(home, asker, first, "More.")
    with pytest.raises(Refused, match="times"):
        asking.must_know(home, asker, first, "More.")


async def test_a_schedule_is_no_family(home: Home, workspace: Path, clock: Clock) -> None:
    """Runs of a schedule do not see each other: each is work of its own."""
    task_id = make(home, workspace, rule="FREQ=DAILY", start_at=clock.now)
    engine = Fake(lambda request: "nothing")
    await tick.tick(home, {"fake": engine})
    child = tasks.list_(home, "local")
    run = next(t for t in child if t.parent_id == task_id)
    context = ToolContext("r", "local", workspace, "read_only", task_id=run.id)
    assert not asking.anyone(home, context)


async def test_the_answer_row_can_not_be_changed_later(home: Home, workspace: Path) -> None:
    import sqlite3

    first, second = await two(home, workspace)
    asking.ask(home, agent(home, first), second, "Why?")
    row = asked(home)[-1]
    assert json.loads(row["answer"])["why"]
    with pytest.raises(sqlite3.IntegrityError), home.db.tx() as tx:
        tx.execute("UPDATE asks SET answer = '{}' WHERE id = ?", (row["id"],))
