"""The `programs` table. Everything works inside the caller's transaction.

A program is `running` in the run that started it, `waiting` while a person has to answer for its
call, `going` while the harness continues it, and `over` for good.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from ..store.db import canonical, new_id, now, stamp

# Where a saved state is kept in `secrets`, plus the program's id.
SECRET = "program/"  # noqa: S105
CLAIM = "program.claim."  # plus its id, in `settings`: who goes on with it
_DEAD_AFTER_S = 60.0


def open_one(
    tx: sqlite3.Connection,
    *,
    bot_id: str,
    actor: str,
    run_id: str,
    task_id: str | None,
    chat_id: str | None,
    code: str,
    links: dict[str, int],
) -> str | None:
    """A new one, or None while the task or chat has one that is not over."""
    program_id, at = new_id("prog"), now()
    try:
        tx.execute(
            "INSERT INTO programs(id, bot_id, actor, run_id, task_id, chat_id, code, status, links,"
            " created_at, alive_at) VALUES (?,?,?,?,?,?,?,'running',?,?,?)",
            (program_id, bot_id, actor, run_id, task_id, chat_id, code, canonical(links), at, at),
        )
    except sqlite3.IntegrityError as error:
        if "programs" not in str(error) and "one_program" not in str(error):
            raise
        return None
    return program_id


def get(conn: sqlite3.Connection, program_id: str) -> sqlite3.Row:
    row: sqlite3.Row = conn.execute("SELECT * FROM programs WHERE id = ?", (program_id,)).fetchone()
    return row


def of_call(conn: sqlite3.Connection, call_id: str) -> sqlite3.Row | None:
    """The program that is not over and is at this call."""
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM programs WHERE call_id = ? AND ended_at IS NULL", (call_id,)
    ).fetchone()
    return row


def live(conn: sqlite3.Connection, scope: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM programs WHERE coalesce(task_id, chat_id) = ? AND ended_at IS NULL", (scope,)
    ).fetchone()
    return row


def carried(conn: sqlite3.Connection, call_id: str) -> bool:
    """Whether the harness is continuing the program of this call, and is still alive."""
    row = of_call(conn, call_id)
    return row is not None and row["status"] == "going" and not stale(row)


def stale(row: sqlite3.Row) -> bool:
    return str(row["alive_at"]) < stamp(datetime.now(UTC) - timedelta(seconds=_DEAD_AFTER_S))


def beat(tx: sqlite3.Connection, program_id: str) -> None:
    tx.execute(
        "UPDATE programs SET alive_at = ? WHERE id = ? AND ended_at IS NULL", (now(), program_id)
    )


def note(tx: sqlite3.Connection, program_id: str, entry: dict[str, str]) -> None:
    row = get(tx, program_id)
    if row["ended_at"] is None:
        log = json.loads(row["log"])
        # Each call is listed once, whoever saw it end.
        log = [e for e in log if e.get("call") != entry["call"]] + [entry]
        tx.execute("UPDATE programs SET log = ? WHERE id = ?", (canonical(log), program_id))


def close(tx: sqlite3.Connection, program_id: str) -> bool:
    """For good, and the saved state goes with it, and the call it had not sent. False if it was
    over."""
    from ..connect import rows  # `connect` imports this module

    rows.cancel_calls(
        tx,
        "id = (SELECT call_id FROM programs WHERE id = ? AND ended_at IS NULL)",
        (program_id,),
        "The program that asked for it has ended.",
    )
    at = now()
    done = tx.execute(
        "UPDATE programs SET status = 'over', ended_at = ?, alive_at = ?"
        " WHERE id = ? AND ended_at IS NULL",
        (at, at, program_id),
    )
    tx.execute("DELETE FROM secrets WHERE id = ?", (SECRET + program_id,))
    tx.execute("DELETE FROM settings WHERE key = ?", (CLAIM + program_id,))
    return done.rowcount == 1


def made_so_far(row: sqlite3.Row, args: bool = True) -> str:
    """The calls a program made, one on each line."""
    lines = [
        f"{number}. {entry['tool']}{' ' + entry['args'] if args else ''}: {entry['result']}"
        for number, entry in enumerate(json.loads(row["log"]), 1)
    ]
    return "\n".join(lines) or "none"


def withheld(row: sqlite3.Row, why: str) -> str:
    """The report of a program that read something which may not be given any more. What it
    passed to a tool can quote that too, so only the names and how each call ended are left."""
    return (
        f"{why + ' ' if why else ''}What the program printed and passed to the tools is not given"
        f" any more. Calls it made:\n{made_so_far(row, args=False)}\nDo not repeat calls that are"
        " done, or whose outcome is unknown."
    )


def done_so_far(conn: sqlite3.Connection, call_id: str) -> str | None:
    """For the card of a call that a program waits for."""
    row = of_call(conn, call_id)
    if row is None:
        return None
    return (
        "A program makes this call. One yes covers this call only.\n"
        f"It is call number {len(json.loads(row['log'])) + 1} of the program.\n"
        f"Calls it has made:\n{made_so_far(row)}\n\nThe program:\n{row['code']}"
    )
