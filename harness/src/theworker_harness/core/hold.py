"""Hold a command that cannot be undone until the person has said yes to exactly it (R4).

An engine's command is refused, the person is asked with the exact command, and the task waits for
their answer. Their yes lets that command run once. `engines/outward.py` says which commands these
are. Nothing here is offered to an engine.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..context import clean
from ..engines.outward import Hit
from ..home import Home
from ..store.db import canonical
from . import approvals, clock, life
from .errors import Refused

ACTION = "run_command"
_EXPIRES_S = 24 * 3600


def refusal(home: Home, run_id: str, hit: Hit, command: str | list[str], folder: str) -> str | None:
    """None when it may run now: the person's yes for it is used up by this. Else what the agent is
    told."""
    if hit.never:
        return f"Refused: {hit.why}. Do not try another way to do it."
    row = home.db.read().execute("SELECT task_id FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None or row["task_id"] is None:
        return (
            f"Held: this cannot be undone ({hit.why}), and a chat has no way to ask the person."
            " Tell them the exact command, so that they run it themselves or make a task."
        )
    task_id = row["task_id"]
    payload = {"command": command, "folder": folder}
    if clean.text(canonical(payload)) != canonical(payload):
        return (
            "Held: this command holds a key, which is not stored. Take the key out of the command,"
            " for example by reading it from a variable, and try again."
        )
    with home.db.tx() as tx:
        try:
            approvals.consume(tx, task_id, ACTION, payload)
            return None
        except Refused:
            pass
        if _denied(tx, task_id, payload):
            return "Refused: the person said no to exactly this command. Do not ask again."
    try:
        approvals.ask(home, task_id, ACTION, payload, expires_in_s=_EXPIRES_S)
    except Refused as error:
        return f"Held: this cannot be undone ({hit.why}). {error}"
    return (
        f"Held: this cannot be undone ({hit.why}). The person has been asked to allow exactly this"
        f" command: {command if isinstance(command, str) else canonical(command)}\n"
        "Do not run it in another way or another wording. Finish what else you can, then end this"
        " run. If they say yes, you are told, and this exact command runs once."
    )


def _denied(tx: sqlite3.Connection, task_id: str, payload: dict[str, Any]) -> bool:
    """Whether the last answer for it was no, and the person has written nothing since."""
    row = tx.execute(
        "SELECT status, decided_at FROM approvals WHERE task_id = ? AND action = ? AND payload = ?"
        " ORDER BY rowid DESC LIMIT 1",
        (task_id, ACTION, canonical(payload)),
    ).fetchone()
    if row is None or row["status"] != "denied":
        return False
    return (
        tx.execute(
            "SELECT 1 FROM messages WHERE task_id = ? AND role = 'person' AND created_at > ?",
            (task_id, row["decided_at"]),
        ).fetchone()
        is None
    )


def open_(conn: sqlite3.Connection, task: life.Task) -> bool:
    """Whether a command of the task waits: for the person's answer, or, allowed, to be run. The
    task is not done before that."""
    return (
        conn.execute(
            "SELECT 1 FROM approvals WHERE task_id = ? AND action = ?"
            " AND status IN ('asked','approved') AND expires_at > ?",
            (task.id, ACTION, clock.stamp()),
        ).fetchone()
        is not None
    )


def after_run(
    conn: sqlite3.Connection, task: life.Task, run_id: str | None
) -> tuple[str, bool] | None:
    """The command that the person allowed and that has not run, and whether the run that just
    ended could have run it: it began after the yes."""
    row = conn.execute(
        "SELECT payload, decided_at FROM approvals WHERE task_id = ? AND action = ?"
        " AND status = 'approved' AND expires_at > ? ORDER BY rowid LIMIT 1",
        (task.id, ACTION, clock.stamp()),
    ).fetchone()
    if row is None:
        return None
    run = conn.execute("SELECT started_at FROM runs WHERE id = ?", (run_id,)).fetchone()
    return words(json.loads(row["payload"])), run is not None and run[0] > row["decided_at"]


def words(payload: dict[str, Any]) -> str:
    command = payload.get("command")
    return command if isinstance(command, str) else canonical(command)
