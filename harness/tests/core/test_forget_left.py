"""What a forget cannot delete is said also after a crash, and a session of it is not listed."""

from __future__ import annotations

import json
import os

from pathlib import Path

import pytest
from session_support import CLAUDE_ID, Claude

from theworker_harness.core import forget, notices, outside, tasks, tick
from theworker_harness.core.asking import Asker
from theworker_harness.core.errors import NotFound
from theworker_harness.home import Home
from theworker_harness.sessions.places import Sessions

pytest_plugins = ("core_fixtures",)


async def test_HF12_after_a_crash_lines_with_only_its_title_are_said(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id = tasks.create(home, "local", "Count the herons", workspace)
    log = home.path / "tick.log"
    log.write_text(f"started {task_id}\nCount the herons: done\nother\n", "utf-8")
    with monkeypatch.context() as cut:
        cut.setattr(forget, "finish", lambda home: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            forget.forget(home, "task", task_id)
    noted = home.db.read().execute("SELECT group_concat(ids) FROM forget_todo").fetchone()[0]
    assert "heron" not in noted
    await tick._tidy(home)
    assert log.read_text("utf-8") == "Count the herons: done\nother\n"
    (said,) = notices.recent(home, "local", about="forget")
    assert "tick.log: 1 of its lines" in said.text
    assert "heron" not in said.text


def with_session(home: Home, workspace: Path, there: Sessions) -> str:
    """A run of Claude Code that used a connection of ours, with its session file."""
    task_id = tasks.create(home, "local", "Read the board", workspace)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, engine_session, status, started_at)"
            " VALUES ('run_1',?,'claude',?,'ok','2027-01-04T10:00:00.000000Z')",
            (task_id, CLAUDE_ID),
        )
    made = Claude(workspace, CLAUDE_ID)
    made.person("Read the board.")
    made.calls("mcp__linear__list", {})
    made.says("There are two cards.")
    made.write(there.claude)
    return task_id


def connected(home: Home, task_id: str) -> None:
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO bots(id, name, created_by, created_at) VALUES ('bot_1','b','local','x')"
        )
        tx.execute(
            "INSERT INTO connections(id, bot_id, name, url, auth, created_at)"
            " VALUES ('conn_1','bot_1','linear','https://made.up/mcp','none','x')"
        )
        tx.execute(
            "INSERT INTO calls(id, connection_id, epoch, mode, actor, run_id, task_id, tool,"
            " args_hash, args_shown, status, created_at, expires_at, ended_at) VALUES"
            " ('call_1','conn_1',1,'shared','local','run_1',?,'list','h','{}','ok','x','x','x')",
            (task_id,),
        )


@pytest.mark.parametrize("what", ["connection", "task"])
def test_HF12_a_session_of_what_was_forgotten_is_not_listed(
    home: Home, workspace: Path, tmp_path: Path, what: str
) -> None:
    there = Sessions(tmp_path / "claude", tmp_path / "codex")
    task_id = with_session(home, workspace, there)
    connected(home, task_id)
    forget.forget(home, what, "conn_1" if what == "connection" else task_id)  # type: ignore[arg-type]
    for asker in (
        Asker("local", "person", folder=workspace),
        Asker("local", "agent", provider="anthropic", outside=True, folder=workspace),
    ):
        assert CLAUDE_ID not in outside.listing(home, asker, there)
        with pytest.raises(NotFound):
            outside.open_session(home, asker, there, f"claude:{CLAUDE_ID}")
    stored = home.db.read().execute("SELECT hash FROM unlisted_sessions").fetchall()
    assert CLAUDE_ID not in str([r["hash"] for r in stored])


def test_HF12_what_a_forget_of_the_version_before_left_to_do_is_done(home: Home) -> None:
    """Version 10 noted for the logs the ids alone."""
    log = home.path / "tick.log"
    log.write_text("started task_old\nother\n", "utf-8")
    with home.db.tx() as tx:
        ids = json.dumps(["task_old"])
        tx.execute("INSERT INTO forget_todo(what, ids) VALUES ('log', ?)", (ids,))
        tx.execute("INSERT INTO forget_todo(what) VALUES ('database')")
    assert forget.finish(home) == []
    assert log.read_text("utf-8") == "other\n"


async def test_HF12_a_log_that_stays_to_be_cleaned_is_told_about_once(
    home: Home, workspace: Path
) -> None:
    task_id = tasks.create(home, "local", "Count the herons", workspace)
    log = home.path / "tick.log"
    log.write_text(f"started {task_id}\nCount the herons: done\n", "utf-8")
    os.link(log, home.path / "second.name")
    forget.forget(home, "task", task_id)
    for _ in range(3):
        await tick._tidy(home)
    assert len(notices.recent(home, "local", about="forget")) <= 1
