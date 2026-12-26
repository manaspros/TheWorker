"""`worker ask`: the person asks about a task, or a program in their name does."""

from __future__ import annotations

import pytest
from cli_support import Run, only_task

from theworker_harness.core import asks
from theworker_harness.home import Home

pytest_plugins = ("cli_fixtures",)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """A person at a terminal, whatever runs the tests."""
    for name in ("CLAUDECODE", "AI_AGENT", "WORKER_RUN_ID", "WORKER_RUN_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("theworker_harness.connect.person.in_a_run", lambda: False)
    monkeypatch.setattr("theworker_harness.connect.person._terminal", lambda: True)
    return monkeypatch


def ok(cli: Run, *args: str) -> str:
    code, out = cli(*args)
    assert code == 0, out
    return out


def test_ask_lists_shows_and_answers(cli: Run, home: Home, terminal: pytest.MonkeyPatch) -> None:
    assert "no other task" in ok(cli, "ask")
    cli("do", "Paint the wall", "--file-check", "wall.txt")
    task = only_task(cli)
    assert "Paint the wall" in ok(cli, "ask")
    assert "All done." in ok(cli, "ask", task[:12])
    out = ok(cli, "ask", task, "Which colour did you take?")
    assert "was not answered" in out
    (row,) = home.db.read().execute("SELECT asked_by, outside, question FROM asks").fetchall()
    assert tuple(row) == ("person", 0, "Which colour did you take?")


def test_a_program_that_asks_is_no_person(
    cli: Run, home: Home, terminal: pytest.MonkeyPatch
) -> None:
    cli("do", "Paint the wall", "--file-check", "wall.txt")
    task = only_task(cli)
    terminal.setenv("CLAUDECODE", "1")
    ok(cli, "ask", task, "Which colour did you take?")
    terminal.delenv("CLAUDECODE")
    terminal.setattr("theworker_harness.connect.person._terminal", lambda: False)
    ok(cli, "ask", task, "Which colour did you take?")
    rows = home.db.read().execute("SELECT asked_by, outside FROM asks").fetchall()
    assert [tuple(r) for r in rows] == [("agent", 1), ("agent", 1)]


def test_a_run_of_ours_uses_its_tool(cli: Run, terminal: pytest.MonkeyPatch) -> None:
    terminal.setenv("WORKER_RUN_ID", "run_1")
    code, out = cli("ask")
    assert code == 1
    assert "its tool" in out


def test_only_a_person_changes_the_rules(
    cli: Run, home: Home, terminal: pytest.MonkeyPatch
) -> None:
    out = ok(cli, "ask-rules")
    assert "stay with their own provider" in out
    out = ok(cli, "ask-rules", "--allow", "OpenAI", "anthropic")
    assert "openai to anthropic" in out
    assert asks.pairs(home, "local") == [("openai", "anthropic")]
    ok(cli, "ask-rules", "--forbid", "openai", "anthropic")
    assert asks.pairs(home, "local") == []
    terminal.setenv("AI_AGENT", "x")
    code, out = cli("ask-rules", "--allow", "openai", "anthropic")
    assert code == 1
    assert "person at a terminal" in out
    assert asks.pairs(home, "local") == []
    ok(cli, "ask-rules")  # looking is free


def test_an_unknown_task_is_said_plainly(cli: Run, terminal: pytest.MonkeyPatch) -> None:
    code, out = cli("ask", "none", "Why?")
    assert code == 1
    assert "no such task" in out
