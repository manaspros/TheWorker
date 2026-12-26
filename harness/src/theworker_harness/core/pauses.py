"""An outage is a pause (R17): nobody's work fails because a provider does not answer.

When a run ends because its provider refused (`Finished.stopped`), its engine pauses for all tasks.
One task at a time tries again, and the claim that lets it try moves the time of the next try in the
same transaction. The others wait for the engine. Their wakes are moved, so a long outage adds no
rows for them. The first answer ends the pause, also one to a chat, and all of them are due.

A pause belongs to an engine, or to `engine/model` for work that names its model: the models of the
built-in engine can be of different providers, and one with a bad key must not stop the others.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from ..engines.refusal import Why
from ..home import LOCAL_OWNER, Home
from ..store.db import parse_time, stamp
from ..store.events import emit
from ..types import Finished
from . import clock, life, notices
from .errors import Refused
from .life import On, Task

_STEPS = tuple(timedelta(minutes=m) for m in (1, 2, 5, 10, 15))
_FOR_THE_PERSON = timedelta(hours=1)  # between tries while only a person can help
_LONGEST = timedelta(days=1)  # a time from the provider that is later than this is not trusted
_TELL_AFTER = timedelta(minutes=30)
_WAITING = (
    "t.status = 'waiting_on' AND t.waiting_kind = 'engine' AND t.engine IN ('auto', ?)"
    " AND coalesce(t.model, '') = ?"
)
_TEXT: dict[str, str] = {
    "down": "{name} does not answer. TheWorker tries again by itself.",
    "limited": "A limit of {name} is reached. TheWorker goes on by itself when it ends.",
    "money": "{name} has no credit left, or reached a spending limit. Put that right, then wake"
    " this task. TheWorker also tries again every hour.",
    "key": "{name} refused the key or the sign-in. Put that right (see `worker doctor`), then wake"
    " this task. TheWorker also tries again every hour.",
}


@dataclass(frozen=True)
class Pause:
    name: str  # an engine, or engine/model
    why: Why
    detail: str  # the provider's words
    since: datetime
    probe_at: datetime  # when it is tried again
    probe_by: Literal["provider", "us"]  # who named that time
    tries: int
    told_at: datetime | None

    @property
    def text(self) -> str:
        return _TEXT[self.why].format(name=self.name)


def name_of(engine: str, model: str | None) -> str:
    return f"{engine}/{model}" if model else engine


def current(home: Home) -> list[Pause]:
    """What is paused now, the longest first."""
    rows = home.db.read().execute("SELECT * FROM engine_pauses ORDER BY since")
    return [_pause(r) for r in rows]


def find(conn: sqlite3.Connection, name: str) -> Pause | None:
    row = conn.execute("SELECT * FROM engine_pauses WHERE engine = ?", (name,)).fetchone()
    return _pause(row) if row else None


def any_(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM engine_pauses").fetchone() is not None


def try_now(home: Home, owner: str, name: str) -> None:
    """The person put it right, or wants to know. One task tries at once."""
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    with home.db.tx() as tx:
        if find(tx, name) is None:
            raise Refused(f"{name} is not paused.")
        now = clock.now()
        _set(tx, name, probe_at=stamp(now), probe_by="us")
        _move_waiting(tx, name, now)


# --- For the clockwork and the chats --------------------------------------------------------------


def holds(conn: sqlite3.Connection, name: str) -> Pause | None:
    """The pause, unless it is time that somebody tries."""
    pause = find(conn, name)
    return pause if pause and pause.probe_at > clock.now() else None


def trying(tx: sqlite3.Connection, name: str) -> None:
    """A run starts. If the engine is paused, this run is the try, and the next one is later."""
    if pause := find(tx, name):
        at = clock.now() + _step(pause.why, pause.tries + 1)
        _set(tx, name, tries=pause.tries + 1, probe_at=stamp(at), probe_by="us")


def refused(
    tx: sqlite3.Connection, owner: str, name: str, finished: Finished, task_id: str | None = None
) -> None:
    """A run ended with `stopped`: begin the pause, or bring it up to date."""
    if finished.stopped is None:
        raise ValueError("this run was not refused")
    now, why = clock.now(), finished.stopped
    detail = " ".join((finished.error or "").split())[:300]
    pause = find(tx, name)
    if pause is None:
        tx.execute(
            "INSERT INTO engine_pauses(engine, why, detail, since, probe_at) VALUES (?,?,?,?,?)",
            (name, why, detail, stamp(now), stamp(now + _step(why, 0))),
        )
        emit(tx, owner, "engine.paused", {"engine": name, "why": why}, task_id=task_id)
    else:
        _set(tx, name, why=why, detail=detail)
    if finished.retry_at is not None and finished.retry_at > now:
        far = finished.retry_at > now + _LONGEST
        at = now + _LONGEST if far else finished.retry_at
        _set(tx, name, probe_at=stamp(at), probe_by="us" if far else "provider")
    if why in ("money", "key") and (pause is None or pause.told_at is None or pause.why != why):
        _tell(tx, name)
    tx.execute(
        f"UPDATE tasks AS t SET waiting_on = ? WHERE {_WAITING}",  # noqa: S608
        (_found(tx, name).text, *_parts(name)),
    )


def answered(tx: sqlite3.Connection, owner: str, name: str, task_id: str | None = None) -> None:
    """The provider answers, so the pause is over and all who waited are due."""
    pause = find(tx, name)
    if pause is None:
        return
    tx.execute("DELETE FROM engine_pauses WHERE engine = ?", (name,))
    _move_waiting(tx, name, clock.now())
    data = {"engine": name, "since": stamp(pause.since), "tries": pause.tries}
    emit(tx, owner, "engine.answers", data, task_id=task_id)


def got_nothing(conn: sqlite3.Connection, run_id: str, finished: Finished) -> bool:
    """Whether the run was refused before the engine gave any answer. Then it was no attempt."""
    used = finished.usage.input_tokens + finished.usage.output_tokens
    if finished.stopped is None or used or finished.cost_microusd or finished.text.strip():
        return False
    row = conn.execute(
        "SELECT 1 FROM events WHERE run_id = ? AND type IN ('text', 'tool_started')", (run_id,)
    ).fetchone()
    return row is None


def wait(
    tx: sqlite3.Connection, task: Task, pause: Pause, reason: str, *, fired: bool = False
) -> None:
    """Wait for the engine. The reason to work stays, for when it answers."""
    if fired and task.waiting_kind == "engine":
        life.move(tx, task, pause.probe_at)
        return
    on = On("engine", pause.text)
    at = pause.probe_at
    life.wait(tx, task, at=at, kind="check_back", reason=reason, on=on, fired=fired)


def tell_of_long_ones(home: Home) -> None:
    """Once for a pause that lasts, if work waits for it."""
    conn, late = home.db.read(), clock.now() - _TELL_AFTER
    for pause in current(home):
        waiting = f"SELECT 1 FROM tasks t WHERE {_WAITING}"  # noqa: S608
        if (
            pause.told_at is None
            and pause.since <= late
            and conn.execute(waiting, _parts(pause.name)).fetchone()
        ):
            with home.db.tx() as tx:
                if (now := find(tx, pause.name)) and now.told_at is None:
                    _tell(tx, pause.name)


def _tell(tx: sqlite3.Connection, name: str) -> None:
    pause = _found(tx, name)
    said = f" It said: {pause.detail}" if pause.detail else ""
    text = {
        "down": f"{name} has not answered for a while. Work that needs it waits, and goes on by"
        " itself when it answers again.",
        "limited": f"A limit of {name} is reached. Work that needs it waits, and goes on by itself"
        " when the limit ends.",
        "money": f"{name} has no credit left, or reached a spending limit. Work that needs it waits"
        " until you put that right.",
        "key": f"{name} refused the key or the sign-in. Work that needs it waits until you put that"
        " right. `worker doctor` shows how it is set up.",
    }[pause.why]
    notices.tell(tx, LOCAL_OWNER, "engine", text + said)
    _set(tx, name, told_at=clock.stamp())


def _step(why: Why, tries: int) -> timedelta:
    if why in ("money", "key"):
        return _FOR_THE_PERSON
    return _STEPS[min(tries, len(_STEPS) - 1)]


def _move_waiting(tx: sqlite3.Connection, name: str, at: datetime) -> None:
    tx.execute(
        "UPDATE wakes SET due_at = ? WHERE status = 'pending' AND id IN"  # noqa: S608
        f" (SELECT t.next_wake_id FROM tasks t WHERE {_WAITING})",
        (stamp(at), *_parts(name)),
    )


def _parts(name: str) -> tuple[str, str]:
    engine, _, model = name.partition("/")
    return engine, model


def _found(tx: sqlite3.Connection, name: str) -> Pause:
    pause = find(tx, name)
    if pause is None:
        raise ValueError(f"{name} is not paused")
    return pause


def _set(tx: sqlite3.Connection, name: str, **columns: object) -> None:
    names = ", ".join(f"{column} = ?" for column in columns)
    tx.execute(f"UPDATE engine_pauses SET {names} WHERE engine = ?", (*columns.values(), name))  # noqa: S608


def _pause(r: sqlite3.Row) -> Pause:
    return Pause(
        name=r["engine"],
        why=r["why"],
        detail=r["detail"],
        since=parse_time(r["since"]),
        probe_at=parse_time(r["probe_at"]),
        probe_by=r["probe_by"],
        tries=r["tries"],
        told_at=parse_time(r["told_at"]) if r["told_at"] else None,
    )
