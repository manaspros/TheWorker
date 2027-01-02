"""Caps for a day: over everything on this computer, and over all occurrences of a schedule.

The cap over everything keeps a part for the person. Work that starts by itself (schedules, retries,
proposed times) stops before that part. A chat, and a task that the person just made, woke or
answered, may use it. A schedule's own cap is in its limits (`day_tokens`, `day_microusd`).

A cap is looked at when a run is claimed. It stops new runs and not those at work, so it can be
passed by at most what these still use. Held work waits for the next midnight.

A run that gave no count is not free. Under a cap it is charged with the largest run that was
measured for its engine, else for any engine, else with a fixed amount, and every text and total
says how much of it is such an assumption. A question about another agent that gave no count is
charged with the most that one may use.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, tzinfo
from typing import NamedTuple

from ..home import LOCAL_OWNER, Home
from ..store.db import canonical, stamp
from ..store.events import emit
from . import asks, clock, contracts, draft_log, life, notices
from .errors import Refused
from .life import On, Task
from .schedule import zone

_KEY = "caps"
_RESERVE = 20
_GUESS_TOKENS = 100_000
_GUESS_MICROUSD = 1_000_000
_TREE = (
    " AND r.task_id IN (WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL"
    " SELECT t.id FROM tasks t JOIN tree ON t.parent_id = tree.id) SELECT id FROM tree)"
)
_ASKED_IN_TREE = _TREE.replace("r.task_id", "a.task_id")
_TOKENS = (
    "coalesce(json_extract(r.usage, '$.input_tokens'), 0)"
    " + coalesce(json_extract(r.usage, '$.output_tokens'), 0)"
)


@dataclass(frozen=True)
class Caps:
    """For everything on this computer in one day. None: no cap."""

    tokens: int | None = None
    microusd: int | None = None
    reserve_percent: int = _RESERVE  # kept for the person


@dataclass(frozen=True)
class Use:
    runs: int = 0
    tokens: int = 0  # measured
    microusd: int = 0  # measured
    unmeasured: int = 0  # runs that gave no count of tokens
    unpriced: int = 0  # runs of unknown cost
    assumed_tokens: int = 0  # what a cap charges for the unmeasured ones
    assumed_microusd: int = 0
    questions: int = 0  # about other agents, that started a model; not among the runs


@dataclass(frozen=True)
class DayUse:
    day: date
    use: Use


@dataclass(frozen=True)
class Held:
    """Why no run may start, and until when."""

    on: On
    until: datetime


def get(home: Home) -> Caps:
    return _read(home.db.read())


def set_caps(
    home: Home,
    owner: str,
    *,
    tokens: int | None,
    microusd: int | None,
    reserve_percent: int = _RESERVE,
) -> Caps:
    """Replaces the caps. Work that a limit held is looked at again now."""
    if owner != home.owner:
        raise Refused("Only the person who runs this server can do that.")
    if any(cap is not None and cap <= 0 for cap in (tokens, microusd)):
        raise Refused("A cap must be more than 0. Leave it out for no cap.")
    if not 0 <= reserve_percent <= 90:
        raise Refused("The part kept for you must be between 0 and 90 percent.")
    caps = Caps(tokens, microusd, reserve_percent)
    data = {"tokens": tokens, "microusd": microusd, "reserve_percent": reserve_percent}
    with home.db.tx() as tx:
        tx.execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (_KEY, canonical(data))
        )
        emit(tx, owner, "caps_set", data)
        for task in life.select(tx, "t.waiting_kind = 'budget'", ()):
            life.move(tx, task, clock.now())
    return caps


def today(home: Home) -> Use:
    """Since midnight on this computer."""
    start, end = _day(clock.now(), None)
    return _use(home.db.read(), start, end)


def days(home: Home, count: int = 7) -> list[DayUse]:
    """Today first."""
    found, at = [], clock.now()
    for _ in range(count):
        start, end = _day(at, None)
        found.append(DayUse(start.astimezone().date(), _use(home.db.read(), start, end)))
        at = start - timedelta(hours=1)
    return found


def of_schedule(home: Home, owner: str, task_id: str) -> Use:
    """What the occurrences of a schedule used since midnight in its time zone."""
    conn = home.db.read()
    life.load(conn, task_id, owner)
    start, end = _day(clock.now(), zone(life.zone_of(conn, task_id)))
    return _use(conn, start, end, task_id)


# --- For the clockwork and the chats --------------------------------------------------------------


def reached(tx: sqlite3.Connection, task: Task) -> Held | None:
    """Whether a cap forbids a run of this task now. The person is told once a day."""
    if (schedule := _schedule_above(tx, task)) and (found := _of_schedule(tx, schedule)):
        return _hold(tx, schedule.owner, schedule.id, *found)
    return _reached_by_all(tx, by_person=_by_person(tx, task))


def crowded(tx: sqlite3.Connection, task: Task | None, *, by_person: bool = True) -> bool:
    """Whether the questions at work may use up what a cap leaves, so that one more has to wait for
    them. Nothing is over yet, so nobody is told."""
    if task is not None:
        if (schedule := _schedule_above(tx, task)) and _of_schedule(tx, schedule, reserve=True):
            return True
        by_person = _by_person(tx, task)
    return _of_all(tx, by_person=by_person, reserve=True) is not None


class Left(NamedTuple):
    """What one limit leaves for a question, and what of that the questions at work may use."""

    tokens: int | None  # None: this limit is not in tokens
    microusd: int | None
    held: tuple[int, int]  # tokens and money


def left(tx: sqlite3.Connection, task: Task | None, *, by_person: bool = True) -> list[Left]:
    """What the caps that hold for this task, or for a question of nobody's task, leave."""
    found = []
    if task is not None:
        by_person = _by_person(tx, task)
        if (schedule := _schedule_above(tx, task)) is not None:
            own = Caps(schedule.limits.day_tokens, schedule.limits.day_microusd, 0)
            use = _use(tx, *_day(clock.now(), zone(life.zone_of(tx, schedule.id))), schedule.id)
            found.append((own, use, asks.reserved(tx, "1" + _ASKED_IN_TREE, (schedule.id,))))
    found.append((_read(tx), _use(tx, *_day(clock.now(), None)), asks.reserved(tx)))
    return [_left(*one, by_person=by_person) for one in found]


def _left(caps: Caps, use: Use, held: tuple[int, int], *, by_person: bool) -> Left:
    part = 100 if by_person else 100 - caps.reserve_percent
    return Left(
        None
        if caps.tokens is None
        else caps.tokens * part // 100 - use.tokens - use.assumed_tokens,
        None
        if caps.microusd is None
        else caps.microusd * part // 100 - use.microusd - use.assumed_microusd,
        held,
    )


def _of_schedule(
    tx: sqlite3.Connection, schedule: Task, *, reserve: bool = False
) -> tuple[str, datetime, datetime] | None:
    limits = schedule.limits
    if limits.day_tokens is None and limits.day_microusd is None:
        return None
    start, end = _day(clock.now(), zone(life.zone_of(tx, schedule.id)))
    caps = Caps(limits.day_tokens, limits.day_microusd, 0)
    use = _use(tx, start, end, schedule.id)
    if reserve:
        use = _reserve(use, asks.reserved(tx, "1" + _ASKED_IN_TREE, (schedule.id,)))
    said = _over(caps, use, f"the schedule {schedule.title!r}", by_person=True)
    return (said, start, end) if said else None


def _reserve(use: Use, more: tuple[int, int]) -> Use:
    return replace(use, tokens=use.tokens + more[0], microusd=use.microusd + more[1])


def held(tx: sqlite3.Connection, *, by_person: bool) -> str | None:
    """Why nothing that costs may start now, if a cap for all is reached."""
    found = _reached_by_all(tx, by_person=by_person)
    return found.on.text if found else None


def check_chat(home: Home, *, by_person: bool) -> None:
    with home.db.tx() as tx:
        held = _reached_by_all(tx, by_person=by_person)
    if held is not None:
        raise Refused(held.on.text)


def _reached_by_all(tx: sqlite3.Connection, *, by_person: bool) -> Held | None:
    found = _of_all(tx, by_person=by_person)
    return _hold(tx, LOCAL_OWNER, "all", *found) if found else None


def _of_all(
    tx: sqlite3.Connection, *, by_person: bool, reserve: bool = False
) -> tuple[str, datetime, datetime] | None:
    caps = _read(tx)
    if caps.tokens is None and caps.microusd is None:
        return None
    start, end = _day(clock.now(), None)
    use = _use(tx, start, end)
    if reserve:
        use = _reserve(use, asks.reserved(tx))
    said = _over(caps, use, "this computer", by_person=by_person)
    return (said, start, end) if said else None


def _hold(
    tx: sqlite3.Connection, owner: str, subject: str, said: str, start: datetime, end: datetime
) -> Held:
    task_id = None if subject == "all" else subject
    notices.tell_once(tx, owner, "cap", subject, stamp(start), said, task_id)
    return Held(On("budget", said), end)


def _over(caps: Caps, use: Use, whose: str, *, by_person: bool) -> str:
    part = 100 if by_person else 100 - caps.reserve_percent
    for cap, used, assumed, unknown, show in (
        (caps.tokens, use.tokens, use.assumed_tokens, use.unmeasured, _tokens),
        (caps.microusd, use.microusd, use.assumed_microusd, use.unpriced, _dollars),
    ):
        if cap is None or used + assumed < cap * part / 100:
            continue
        text = f"The cap of {show(cap)} a day for {whose} is reached: {show(used + assumed)} used."
        if part < 100:
            text = (
                f"{show(used + assumed)} of the cap of {show(cap)} a day for {whose} are used."
                f" The last {caps.reserve_percent}% are for what you start yourself."
            )
        if assumed:
            text += f" Of these, {show(assumed)} are assumed for {unknown} run(s) of unknown use."
        return f"{text} Work goes on after midnight, or when you raise the cap."
    return ""


def _tokens(count: int) -> str:
    return f"{count:,} tokens"


def _dollars(microusd: int) -> str:
    return f"${microusd / 1e6:,.2f}"


def _schedule_above(tx: sqlite3.Connection, task: Task) -> Task | None:
    while task.parent_id is not None:
        task = life.load(tx, task.parent_id)
        if tx.execute(
            "SELECT 1 FROM wakes WHERE task_id = ? AND rule IS NOT NULL", (task.id,)
        ).fetchone():
            return task
    return None


def _by_person(tx: sqlite3.Connection, task: Task) -> bool:
    """Whether the person made, woke or answered this task since it last worked."""
    if task.wake is not None and task.wake.kind == "manual":
        return True
    worked = tx.execute(
        "SELECT max(e.seq) FROM events e JOIN runs r ON r.id = e.run_id"  # noqa: S608
        " WHERE e.task_id = ? AND e.type = 'run.started' AND NOT (r.status = 'error'"
        f" AND coalesce(r.cost_microusd, 1) = 0 AND {_TOKENS} = 0)",
        (task.id,),
    ).fetchone()[0]
    if worked is None and task.parent_id is None:
        return True
    said = tx.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND seq > ? AND (type IN"
        " ('contract_set', 'limits_set', 'approval.decided', ?) OR (type = 'message'"
        " AND json_extract(data, '$.role') = 'person'))",
        (task.id, worked or 0, contracts.CONFIRMED),
    ).fetchone()
    return said is not None


# --- Counting -------------------------------------------------------------------------------------


def _use(
    conn: sqlite3.Connection, start: datetime, end: datetime, schedule_id: str | None = None
) -> Use:
    """A run belongs to the day it started in. One at work counts with what it used so far."""
    below = _TREE if schedule_id else ""
    rows = conn.execute(
        f"SELECT r.engine, r.status = 'running' AS working, {_TOKENS} AS tokens,"  # noqa: S608
        " coalesce(json_extract(r.usage, '$.known'), 1) AS known, r.cost_microusd AS cost"
        f" FROM runs r WHERE r.started_at >= ? AND r.started_at < ?{below}",
        (stamp(start), stamp(end), *([schedule_id] if schedule_id else [])),
    ).fetchall()
    if schedule_id is None:  # a schedule is only forgotten with all its runs
        rows += conn.execute(
            "SELECT engine, 0 AS working, tokens, known, cost_microusd AS cost FROM forgotten_use"
            " WHERE what = 'run' AND at >= ? AND at < ?",
            (stamp(start), stamp(end)),
        ).fetchall()
    if schedule_id is None:  # drafting the checks of a goal card belongs to no task
        rows += draft_log.drafts(conn, stamp(start), stamp(end))
    asked = asks.used(
        conn,
        "a.created_at >= ? AND a.created_at < ?" + (_ASKED_IN_TREE if schedule_id else ""),
        (stamp(start), stamp(end), *([schedule_id] if schedule_id else [])),
    )
    ended = [r for r in rows if not r["working"]]
    unmeasured = [
        r["engine"] for r in ended if not r["known"] or (r["tokens"] == 0 and r["cost"] is None)
    ]
    unpriced = [r["engine"] for r in ended if r["cost"] is None]
    over = [a for a in asked if not a.working]
    uncounted = [a for a in over if not a.known]
    costless = [a for a in over if a.cost is None]
    largest = _largest(conn) if unmeasured or unpriced else {}
    guess = largest.get("", (0, 0))
    return Use(
        runs=len(rows),
        questions=len(asked),
        tokens=sum(r["tokens"] or 0 for r in rows) + sum(a.tokens for a in asked),
        microusd=sum(r["cost"] or 0 for r in rows) + sum(a.cost or 0 for a in asked),
        unmeasured=len(unmeasured) + len(uncounted),
        unpriced=len(unpriced) + len(costless),
        assumed_tokens=sum(
            largest.get(e, (0, 0))[0] or guess[0] or _GUESS_TOKENS for e in unmeasured
        )
        + sum(a.charged[0] - a.tokens for a in uncounted),
        assumed_microusd=sum(
            largest.get(e, (0, 0))[1] or guess[1] or _GUESS_MICROUSD for e in unpriced
        )
        + sum(a.charged[1] for a in costless),
    )


def _largest(conn: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    """The most tokens and money that one run used, for each engine and, as "", for all."""
    rows = conn.execute(
        "SELECT engine, max(tokens) AS tokens, coalesce(max(cost), 0) AS cost FROM ("  # noqa: S608
        f"SELECT r.engine, {_TOKENS} AS tokens, r.cost_microusd AS cost FROM runs r UNION ALL"
        " SELECT engine, tokens, cost_microusd FROM forgotten_use WHERE what = 'run')"
        " GROUP BY engine"
    ).fetchall()
    found = {r["engine"]: (r["tokens"], r["cost"]) for r in rows}
    found[""] = (
        max((t for t, _ in found.values()), default=0),
        max((c for _, c in found.values()), default=0),
    )
    return found


def day(at: datetime | None = None) -> tuple[datetime, datetime]:
    """The midnights around this moment, on this computer."""
    return _day(at or clock.now(), None)


def _day(now: datetime, where: tzinfo | None) -> tuple[datetime, datetime]:
    """The midnights around `now`. Without a zone, this computer's."""
    first = now.astimezone(where).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
    nights = (first, first + timedelta(days=1))
    if where is None:
        return nights[0].astimezone(), nights[1].astimezone()
    return nights[0].replace(tzinfo=where), nights[1].replace(tzinfo=where)


def _read(conn: sqlite3.Connection) -> Caps:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_KEY,)).fetchone()
    return Caps(**json.loads(row["value"])) if row else Caps()
