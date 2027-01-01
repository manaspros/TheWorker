"""Exact approvals: one action, one exact payload, one use, until it expires.

`full_access` is the one approval the core itself asks for. The claim that starts the task's first
run uses it up, and the used row then stands for that task with that goal, folder and engine.
Every occurrence of a repeating task is its own task and asks again.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from ..connect.person import is_a_run
from ..home import Home
from ..store.db import canonical, new_id, parse_time, stamp
from ..store.events import emit
from . import clock, life
from .errors import NotFound, Refused

ApprovalStatus = Literal["asked", "approved", "denied", "used", "expired"]
FULL_ACCESS = "full_access"
_DAY_S = 24 * 3600


@dataclass(frozen=True)
class Approval:
    id: str
    task_id: str
    action: str
    payload: Any
    status: ApprovalStatus
    asked_at: datetime
    expires_at: datetime


def ask(
    home: Home,
    task_id: str,
    action: str,
    payload: Mapping[str, Any],
    *,
    expires_in_s: int = _DAY_S,
) -> str:
    """Asking is harmless, so an engine may do it. The same open question is asked once."""
    with home.db.tx() as tx:
        task = life.load(tx, task_id)
        if not task.open:
            raise Refused("This task has ended.")
        return _ask(tx, task, action, payload, expires_in_s)


def ask_in(
    tx: sqlite3.Connection,
    task: life.Task,
    action: str,
    payload: Mapping[str, Any],
    expires_in: timedelta,
) -> str:
    """`ask` inside a transaction."""
    return _ask(tx, task, action, payload, int(expires_in.total_seconds()))


def decide(home: Home, owner: str, approval_id: str, yes: bool) -> None:
    """Only for a person's click or command. Never offered as an engine tool."""
    from . import schedules

    with home.db.tx() as tx:
        row = tx.execute(
            "SELECT a.* FROM approvals a JOIN tasks t ON t.id = a.task_id"
            " WHERE a.id = ? AND t.owner = ?",
            (approval_id, owner),
        ).fetchone()
        if row is None:
            raise NotFound("approval")
        if row["action"] == "run_command" and is_a_run():
            # Also for a page that a run served itself: what a run started cannot say yes.
            raise Refused("A process of a run or a job cannot do this. Only a person can.")
        if row["status"] != "asked" or row["expires_at"] <= clock.stamp():
            raise Refused(
                "This request was already decided or has expired. It will be asked again."
            )
        tx.execute(
            "UPDATE approvals SET status = ?, decided_by = ?, decided_at = ? WHERE id = ?",
            ("approved" if yes else "denied", owner, clock.stamp(), approval_id),
        )
        emit(
            tx,
            owner,
            "approval.decided",
            {"id": approval_id, "action": row["action"], "yes": yes},
            task_id=row["task_id"],
        )
        task = life.load(tx, row["task_id"])
        if row["action"] in schedules.ACTIONS:
            payload = json.loads(row["payload"])
            if yes:
                consume(tx, task.id, row["action"], payload)
            schedules.decided(tx, task, row["action"], payload, yes)
        elif task.waiting_kind == "approval" or (
            row["action"] == "run_command" and yes and task.waiting_kind == "person"
        ):
            said = "approved" if yes else "refused"
            what = row["action"]
            if what == "run_command":  # the agent is told which one, to run it exactly once
                command = json.loads(row["payload"])["command"]
                what = f"{what}, once, exactly as it was: {command}"
            life.wake(tx, task, f"The person {said}: {what}.")


def consume(conn: sqlite3.Connection, task_id: str, action: str, payload: Mapping[str, Any]) -> str:
    """Use up the approval inside the caller's transaction, or raise `Refused`."""
    text = canonical(dict(payload))
    row = conn.execute(
        "SELECT id FROM approvals WHERE task_id = ? AND action = ? AND payload_hash = ?"
        " AND payload = ? AND status = 'approved' AND expires_at > ? ORDER BY rowid LIMIT 1",
        (task_id, action, _hash(text), text, clock.stamp()),
    ).fetchone()
    if row is None:
        raise Refused(f"There is no approval for exactly this: {action}. Ask the person first.")
    conn.execute(
        "UPDATE approvals SET status = 'used', used_at = ? WHERE id = ?", (clock.stamp(), row["id"])
    )
    approval_id: str = row["id"]
    return approval_id


def pending(home: Home, owner: str) -> list[Approval]:
    rows = home.db.read().execute(
        "SELECT a.* FROM approvals a JOIN tasks t ON t.id = a.task_id"
        " WHERE t.owner = ? AND a.status = 'asked' AND a.expires_at > ? ORDER BY a.rowid",
        (owner, clock.stamp()),
    )
    return [
        Approval(
            id=r["id"],
            task_id=r["task_id"],
            action=r["action"],
            payload=json.loads(r["payload"]),
            status=r["status"],
            asked_at=parse_time(r["asked_at"]),
            expires_at=parse_time(r["expires_at"]),
        )
        for r in rows
    ]


def open_request(conn: sqlite3.Connection, task_id: str) -> life.On | None:
    row = conn.execute(
        "SELECT action FROM approvals WHERE task_id = ? AND status = 'asked' AND expires_at > ?"
        " ORDER BY rowid DESC LIMIT 1",
        (task_id, clock.stamp()),
    ).fetchone()
    return life.On("approval", f"Your approval is needed: {row['action']}.") if row else None


def full_access(tx: sqlite3.Connection, task: life.Task) -> life.On | None:
    """None when the task may run. Otherwise the request has been made and this is the wait."""
    payload = {
        "task": task.id,
        "goal": task.goal,
        "workspace": str(task.workspace),
        "engine": task.engine,
    }
    row = tx.execute(
        "SELECT * FROM approvals WHERE task_id = ? AND action = ? AND payload_hash = ?"
        " ORDER BY status = 'used' DESC, rowid DESC LIMIT 1",
        (task.id, FULL_ACCESS, _hash(canonical(payload))),
    ).fetchone()
    if row is not None:
        live = row["expires_at"] > clock.stamp()
        if row["status"] == "used":
            return None
        if row["status"] == "approved" and live:
            consume(tx, task.id, FULL_ACCESS, payload)
            return None
        if row["status"] == "denied" and not _answered_since(tx, task.id, row["decided_at"]):
            return life.On(
                "person",
                "You refused full access. Answer to be asked again, or cancel the task.",
            )
    _ask(tx, task, FULL_ACCESS, payload, _DAY_S)
    return life.On("approval", "This task wants full access to your computer. Approve or refuse.")


def _answered_since(conn: sqlite3.Connection, task_id: str, moment: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM messages WHERE task_id = ? AND role = 'person' AND created_at > ?",
            (task_id, moment),
        ).fetchone()
        is not None
    )


def _ask(
    tx: sqlite3.Connection,
    task: life.Task,
    action: str,
    payload: Mapping[str, Any],
    expires_in_s: int,
) -> str:
    now = clock.now()
    text = canonical(dict(payload))
    tx.execute(
        "UPDATE approvals SET status = 'expired' WHERE task_id = ?"
        " AND status IN ('asked','approved') AND expires_at <= ?",
        (task.id, stamp(now)),
    )
    same = tx.execute(
        "SELECT id FROM approvals WHERE task_id = ? AND action = ? AND payload_hash = ?"
        " AND status = 'asked'",
        (task.id, action, _hash(text)),
    ).fetchone()
    if same is not None:
        found: str = same["id"]
        return found
    approval_id = new_id("appr")
    tx.execute(
        "INSERT INTO approvals(id, task_id, action, payload, payload_hash, status, asked_at,"
        " expires_at) VALUES (?,?,?,?,?,'asked',?,?)",
        (
            approval_id,
            task.id,
            action,
            text,
            _hash(text),
            stamp(now),
            stamp(now + timedelta(seconds=expires_in_s)),
        ),
    )
    emit(
        tx,
        task.owner,
        "approval.asked",
        {"id": approval_id, "action": action, "payload": dict(payload)},
        task_id=task.id,
    )
    return approval_id


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
