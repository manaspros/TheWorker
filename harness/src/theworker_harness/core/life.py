"""The task's life: the only code that changes a task's status.

Each function works inside the caller's transaction, so a status and its wake are stored together
or not at all. Leaving a wait retires its wake and writes a new one. Only a wait that goes on as it
was, for an engine that is paused or for a change that code looks for, has its wake moved.

A repeating task (its wake has a rule) never runs an engine. Each time it is due, it creates a
child task with the same goal and contract, and that child is proven on its own. The parent stays
in `waiting_wake` for the next occurrence (R1), and is never `done`, because no single proof could
cover work that has no end (R2). When its rule runs out it becomes `expired`, the end the person
chose. Occurrences missed while the computer was off collapse into one. An occurrence is skipped,
and the skip recorded, while the one before it is open, also when that waits for the person: work
that nobody looks at must not pile up. With a watch (see watches.py) the rule says when to look, and
an occurrence is made when there is something to do. When the person moves an occurrence, the next
one is the first after its old place in the calendar.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal

from ..store.db import canonical, new_id, parse_time, stamp
from ..store.events import emit
from ..types import (
    Access,
    Contract,
    Limits,
    TaskStatus,
    WaitingKind,
    WakeKind,
)
from . import clock
from .errors import NotFound
from .schedule import next_morning, next_occurrence

OPEN = ("running", "waiting_wake", "waiting_on")
MOVED = "occurrence_moved"


@dataclass(frozen=True)
class Wake:
    id: str
    task_id: str
    kind: WakeKind
    reason: str
    due_at: datetime
    rule: str | None
    tz: str


@dataclass(frozen=True)
class Task:
    id: str
    owner: str
    parent_id: str | None
    title: str
    goal: str
    task_class: str
    workspace: Path
    bot_id: str | None
    engine: str
    model: str | None
    access: Access
    contract: Contract
    limits: Limits
    status: TaskStatus
    waiting_kind: WaitingKind | None
    waiting_on: str | None
    wake: Wake | None
    proof_id: str | None
    fence: int
    attempts: int
    no_progress: int
    progress_hash: str | None
    created_at: datetime
    updated_at: datetime

    @property
    def repeats(self) -> bool:
        return self.wake is not None and self.wake.rule is not None

    @property
    def open(self) -> bool:
        return self.status in OPEN


@dataclass(frozen=True)
class On:
    """What a `waiting_on` task waits for, in words a person can read."""

    kind: WaitingKind
    text: str


_SELECT = (
    "SELECT t.*, w.kind AS w_kind, w.reason AS w_reason, w.due_at AS w_due, w.rule AS w_rule,"
    " w.tz AS w_tz FROM tasks t LEFT JOIN wakes w ON w.id = t.next_wake_id"
)


def from_row(r: sqlite3.Row) -> Task:
    wake = None
    if r["next_wake_id"] is not None:
        wake = Wake(
            id=r["next_wake_id"],
            task_id=r["id"],
            kind=r["w_kind"],
            reason=r["w_reason"],
            due_at=parse_time(r["w_due"]),
            rule=r["w_rule"],
            tz=r["w_tz"],
        )
    return Task(
        id=r["id"],
        owner=r["owner"],
        parent_id=r["parent_id"],
        title=r["title"],
        goal=r["goal"],
        task_class=r["task_class"],
        workspace=Path(r["workspace"]),
        bot_id=r["bot_id"],
        engine=r["engine"],
        model=r["model"],
        access=r["access"],
        contract=Contract.model_validate_json(r["contract"]),
        limits=Limits.model_validate_json(r["limits"]),
        status=r["status"],
        waiting_kind=r["waiting_kind"],
        waiting_on=r["waiting_on"],
        wake=wake,
        proof_id=r["proof_id"],
        fence=r["fence"],
        attempts=r["attempts"],
        no_progress=r["no_progress"],
        progress_hash=r["progress_hash"],
        created_at=parse_time(r["created_at"]),
        updated_at=parse_time(r["updated_at"]),
    )


def contract_dump(contract: Contract) -> str:
    # Not `mode="json"`: that writes True as 1 in `fields` and `json_equals`.
    return canonical(contract.model_dump())


def contract_hash(contract: Contract) -> str:
    return sha256(contract_dump(contract).encode()).hexdigest()


def select(conn: sqlite3.Connection, where: str, values: tuple[object, ...]) -> list[Task]:
    return [from_row(r) for r in conn.execute(f"{_SELECT} WHERE {where}", values)]


def load(conn: sqlite3.Connection, task_id: str, owner: str | None = None) -> Task:
    found = select(conn, "t.id = ? AND (? IS NULL OR t.owner = ?)", (task_id, owner, owner))
    if not found:
        raise NotFound
    return found[0]


def insert(
    tx: sqlite3.Connection,
    *,
    task_id: str,
    owner: str,
    goal: str,
    title: str,
    workspace: Path,
    engine: str,
    model: str | None,
    access: Access,
    contract: Contract,
    limits: Limits,
    task_class: str,
    due: datetime,
    kind: WakeKind = "start",
    reason: str = "A new task.",
    rule: str | None = None,
    tz: str = "UTC",
    parent_id: str | None = None,
    needs: tuple[str, ...] = (),
    bot_id: str | None = None,
) -> None:
    at = clock.stamp()
    wake_id = _add_wake(tx, task_id, due, kind, reason, rule, tz)
    tx.execute(
        "INSERT INTO tasks(id, owner, parent_id, title, goal, task_class, workspace, bot_id,"
        " engine, model, access, contract, contract_hash, limits, status, next_wake_id, created_at,"
        " updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'waiting_wake',?,?,?)",
        (
            task_id,
            owner,
            parent_id,
            title,
            goal,
            task_class,
            str(workspace),
            bot_id,
            engine,
            model,
            access,
            contract_dump(contract),
            contract_hash(contract),
            canonical(limits.model_dump(mode="json")),
            wake_id,
            at,
            at,
        ),
    )
    tx.executemany(
        "INSERT INTO task_deps(task_id, needs_id) VALUES (?,?)", [(task_id, n) for n in needs]
    )
    emit(tx, owner, "task.created", {"title": title, "parent": parent_id}, task_id=task_id)


def wait(
    tx: sqlite3.Connection,
    task: Task,
    *,
    at: datetime,
    kind: WakeKind,
    reason: str,
    on: On | None = None,
    fired: bool = False,
    rule: str | None = None,
) -> None:
    """Put an open task into a wait. `fired` says that its old wake did its job."""
    # Closing or waking one task can change others, so the caller's copy may be old.
    task = load(tx, task.id)
    if not task.open:
        raise ValueError(f"task {task.id} has ended")
    tz = zone_of(tx, task.id)
    _leave_wait(tx, task, fired)
    wake_id = _add_wake(tx, task.id, at, kind, reason, rule, tz)
    tx.execute(
        "UPDATE tasks SET status = ?, waiting_kind = ?, waiting_on = ?, next_wake_id = ?,"
        " lease_owner = NULL, lease_until = NULL, updated_at = ? WHERE id = ?",
        (
            "waiting_on" if on else "waiting_wake",
            on.kind if on else None,
            on.text if on else None,
            wake_id,
            clock.stamp(),
            task.id,
        ),
    )
    emit(
        tx,
        task.owner,
        "task.waiting",
        {
            "on": on.kind if on else None,
            "text": on.text if on else None,
            "at": stamp(at),
            "kind": kind,
            "reason": reason,
        },
        task_id=task.id,
    )


def move(
    tx: sqlite3.Connection,
    task: Task,
    at: datetime,
    *,
    planned: bool = False,
    reason: str | None = None,
) -> None:
    """Wait on for the same, until `at`. Adds no rows. `planned`: this is the schedule's next time,
    which can be planned only once."""
    if task.wake is None:
        raise ValueError("this task has no wake")
    tx.execute(
        "UPDATE wakes SET due_at = ?, reason = coalesce(?, reason),"
        " occurrence_key = coalesce(?, occurrence_key) WHERE id = ? AND status = 'pending'",
        (stamp(at), reason, f"{task.id}:{stamp(at)}" if planned else None, task.wake.id),
    )


def wait_on(tx: sqlite3.Connection, task: Task, on: On, *, fired: bool = False) -> None:
    """Wait for a person or an event, with a check-back time so that it is never forgotten."""
    now = clock.now()
    at = now + timedelta(minutes=30)
    if on.kind in ("person", "approval", "budget"):
        at = next_morning(zone_of(tx, task.id), now)
    if on.kind == "connection":
        at = now + timedelta(hours=72)  # when the request for the person runs out
    if task.limits.expires_at is not None:
        at = max(now, min(at, task.limits.expires_at))
    wait(tx, task, at=at, kind="check_back", reason=on.text, on=on, fired=fired)
    if task.parent_id and on.kind in ("person", "budget"):
        from . import schedules

        schedules.tell_of_failures(tx, task)


def wake(tx: sqlite3.Connection, task: Task, reason: str, kind: WakeKind = "event") -> None:
    wait(tx, task, at=clock.now(), kind=kind, reason=reason)


def close(
    tx: sqlite3.Connection,
    task: Task,
    status: Literal["done", "failed", "cancelled", "expired"],
    reason: str,
    *,
    proof_id: str | None = None,
    fired: bool = False,
) -> None:
    """End a task and tell those who wait for it. Its open subtasks end with it, unless it is done:
    a proven parent leaves separate work alone. Closing a closed task does nothing."""
    task = load(tx, task.id)
    if not task.open:
        return
    _leave_wait(tx, task, fired)
    at = clock.stamp()
    tx.execute(
        "UPDATE tasks SET status = ?, proof_id = ?, waiting_kind = NULL, waiting_on = NULL,"
        " next_wake_id = NULL, lease_owner = NULL, lease_until = NULL, updated_at = ?"
        " WHERE id = ?",
        (status, proof_id, at, task.id),
    )
    tx.execute(
        "UPDATE runs SET status = 'cancelled', ended_at = ? WHERE task_id = ?"
        " AND status = 'running'",
        (at, task.id),
    )
    tx.execute(
        "UPDATE approvals SET status = 'expired' WHERE task_id = ?"
        " AND status IN ('asked','approved')",
        (task.id,),
    )
    emit(tx, task.owner, "task.closed", {"status": status, "reason": reason}, task_id=task.id)
    if status in ("cancelled", "failed") or (status == "expired" and not task.repeats):
        for child in select(tx, f"t.parent_id = ? AND t.status IN {OPEN}", (task.id,)):
            close(tx, child, "cancelled", "The task it belongs to ended.")
    _tell_dependents(tx, task, status)
    _tell_parent(tx, task)
    if task.parent_id and status in ("failed", "expired"):
        from . import schedules

        schedules.tell_of_failures(tx, task)


def _tell_dependents(tx: sqlite3.Connection, task: Task, status: TaskStatus) -> None:
    for other in select(
        tx,
        "t.id IN (SELECT task_id FROM task_deps WHERE needs_id = ?)"
        " AND t.status = 'waiting_on' AND t.waiting_kind = 'event'",
        (task.id,),
    ):
        if status != "done" or needs(tx, other) is None:
            wake(tx, other, f"{task.title!r} is {status}.")


def _tell_parent(tx: sqlite3.Connection, task: Task) -> None:
    if task.parent_id is None:
        return
    parent = load(tx, task.parent_id)
    if (
        parent.status == "waiting_on"
        and parent.waiting_kind == "subtasks"
        and open_subtasks(tx, parent.id) == 0
    ):
        emit(tx, parent.owner, "subtasks_closed", {}, task_id=parent.id)
        wake(tx, parent, "All subtasks have ended.")


def open_subtasks(conn: sqlite3.Connection, task_id: str) -> int:
    count: int = conn.execute(
        "SELECT count(*) FROM tasks WHERE parent_id = ?"
        " AND status IN ('running','waiting_wake','waiting_on')",
        (task_id,),
    ).fetchone()[0]
    return count


def needs(conn: sqlite3.Connection, task: Task) -> On | None:
    """What is missing among the tasks this one builds on."""
    rows = conn.execute(
        "SELECT t.title, t.status FROM task_deps d JOIN tasks t ON t.id = d.needs_id"
        " WHERE d.task_id = ? AND t.status <> 'done'",
        (task.id,),
    ).fetchall()
    for r in rows:
        if r["status"] not in OPEN:
            return On(
                "person",
                f"This needs {r['title']!r}, which ended as {r['status']}. "
                "Cancel this task, or make a new one without it.",
            )
    return On("event", f"Waiting for {rows[0]['title']!r}.") if rows else None


def fire_schedule(
    tx: sqlite3.Connection, task: Task, reason: str = "Its scheduled time came."
) -> None:
    """The repeating task is due: make this occurrence, then plan the next one."""
    from . import schedules

    if task.wake is None or task.wake.rule is None:
        raise ValueError("this task does not repeat")
    after = clock.now()
    if task.wake.kind != "schedule" and (moved := moved_from(tx, task.id)):
        after = max(after, moved)
    schedules.note_missed(tx, task)
    if busy := schedules.clear_way(tx, task):
        schedules.note_skipped(tx, task, busy)
    else:
        occurrence(tx, task, reason)
    upcoming = next_occurrence(task.wake.rule, task.wake.tz, after)
    if upcoming is None:
        close(tx, task, "expired", "The schedule has ended.", fired=True)
    else:
        wait(
            tx,
            task,
            at=upcoming,
            kind="schedule",
            reason="Its scheduled time.",
            rule=task.wake.rule,
            fired=True,
        )


def open_occurrence(conn: sqlite3.Connection, task_id: str) -> str | None:
    found = select(conn, f"t.parent_id = ? AND t.status IN {OPEN} LIMIT 1", (task_id,))
    return found[0].id if found else None


def moved_from(conn: sqlite3.Connection, task_id: str) -> datetime | None:
    """The place in the calendar of the occurrence that the person moved last."""
    row = conn.execute(
        "SELECT json_extract(data, '$.from') AS place FROM events WHERE task_id = ? AND type = ?"
        " ORDER BY seq DESC LIMIT 1",
        (task_id, MOVED),
    ).fetchone()
    return parse_time(row["place"]) if row else None


def occurrence(tx: sqlite3.Connection, task: Task, reason: str, kind: WakeKind = "start") -> str:
    child = new_id("task")
    insert(
        tx,
        task_id=child,
        owner=task.owner,
        goal=task.goal,
        title=task.title,
        workspace=task.workspace,
        engine=task.engine,
        model=task.model,
        access=task.access,
        contract=task.contract,
        limits=task.limits,
        task_class=task.task_class,
        due=clock.now(),
        kind=kind,
        reason=reason,
        tz=zone_of(tx, task.id),
        parent_id=task.id,
        bot_id=task.bot_id,
    )
    return child


def say(
    tx: sqlite3.Connection,
    owner: str,
    role: Literal["person", "agent", "harness"],
    text: str,
    *,
    task_id: str | None = None,
    chat_id: str | None = None,
) -> str:
    message_id = new_id("msg")
    tx.execute(
        "INSERT INTO messages(id, chat_id, task_id, role, text, created_at) VALUES (?,?,?,?,?,?)",
        (message_id, chat_id, task_id, role, text, clock.stamp()),
    )
    data = {"id": message_id, "role": role, "text": text}
    emit(tx, owner, "message", data, task_id=task_id, chat_id=chat_id)
    return message_id


def zone_of(conn: sqlite3.Connection, task_id: str) -> str:
    tz: str = conn.execute(
        "SELECT tz FROM wakes WHERE task_id = ? ORDER BY rowid DESC LIMIT 1", (task_id,)
    ).fetchone()["tz"]
    return tz


def _add_wake(
    tx: sqlite3.Connection,
    task_id: str,
    at: datetime,
    kind: WakeKind,
    reason: str,
    rule: str | None,
    tz: str,
) -> str:
    wake_id = new_id("wake")
    # A planned occurrence has a fixed key, so that the same one can never be planned twice.
    key = f"{task_id}:{stamp(at) if kind == 'schedule' else wake_id}"
    tx.execute(
        "INSERT INTO wakes(id, task_id, occurrence_key, kind, reason, rule, tz, due_at, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (wake_id, task_id, key, kind, reason, rule, tz, stamp(at), clock.stamp()),
    )
    return wake_id


def _leave_wait(tx: sqlite3.Connection, task: Task, fired: bool) -> None:
    """Free the task from its wake. The database lets only a running or closed task have none, so
    the task passes through `running` here; nobody outside this transaction can see that."""
    if task.wake is None:
        return
    tx.execute(
        "UPDATE tasks SET status = 'running', waiting_kind = NULL, waiting_on = NULL,"
        " next_wake_id = NULL, lease_owner = 'transition', lease_until = ? WHERE id = ?",
        (clock.stamp(), task.id),
    )
    tx.execute(
        "UPDATE wakes SET status = ?, fired_at = ? WHERE id = ?",
        ("fired" if fired else "cancelled", clock.stamp() if fired else None, task.wake.id),
    )
    if not fired:
        # The person moved this occurrence. Its place in the calendar may be planned again.
        tx.execute(
            "UPDATE wakes SET occurrence_key = occurrence_key || ':' || id WHERE id = ?",
            (task.wake.id,),
        )
