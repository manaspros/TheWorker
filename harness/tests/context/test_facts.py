"""The notebook of decisions. Each numbered test is a way in which its first design broke."""

from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

import pytest

from theworker_harness.connect import bots
from theworker_harness.context.facts import Facts, line, render
from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach, bot_scope, project_of, reach_of
from theworker_harness.core import chat, forget, notices, tasks
from theworker_harness.home import Home
from theworker_harness.store.db import now
from theworker_harness.types import Contract, Limits, ToolContext, ToolError

DAY = "2027-0{}-01T09:00:00.000000Z"


@pytest.fixture
def facts(home: Home) -> Facts:
    return Facts(home.db)


def present(facts: Facts, owner: str = "local", reach: Reach | None = None) -> dict[str, str]:
    return {f.name: f.value for f in facts.all(owner, reach or Reach())}


def test_a_new_value_closes_the_old_one_and_both_stay(home: Home, facts: Facts) -> None:
    old = facts.remember(home.owner, "billing port", "8080", at=DAY.format(1))
    new = facts.remember(home.owner, "Billing  Port", "9090", at=DAY.format(3))
    assert present(facts) == {"Billing Port": "9090"}
    closed = facts.get(home.owner, old.id)
    assert (closed.closed_why, closed.closed_by) == ("replaced", new.id)
    assert "NO LONGER, replaced on 2027-03-01" in line(closed)
    assert "said 2027-03-01" in line(new)
    assert facts.remember(home.owner, "billing port", "9090") == new, (
        "the same again is nothing new"
    )


def test_HF09_1_a_scope_has_one_present_value(home: Home, facts: Facts) -> None:
    facts.remember(home.owner, "port", "1", project="C:/w")
    with pytest.raises(sqlite3.IntegrityError), home.db.tx() as tx:
        tx.execute(
            "INSERT INTO facts(id, owner, project, name, key, relation, value, learned_at)"
            " VALUES ('x', ?, 'C:/w', 'port', 'port', 'is', '2', 'x')",
            (home.owner,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"), home.db.tx() as tx:
        tx.execute(
            "INSERT INTO facts(id, owner, project, name, key, relation, value, learned_at)"
            " VALUES ('x', ?, NULL, 'port', 'port', 'is', '2', 'x')",
            (home.owner,),
        )


def test_HF09_2_the_kind_of_thing_makes_no_second_value(home: Home) -> None:
    """There is no kind in the table at all. Two things need two names."""
    columns = {c["name"] for c in home.db.read().execute("PRAGMA table_info(facts)")}
    assert "kind" not in columns


def test_HF09_3_a_past_value_is_past_and_a_coming_one_is_refused(home: Home, facts: Facts) -> None:
    facts.remember(home.owner, "port", "8080", at=DAY.format(5))
    past = facts.remember(home.owner, "port", "5050", until=DAY.format(3), at=DAY.format(5))
    assert present(facts) == {"port": "8080"}
    assert "it held until 2027-03-01" in line(past)
    with pytest.raises(ToolError, match="not what will be"):
        facts.remember(home.owner, "port", "9999", since="2999-01-01")
    with pytest.raises(ToolError, match="before it began"):
        facts.remember(
            home.owner, "port", "1", since=DAY.format(3), until=DAY.format(2), at=DAY.format(5)
        )


def test_HF09_4_wrong_only_when_the_person_says_so(home: Home, facts: Facts) -> None:
    first = facts.remember(home.owner, "port", "1")
    second = facts.remember(home.owner, "port", "2")
    facts.remember(home.owner, "port", "3", wrong=True)
    assert facts.get(home.owner, first.id).closed_why == "replaced"
    assert facts.get(home.owner, second.id).closed_why == "wrong"


def test_HF09_5_what_a_new_value_closes_is_known_before(home: Home, facts: Facts) -> None:
    test = facts.remember(home.owner, "billing port in test", "8080", "decided")
    assert facts.would_close(home.owner, "billing port in test", "decided") == test
    assert facts.would_close(home.owner, "billing port", "decided") is None
    assert facts.would_close(home.owner, "billing port in test", "is") is None
    facts.remember(home.owner, "billing port", "9090", "decided")
    assert len(present(facts)) == 2


def ctx(home: Home, folder: Path, talk: str | None = None, task: str | None = None) -> ToolContext:
    return ToolContext("r", home.owner, folder, "read_only", chat_id=talk, task_id=task)


def test_HF09_6_a_correction_reaches_the_bot_of_one_person(
    home: Home, facts: Facts, workspace: Path
) -> None:
    bot = bots.create(home, home.owner, "Helper")
    talk = chat.create_chat(home, home.owner, workspace, bot_id=bot)
    place = project_of(home.db, home.owner, workspace)
    conn = home.db.read()
    facts.remember(home.owner, "port", "9090", project=place, bot=bot_scope(conn, home.owner, bot))
    facts.remember(home.owner, "port", "7070", project=place)
    through = ctx(home, workspace, talk)
    assert present(facts, reach=reach_of(home.db, through)) == {"port": "7070"}
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p2','Ben','x')")
    bots.add_member(home, home.owner, bot, "p2")
    assert bot_scope(conn, home.owner, bot) == bot
    assert present(facts, reach=reach_of(home.db, through)) == {}, "others are in it now"


def test_HF09_7_the_folder_comes_before_everywhere_and_both_are_said(
    home: Home, facts: Facts
) -> None:
    facts.remember(home.owner, "port", "1")
    facts.remember(home.owner, "port", "2", project="C:/w")
    facts.remember(home.owner, "port", "3", project="C:/other")
    said = render(facts.search(home.owner, "which port", Reach("C:/w")))
    assert re.findall(r"- port (in this folder|everywhere else): (\d)", said) == [
        ("in this folder", "2"),
        ("everywhere else", "1"),
    ]


def test_HF09_8_a_subtask_has_the_facts_of_its_project(
    home: Home, facts: Facts, workspace: Path
) -> None:
    parent = tasks.create(home, home.owner, "Build", workspace)
    tree = home.path / "worktrees" / "task_child"
    tree.mkdir(parents=True)
    with home.db.tx() as tx:
        tasks.insert(
            tx,
            home,
            home.owner,
            "Part",
            tree,
            contract=Contract(),
            limits=Limits(),
            parent_id=parent,
            task_id="task_child",
        )
    facts.remember(home.owner, "port", "1", project=project_of(home.db, home.owner, workspace))
    assert present(facts, reach=reach_of(home.db, ctx(home, tree, task="task_child")))


def message(home: Home, talk: str, text: str) -> str:
    ident = f"msg_{len(text)}_{now()[-9:-1]}"
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,'person',?,?)",
            (ident, talk, text, now()),
        )
    return ident


def test_HF10_9_a_fact_goes_with_the_message_that_was_its_source(
    home: Home, facts: Facts, workspace: Path
) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    source = message(home, talk, "It is 9090")
    facts.remember(home.owner, "port", "9090", source=source)
    with home.db.tx() as tx:
        tx.execute("DELETE FROM messages WHERE id = ?", (source,))
        left = tx.execute("SELECT 1 FROM facts").fetchone()
    assert left is None


def test_HF10_10_a_forgotten_newer_value_does_not_bring_the_old_one_back(
    home: Home, facts: Facts, workspace: Path
) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    old = facts.remember(home.owner, "port", "8080")
    facts.remember(home.owner, "port", "9090", source=message(home, talk, "It is 9090"))
    forget.forget(home, "chat", talk)
    assert present(facts) == {}
    closed = facts.get(home.owner, old.id)
    assert (closed.closed_why, closed.closed_by) == ("replaced", None)
    assert "the newer value was forgotten" in line(closed)


def test_HF09_12_each_new_line_is_told_and_can_be_taken_back(home: Home, facts: Facts) -> None:
    old = facts.remember(home.owner, "port", "8080")
    new = facts.remember(home.owner, "port", "9090")
    assert "port, 9090" in notices.recent(home, home.owner)[0].text
    with pytest.raises(ToolError, match="newer one back first"):
        facts.undo(home.owner, old.id)
    facts.undo(home.owner, new.id)
    assert present(facts) == {"port": "8080"}
    facts.undo(home.owner, old.id)
    assert facts.all(home.owner, Reach(), closed=True) == []


def test_HF09_a_closed_value_is_never_given_as_present(home: Home, facts: Facts) -> None:
    """1,000 answers after 500 changes, by both ways of reading."""
    for n in range(50):
        for value in range(11):
            facts.remember(home.owner, f"service {n} port", f"v{n}-{value}")
    wrong = 0
    for n in range(50):
        for ask in range(20):
            said = render(facts.search(home.owner, f"port of service {n}, please ({ask})", Reach()))
            wrong += any(f"v{n}-{value} " in said for value in range(10))
    assert wrong == 0
    assert all(v.endswith("-10") for v in present(facts).values())


def test_a_fact_is_never_changed(home: Home, facts: Facts) -> None:
    facts.remember(home.owner, "port", "8080")
    with pytest.raises(sqlite3.IntegrityError, match="never changed"), home.db.tx() as tx:
        tx.execute("UPDATE facts SET value = '1'")


def test_only_rarer_words_bring_a_fact_in_and_the_room_is_kept(home: Home, facts: Facts) -> None:
    for n in range(60):
        facts.remember(home.owner, f"test server {n}", "x" * 300)
    facts.remember(home.owner, "test heron", "sleeps at noon")
    assert facts.search(home.owner, "please run the test", Reach()) == []
    assert facts.search(home.owner, "nothing of this", Reach()) == []
    assert render([]) == ""
    (only,) = facts.search(home.owner, "test the herons", Reach())
    assert only.name == "test heron"
    asked = "server " + " ".join(map(str, range(60)))
    assert tokens(render(facts.search(home.owner, asked, Reach()))) <= 400


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("", "x"),
        ("x", " "),
        ("x" * 81, "y"),
        ("x", "y" * 401),
        ("key", "sk-ant-api03-" + "Zq7x" * 12),
    ],
)
def test_what_the_notebook_does_not_take(facts: Facts, name: str, value: str) -> None:
    with pytest.raises(ToolError):
        facts.remember("local", name, value)


def test_HF13_only_one_module_reads_the_facts(home: Home, facts: Facts) -> None:
    import theworker_harness

    root = Path(theworker_harness.__file__).parent
    named = re.compile(r"\b(FROM|INTO|JOIN|UPDATE|TABLE)\s+facts\b", re.I)
    found = [p for p in root.rglob("*.py") if named.search(p.read_text("utf-8"))]
    assert [p.name for p in found] == ["facts.py"]
    asked = [
        ast.unparse(n)
        for n in ast.walk(ast.parse(found[0].read_text("utf-8")))
        if isinstance(n, ast.Constant | ast.JoinedStr) and named.search(ast.unparse(n))
    ]
    assert [query for query in asked if "owner" not in query] == []
    before = render(facts.search("local", "port", Reach()))
    facts.remember("p2", "port", "1")
    assert render(facts.search("local", "port", Reach())) == before == ""
