"""Why an open task stands still, as one fixed word for the page and other programs.

The sentence for the person (`waiting_on`) can change its words at any time, so nobody should have
to read a reason from it. The word comes from what is stored, not from the sentence.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from ..engines.refusal import Why
from ..home import Home
from . import life, links, pauses, tick
from .life import Task

Word = (
    Why  # the provider: down, limited, money, key
    | Literal[
        "no_engine",  # the engine it needs cannot run here
        "day_limit",  # a limit for a day, of this computer or of its schedule
        "task_limit",  # its own limit of tokens or money, or that of a task above it
        "gave_up",  # too many tries, or tries that changed nothing
        "question",  # a person has to say or do something
        "approval",
        "connection",  # a call, or the sign-in it needs
        "bot_off",
        "subtasks",
        "task",  # another task has to end first
        "engine_error",  # its last run broke, and it is tried again
        "not_proven",  # its last run ended, its checks do not pass, and it is tried again
    ]
)


@dataclass(frozen=True)
class Stop:
    why: Word
    next_try: datetime | None  # None: it goes on when somebody or something has acted
    next_try_by: Literal["provider", "us"] | None  # who named that time


def stops(home: Home, owner: str, only: Collection[str] | None = None) -> dict[str, Stop]:
    """By task. A task that runs, has ended or simply waits for its time is not in it."""
    conn = home.db.read()
    where = "t.owner = ? AND t.status IN ('waiting_on', 'waiting_wake')"
    if only is not None:
        where += f" AND t.id IN ({','.join('?' * len(only))})"
    found = life.select(conn, where, (owner, *(only or ())))
    return {task.id: stop for task in found if (stop := _stop(conn, task))}


def _stop(conn: sqlite3.Connection, task: Task) -> Stop | None:
    at = task.wake.due_at if task.wake else None
    match task.waiting_kind:
        case "engine":
            held = _paused(conn, task)
            return Stop(held.why, held.probe_at, held.probe_by) if held else None
        case "budget":
            if tick._limit_reached(conn, task):
                return Stop("task_limit", None, None)
            return Stop("day_limit", at, "us")
        case "event":
            if life.needs(conn, task):
                return Stop("task", None, None)
            off = links.blocked(conn, task)
            return Stop("bot_off", None, None) if off else Stop("no_engine", at, "us")
        case "person":
            if task.repeats:  # the person paused it, and nothing went wrong
                return None
            return Stop("gave_up" if tick._limit_reached(conn, task) else "question", None, None)
        case "approval" | "connection" | "subtasks" as kind:
            return Stop(kind, None, None)
    if task.wake is None or task.wake.kind != "retry":
        return None
    last = conn.execute(
        "SELECT status FROM runs WHERE task_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
        (task.id,),
    ).fetchone()
    broke = last is not None and last["status"] not in ("ok", "cancelled")
    return Stop("engine_error" if broke else "not_proven", at, "us") if last else None


def _paused(conn: sqlite3.Connection, task: Task) -> pauses.Pause | None:
    """The pause this task waits for. With `auto` that is the one that is tried first."""
    if task.engine != "auto":
        return pauses.find(conn, pauses.name_of(task.engine, task.model))
    names = [r["engine"] for r in conn.execute("SELECT engine FROM engine_pauses")]
    mine = [n for n in names if n.partition("/")[2] == (task.model or "")]
    found = [pause for name in mine if (pause := pauses.find(conn, name))]
    return min(found, key=lambda p: p.probe_at, default=None)
