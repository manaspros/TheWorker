"""`worker ask`: the person asks about a task, or a program in their name does."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from cli_support import Run, only_task
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from theworker_harness.core import asks, tasks
from theworker_harness.home import Home

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
from session_support import AGENT_ID, Claude

pytest_plugins = ("cli_fixtures",)

BECAUSE = "I chose port 4117, because 4000 is taken by the printer."


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """A person at a terminal, whatever runs the tests."""
    for name in [*os.environ]:
        if not name.startswith(("CLAUDE", "CODEX_", "WORKER_RUN_")) and "AGENT" not in name:
            continue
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


# --- Sessions outside -----------------------------------------------------------------------------


@pytest.fixture
def session(tmp_path: Path, workspace: Path, terminal: pytest.MonkeyPatch) -> str:
    root = tmp_path / "dot-claude"
    terminal.setenv("CLAUDE_CONFIG_DIR", str(root))
    terminal.setenv("CODEX_HOME", str(tmp_path / "dot-codex"))
    made = Claude(workspace)
    made.person("Move the server.")
    made.says(BECAUSE)
    made.write(root)
    made.live(root, "port mover", status="idle")
    helper = Claude(workspace, agent=AGENT_ID)
    helper.person("Find the printer.")
    helper.says("It is in the hall.")
    helper.meta(root, "find the printer")
    return made.session


def test_the_person_asks_about_their_own_sessions(cli: Run, home: Home, session: str) -> None:
    out = ok(cli, "ask", "--sessions")
    assert f"claude:{session} 'port mover', waits" in out
    assert f"claude:{session}/{AGENT_ID} 'find the printer'" in out
    for wanted in (session, session[:8], "port mover"):
        assert BECAUSE in ok(cli, "ask", "--session", wanted)
    assert "in the hall" in ok(cli, "ask", "--session", session, "--agent", "find the printer")
    out = ok(cli, "ask", "--session", session, "Why that port?")
    assert "ask-rules --outside-usd 1" in out
    code, out = cli("ask", "--session", "nobody")
    assert (code, "no such session" in out) == (1, True)
    for wrong in (("--agent", "x"), ("--sessions", "x"), ("--session", session, "a", "b")):
        assert cli("ask", *wrong)[0] == 2


def test_the_day_limit_for_outside_is_set_by_a_person(
    cli: Run, home: Home, terminal: pytest.MonkeyPatch
) -> None:
    assert "may cost nothing" in ok(cli, "ask-rules")
    assert "$1.50 a day" in ok(cli, "ask-rules", "--outside-usd", "1.5")
    assert cli("ask-rules", "--outside-usd", "-1")[0] == 1
    terminal.setenv("CLAUDECODE", "1")
    assert cli("ask-rules", "--outside-usd", "9")[0] == 1
    assert asks.outside_limit(home.db.read()) == 1_500_000


def test_a_person_switches_copies_on_and_off(
    cli: Run, home: Home, terminal: pytest.MonkeyPatch
) -> None:
    assert "Copies of agents are off" in ok(cli, "ask-rules")
    code, out = cli("ask-rules", "--copies", "on")
    assert (code, "worker ask-rules --copies on --copies-usd 2" in out) == (2, True)
    assert "$1" in out  # what one of them can cost
    assert not asks.copies_on(home.db.read())
    for wrong in ("0", "-1", "nan", "inf"):
        assert cli("ask-rules", "--copies", "on", "--copies-usd", wrong)[0] == 2
    assert cli("ask-rules", "--copies-usd", "2")[0] == 2
    assert cli("ask-rules", "--copies", "off", "--copies-usd", "2")[0] == 2
    assert not asks.copies_on(home.db.read())
    out = ok(cli, "ask-rules", "--copies", "on", "--copies-usd", "2.5")
    assert "A copy of an agent may answer" in out
    assert "$2.50 a day" in out
    assert "$0.06" in out
    assert "$1" in out
    assert out == ok(cli, "ask-rules")
    assert "Copies of agents are off" in ok(cli, "ask-rules", "--copies", "off")
    task_id = tasks.create(home, "local", "Do it", home.path)
    code, out = cli("ask", task_id, "Why?", "--exact")
    assert (code, "ask-rules --copies on" in out) == (1, True)
    assert cli("ask", task_id, "--exact")[0] == 2
    terminal.setenv("CLAUDECODE", "1")
    assert cli("ask-rules", "--copies", "on", "--copies-usd", "2")[0] == 1
    assert cli("ask", task_id, "Why?", "--exact")[0] == 1
    assert not asks.copies_on(home.db.read())


def test_the_server_shows_how_to_add_it_and_changes_nothing(
    cli: Run, home: Home, session: str, terminal: pytest.MonkeyPatch
) -> None:
    out = ok(cli, "ask-server")
    assert "claude mcp add worker-ask -- worker ask-server" in out
    assert "codex mcp add worker-ask -- worker ask-server" in out
    assert not list(home.path.parent.rglob("settings.json"))
    terminal.setenv("WORKER_RUN_ID", "run_1")
    assert cli("ask-server")[0] == 1


async def test_the_server_speaks_over_stdio(cli: Run, home: Home, session: str) -> None:
    env = {**os.environ, "CLAUDECODE": "1", "WORKER_HOME": str(home.path)}
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "theworker_harness.cli", "ask-server"], env=env
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        result = await client.call_tool("ask", {"agent": session})
        assert BECAUSE in str(result.content[0])
