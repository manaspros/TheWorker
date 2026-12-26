"""All work together: whether it goes on, what runs, what comes next, and looking again.

The person can pause all work: what runs is finished and nothing new starts. Or stop it: runs end
with the programs they started and are tried again later without a lost attempt, and `worker up`
and the timer of the operating system leave everything alone. Both are kept in the database, so a
restart changes nothing, and every process that works on this data folder sees them.

An answer to what a person writes in a chat themselves is not held back by either. But a stop that
comes while the answer is written ends it, as it ends everything (`halt`).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..home import Home
from ..store.db import parse_time, stamp
from ..store.events import emit
from . import clock, life, links, pauses, unanswered
from .errors import Refused
from .halt import SINCE, STATE, State, read, state

__all__ = ["State", "state"]
_LOOK = "work.look_for_engines"
_AWAKE = "work.awake"
# A task that waits for one of these goes on when somebody acts, not at a time.
_NOT_BY_TIME = ("person", "approval", "connection", "subtasks")


@dataclass(frozen=True)
class Status:
    state: State
    since: datetime | None  # when it was paused or stopped
    running: int  # runs of engines and jobs, those of chats too
    next_due: datetime | None  # not after a pause: when something would start


def status(home: Home) -> Status:
    conn = home.db.read()
    now, since = read(conn)
    running = conn.execute("SELECT count(*) FROM runs WHERE status = 'running'").fetchone()[0]
    return Status(now, since, running, _next_due(home, conn))


def pause(home: Home, owner: str) -> None:
    _change(home, owner, "paused")


def go_on(home: Home, owner: str) -> None:
    _change(home, owner, "on")


def stop(home: Home, owner: str) -> None:
    _change(home, owner, "stopped")


def held(home: Home) -> str | None:
    """For who asks for work now: why none starts."""
    match state(home):
        case "paused":
            return "All work is paused, so nothing new starts. Go on with `worker resume`."
        case "stopped":
            return "All work is stopped. Start it again with `worker up` or `worker resume`."
        case _:
            return None


def _change(home: Home, owner: str, to: State) -> None:
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    with home.db.tx() as tx:
        before, _ = read(tx)
        if before == to:
            return
        tx.execute("DELETE FROM settings WHERE key IN (?, ?)", (STATE, SINCE))
        if to != "on":
            tx.executemany(
                "INSERT INTO settings(key, value) VALUES (?,?)",
                [(STATE, to), (SINCE, clock.stamp())],
            )
        emit(tx, owner, "work", {"state": to, "before": before})


def _next_due(home: Home, conn: sqlite3.Connection) -> datetime | None:
    now, marks = clock.now(), ",".join("?" * len(_NOT_BY_TIME))
    first = conn.execute(
        "SELECT min(w.due_at) AS at FROM wakes w JOIN tasks t ON t.next_wake_id = w.id"  # noqa: S608
        " WHERE t.status IN ('waiting_wake', 'waiting_on')"
        f" AND (t.waiting_kind IS NULL OR t.waiting_kind NOT IN ({marks}))",
        _NOT_BY_TIME,
    ).fetchone()["at"]
    times = [parse_time(first)] if first else []
    # A wait that is watched is looked at before its time comes.
    for r in conn.execute(
        "SELECT x.looked_at, x.every_s FROM watches x JOIN tasks t ON t.id = x.task_id"
        " WHERE x.every_s IS NOT NULL AND t.status = 'waiting_wake'"
    ):
        last = parse_time(r["looked_at"]) if r["looked_at"] else now
        times.append(last + timedelta(seconds=r["every_s"]))
    times += unanswered.next_tries(home)
    return max(min(times), now) if times else None


# --- Engines --------------------------------------------------------------------------------------


def look_for_engines(home: Home, owner: str) -> None:
    """The person installed one or signed in: look now, and try the work that waited for it."""
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_LOOK, stamp(clock.now())),
        )
        for task in life.select(tx, "t.status = 'waiting_on' AND t.waiting_kind = 'event'", ()):
            if not life.needs(tx, task) and not links.blocked(tx, task):
                life.move(tx, task, clock.now())
        refused = [p.name for p in pauses.current(home) if p.why == "key"]
    for name in refused:
        pauses.try_now(home, owner, name)


def asked_to_look(home: Home) -> str | None:
    """Another value each time somebody asked, also from another process."""
    return home.setting(_LOOK)


# --- Staying awake --------------------------------------------------------------------------------

_SOON = timedelta(minutes=15)


def stay_awake(home: Home, owner: str, on: bool) -> None:
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    home.set_setting(_AWAKE, "on" if on else "off")


def may_stay_awake(home: Home) -> bool:
    """Off until the person switches it on."""
    return home.setting(_AWAKE) == "on"


def needs_awake(home: Home) -> bool:
    """Something runs, or is due soon."""
    if not may_stay_awake(home):
        return False
    now = status(home)
    if now.running:
        return True
    return now.state == "on" and now.next_due is not None and now.next_due <= clock.now() + _SOON
