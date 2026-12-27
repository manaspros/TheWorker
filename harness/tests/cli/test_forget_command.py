"""`worker forget`: shows first, asks, and takes no yes from an agent or a script."""

from __future__ import annotations

from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.connect import person
from theworker_harness.core import chat, forget, tasks
from theworker_harness.home import Home

pytest_plugins = ("cli_fixtures",)


@pytest.fixture
def types(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the person at the terminal types next."""
    for name in (*person._OF_A_RUN, *person._OF_CLAUDE, *person._OF_OTHERS, person._OF_ANY):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("theworker_harness.connect.person.in_a_run", lambda: False)
    monkeypatch.setattr("theworker_harness.connect.person._terminal", lambda: True)
    typed: list[str] = []
    monkeypatch.setattr("builtins.input", lambda _question: typed.pop(0))
    return typed


def test_forget_asks_and_then_deletes(
    cli: Run, home: Home, workspace: Path, types: list[str]
) -> None:
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    types.append("yes")
    code, out = cli("forget", "task", task[:12])
    assert code != 0
    assert "Forget the task 'Feed the heron'?" in out
    assert "1 tasks, with their subtasks" in out
    assert "Files in your own folders" in out
    assert "Nothing was deleted" in out
    types.append("forget")
    code, out = cli("forget", "task", task[:12])
    assert code == 0, out
    assert "not found by these searches" in out
    assert not home.db.read().execute("SELECT 1 FROM tasks").fetchone()


def test_each_thing_is_found_by_its_name(
    cli: Run, home: Home, workspace: Path, types: list[str]
) -> None:
    talk = chat.create_chat(home, home.owner, workspace, title="Herons")
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_1','Asha','x')")
    types += ["forget", "forget", "forget"]
    assert cli("forget", "chat", talk[:12])[0] == 0
    assert cli("forget", "person", "asha")[0] == 0
    assert [r["id"] for r in home.db.read().execute("SELECT id FROM people")] == ["local"]
    tasks.create(home, home.owner, "Here", workspace)
    assert cli("forget", "project")[0] == 0
    assert not types
    assert "No task starts with" in cli("forget", "task", "zzz")[1]
    assert "Say which chat" in cli("forget", "chat")[1]
    assert "No connection starts with" in cli("forget", "connection", "zzz")[1]


def test_copies_from_before_an_update_are_asked_about_apart(
    cli: Run, home: Home, workspace: Path, types: list[str]
) -> None:
    copy = home.db.copy_of(9)
    for answer in ("no", "forget"):
        copy.write_bytes(b"old")
        task = tasks.create(home, home.owner, "Feed the heron", workspace)
        types += ["forget", answer]
        code, out = cli("forget", "task", task)
        assert code == 0
        assert copy.name in out
        assert copy.exists() == (answer == "no")


@pytest.mark.parametrize("name", ["CLAUDECODE", "AI_AGENT", "WORKER_RUN_ID"])
def test_an_agent_cannot_forget(
    cli: Run,
    home: Home,
    workspace: Path,
    types: list[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    monkeypatch.setenv(name, "1")
    types.append("forget")
    code, out = cli("forget", "task", task)
    assert code != 0
    assert "Only you can do this" in out
    assert types == ["forget"]
    assert home.db.read().execute("SELECT 1 FROM tasks").fetchone()


def test_what_is_not_finished_is_not_said_to_be_forgotten(
    cli: Run, home: Home, workspace: Path, types: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    monkeypatch.setattr(forget, "finish", lambda home: ["notes.jsonl: in use"])
    types.append("forget")
    code, out = cli("forget", "task", task)
    assert code != 0
    assert "Not finished yet" in out
    assert "notes.jsonl: in use" in out
    assert "goes on with it by itself" in out
    assert "It is forgotten" not in out
