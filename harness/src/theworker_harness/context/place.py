"""Whose and which work a text belongs to: the project, and what a run may read of its owner's.

Worked out from stored rows, never from an argument of a tool.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..store.db import Db
from ..types import ToolContext


def project_of(db: Db, owner: str, workspace: Path) -> str:
    """The folder that a subtask's worktree was made from, or the folder itself."""
    folder = workspace.resolve()
    trees = (db.path.parent / "worktrees").resolve()
    while folder.is_relative_to(trees) and folder != trees:
        row = (
            db.read()
            .execute(
                "SELECT t.workspace AS own, p.workspace AS parent FROM tasks t"
                " JOIN tasks p ON p.id = t.parent_id AND p.owner = t.owner"
                " WHERE t.id = ? AND t.owner = ?",
                (folder.relative_to(trees).parts[0], owner),
            )
            .fetchone()
        )
        if row is None or Path(row["own"]).resolve() != folder:
            break
        folder = Path(row["parent"]).resolve()
    return str(folder)


@dataclass(frozen=True)
class Reach:
    """What of its owner's records is read. The owner is asked for apart, always."""

    project: str | None = None  # None: every folder
    bots: tuple[str, ...] | None = None  # '' is work without a bot. None: all
    engine: str | None = None  # what other engines said is left out. None: nothing is


def alone_with(conn: sqlite3.Connection, owner: str) -> tuple[str, ...]:
    """The bots that nobody else is a member of. What this person does through one of them is
    their own work, until a second member comes."""
    rows = conn.execute(
        "SELECT bot_id FROM bot_members GROUP BY bot_id HAVING count(*) = 1 AND max(person) = ?"
        " ORDER BY bot_id",
        (owner,),
    )
    return tuple(r["bot_id"] for r in rows)


def bot_scope(conn: sqlite3.Connection, owner: str, bot_id: str | None) -> str:
    """Under which bot something is written down: '' is one's own work, also through a bot that
    nobody else uses, so that a correction reaches both."""
    return "" if bot_id is None or bot_id in alone_with(conn, owner) else bot_id


def reach_of(db: Db, ctx: ToolContext) -> Reach:
    """A run reads its own project. Through a bot that others use too, only what this person did
    with this bot."""
    conn = db.read()
    row = conn.execute(
        "SELECT bot_id FROM tasks WHERE id = ? UNION ALL SELECT bot_id FROM chats WHERE id = ?",
        (ctx.task_id, ctx.chat_id),
    ).fetchone()
    bot, own = row["bot_id"] if row else None, ("", *alone_with(conn, ctx.owner))
    bots = own if bot is None or bot in own else (bot,)
    run = conn.execute("SELECT engine, model FROM runs WHERE id = ?", (ctx.run_id,)).fetchone()
    return Reach(
        project_of(db, ctx.owner, ctx.workspace),
        bots,
        said_by(run["engine"], run["model"]) if run else "",
    )


def said_by(engine: str, model: str | None) -> str:
    """As the triggers of step 10 write it: behind the built-in engine may be any provider."""
    return f"{engine}/{model or ''}" if engine == "native" else engine
