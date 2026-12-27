"""Watches: code looks whether there is work, and an engine starts only if there is (R16).

For a repeating task its rule says when to look. If there is something to do, or nothing was started
for a day, the occurrence is made as without a watch. Else the pending wake is moved to the next
time, so that a look every minute adds no rows. While an occurrence is open nobody looks.

What was seen is recorded before the work starts (`taken`), and is the known state (`seen`) only
when that occurrence is done. So a change during the work, or work that failed, is found by the next
look. A schedule that repeats a finished task (`follows`) begins with what that task saw, if it was
told to remember it: then its first look compares too. A look that fails is neither a change nor
none: it is tried at the next time.

A task that waits for a time can be watched too, looked at every minute, and started by a change.
Its first look, or the engine that asked for it, records the state to compare with.

A look holds no lease of the task, which goes on waiting. It takes the next fence number and moves
its own next time ahead, in one transaction. If the worker dies, the look is due again by itself; if
the person changed the task meanwhile, what was seen is dropped.

Looks run while nobody is there. They follow the rules of checks in contracts.py for addresses,
paths and programs. Commands are for the person at this computer only. What a look found reaches an
engine as data: names of files or an address, never what they contain.
"""

from __future__ import annotations

import asyncio
import json
import re
import shlex
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
from pydantic import TypeAdapter

from ..home import Home
from ..store.db import canonical, parse_time, stamp
from ..store.events import emit
from ..types import (
    ChecksLook,
    CommandLook,
    Contract,
    FilesLook,
    HttpLook,
    Look,
    PersonCheck,
)
from . import clock, contracts, life, notices, schedules
from .errors import Refused
from .life import Task
from .schedule import next_occurrence
from .workspace import file_hash

A_DAY = timedelta(days=1)
_EVERY = timedelta(minutes=1)
_TELL_AFTER = timedelta(hours=1)
_LONGEST_S = 120.0
_HTTP_S = 30.0
_SPARE_S = 30.0  # between the end of the longest look and when it is due again
_MAX_FILES = 2_000
_MAX_BYTES = 200_000_000
_MAX_LINES_FILE = 10_000_000
_NAMED = 200  # with more files than this, only the patterns are named
_SHOWN = 10
_LOOKS: TypeAdapter[Look] = TypeAdapter(Look)
_REMEMBER = "watch.remember"  # a task that will become a schedule: what that one will look at
SAW = "watch.saw"  # and how that was just before a run


@dataclass(frozen=True)
class Watch:
    task_id: str
    look: Look
    set_by: Literal["person", "engine"]
    every: timedelta | None  # for a wait; a schedule looks at the times of its rule
    until: datetime | None  # for a wait: it starts then in any case
    full_every: timedelta | None  # for a schedule: start after this time without a change too
    started_at: datetime | None
    looked_at: datetime | None
    looks: int
    failing_since: datetime | None
    problem: str | None

    @property
    def text(self) -> str:
        return describe(self.look)


@dataclass(frozen=True)
class Looking:
    task: Task  # with the fence of this look
    watch: Watch
    seen: dict[str, Any] | None


@dataclass(frozen=True)
class _Found:
    changed: bool
    what: str  # for the engine and the person
    state: dict[str, Any] | None  # to compare the next look with


class Looked(Protocol):
    """A task, or one that is about to be made."""

    @property
    def workspace(self) -> Path: ...
    @property
    def contract(self) -> Contract: ...
    @property
    def repeats(self) -> bool: ...


@dataclass(frozen=True)
class Planned:
    workspace: Path
    contract: Contract
    repeats: bool


def describe(look: Look) -> str:
    match look:
        case FilesLook():
            only = f" (lines like {look.lines!r})" if look.lines else ""
            return f"the files {', '.join(look.patterns)}{only}"
        case HttpLook():
            return f"{look.value} at {look.url}" if look.value else look.url
        case CommandLook():
            return f"what `{shlex.join(look.argv)}` prints"
        case ChecksLook():
            return "its checks"


# --- What the person does -------------------------------------------------------------------------


def get(home: Home, owner: str, task_id: str) -> Watch | None:
    conn = home.db.read()
    life.load(conn, task_id, owner)
    row = _row(conn, task_id)
    return _watch(row) if row else None


def set_watch(
    home: Home,
    owner: str,
    task_id: str,
    look: Look,
    *,
    full_every: timedelta | None = A_DAY,
    every: timedelta = _EVERY,
) -> None:
    """Look, and start work only if there is some. For a repeating task, or one that waits for a
    time. `full_every`: start a repeating task after this long without a start, None for never.
    `every` is how often a waiting task is looked at."""
    task = life.load(home.db.read(), task_id, owner)
    check(home, owner, task, look)
    if full_every is not None and full_every < timedelta(hours=1):
        raise Refused("A start without a change can be planned once an hour at most.")
    if every < _EVERY:
        raise Refused("A task can be looked at once a minute at most.")
    text = canonical(look.model_dump())
    with home.db.tx() as tx:
        task = life.load(tx, task_id, owner)
        if task.status != "waiting_wake" or task.wake is None:
            raise Refused("Only a schedule, or a task that waits for a time, can watch something.")
        full = int(full_every.total_seconds()) if full_every and task.repeats else None
        times = (None, None) if task.repeats else (every, task.wake.due_at)
        row = _row(tx, task_id)
        if row is None or row["look"] != text:
            _store(tx, task_id, text, "person", None, *times)
        tx.execute(
            "UPDATE watches SET full_every_s = ?, set_by = 'person' WHERE task_id = ?",
            (full, task_id),
        )
        data = {"look": look.model_dump(), "full_every_s": full}
        emit(tx, owner, "watch.set", data, task_id=task_id)


def accept(tx: sqlite3.Connection, task_id: str) -> None:
    """What the last run was started for is now what is compared with."""
    tx.execute(
        "UPDATE watches SET seen = coalesce(taken, seen), taken = NULL WHERE task_id = ?",
        (task_id,),
    )


def put(
    tx: sqlite3.Connection,
    owner: str,
    task_id: str,
    look: Look,
    full_every: timedelta | Literal["keep"] | None = "keep",
    follows: str | None = None,
) -> None:
    """`set_watch` for a schedule, inside a transaction. `check` it first. `follows`: the task
    that did this work once. What it saw is then known, if it is done and looked at the same."""
    text = canonical(look.model_dump())
    row = _row(tx, task_id)
    if full_every == "keep":
        full_every = _watch(row).full_every if row else A_DAY
    if row is None or row["look"] != text:
        _store(tx, task_id, text, "person", None, None, None)
        if follows is not None and (saw := _saw(tx, owner, follows, task_id, text)):
            _set(tx, task_id, seen=saw["state"], started_at=saw["at"])
    full = int(full_every.total_seconds()) if full_every else None
    tx.execute(
        "UPDATE watches SET full_every_s = ?, set_by = 'person' WHERE task_id = ?", (full, task_id)
    )
    emit(tx, owner, "watch.set", {"look": look.model_dump(), "full_every_s": full}, task_id=task_id)


def remember(tx: sqlite3.Connection, owner: str, task_id: str, look: Look) -> None:
    """Before each run of this task, note what `look` sees. `check` it first."""
    emit(tx, owner, _REMEMBER, {"look": look.model_dump()}, task_id=task_id)


async def before_work(home: Home, task: Task) -> dict[str, Any] | None:
    """What this task was to remember, as it is now, for an event of the kind `SAW`. If nobody can
    look, nothing is known, and the first look of the schedule starts its work."""
    look = _remembered(home.db.read(), task.id)
    if look is None:
        return None
    at = clock.stamp()
    try:
        async with asyncio.timeout(_longest(look)):
            found = await _look(home, task, look, None)
    except Exception:
        return None
    return {"look": look.model_dump(), "state": canonical(found.state), "at": at}


def _remembered(conn: sqlite3.Connection, task_id: str) -> Look | None:
    row = conn.execute(
        "SELECT json_extract(data, '$.look') AS look FROM events WHERE task_id = ? AND type = ?",
        (task_id, _REMEMBER),
    ).fetchone()
    return _LOOKS.validate_json(row["look"]) if row else None


def _saw(
    tx: sqlite3.Connection, owner: str, done_id: str, task_id: str, look: str
) -> dict[str, Any] | None:
    """Before its last run, and only for the same look in the same folder."""
    row = tx.execute(
        "SELECT e.data FROM events e JOIN tasks t ON t.id = e.task_id JOIN tasks n ON n.id = ?"
        " WHERE t.id = ? AND t.owner = ? AND t.status = 'done' AND t.workspace = n.workspace"
        " AND e.type = ? ORDER BY e.seq DESC LIMIT 1",
        (task_id, done_id, owner, SAW),
    ).fetchone()
    saw: dict[str, Any] | None = json.loads(row["data"]) if row else None
    return saw if saw and canonical(saw["look"]) == look else None


def remove_watch(home: Home, owner: str, task_id: str) -> None:
    """A repeating task then starts at each of its times again."""
    with home.db.tx() as tx:
        life.load(tx, task_id, owner)
        schedules.end_quiet(tx, task_id)
        if tx.execute("DELETE FROM watches WHERE task_id = ?", (task_id,)).rowcount == 0:
            raise Refused("This task watches nothing.")
        emit(tx, owner, "watch.removed", {}, task_id=task_id)


def check(home: Home, owner: str, task: Looked, look: Look) -> None:
    """Refuse what this person may not watch."""
    local = owner == home.owner
    match look:
        case CommandLook() if not local:
            raise Refused("Commands work only on your own computer, not on a server.")
        case ChecksLook():
            if not task.repeats:
                raise Refused("The checks of a waiting task run anyway when its time comes.")
            if all(isinstance(c, PersonCheck) for c in task.contract.checks):
                raise Refused("Only you can check this task, so its checks cannot show new work.")
        case HttpLook():
            try:
                url = httpx.URL(look.url)
            except httpx.InvalidURL as error:
                raise Refused(f"{look.url!r} is not an address.") from error
            if url.scheme not in ("http", "https") or not url.host:
                raise Refused("The address must start with http:// or https://.")
        case FilesLook():
            if look.lines and not local:
                # Some expressions take forever, and would stop the server for everyone.
                raise Refused("An expression for lines works only on your own computer.")
            try:
                re.compile(look.lines or "")
                _paths(task.workspace, look.patterns)
            except (re.error, ValueError, OSError, NotImplementedError) as error:
                raise Refused(f"These files cannot be watched: {error}.") from error


# --- What an engine asks for its own wait ---------------------------------------------------------


def for_wait(workspace: Path, patterns: Sequence[str]) -> dict[str, Any]:
    """For `schedule.propose`: the files, and how they are now. A change from here on counts, also
    while the run still works."""
    if len(patterns) > _SHOWN or any(not p.strip() or len(p) > 200 for p in patterns):
        raise Refused(f"Name up to {_SHOWN} files or patterns.")
    look = FilesLook(patterns=list(patterns))
    try:
        state = _files(look, workspace)
    except (ValueError, OSError, NotImplementedError) as error:
        raise Refused(f"These files cannot be watched: {error}.") from error
    return {"look": look.model_dump(), "state": state}


def follow(tx: sqlite3.Connection, task: Task, run_id: str | None, until: datetime) -> None:
    """The run is stored and the task waits until the time it proposed. Watch what it named."""
    row = tx.execute(
        "SELECT json_extract(data, '$.watch') AS watch FROM events WHERE run_id = ?"
        " AND task_id = ? AND type = 'proposal' ORDER BY seq DESC LIMIT 1",
        (run_id, task.id),
    ).fetchone()
    if row is None or row["watch"] is None:
        return
    asked = json.loads(row["watch"])
    state = canonical(asked["state"])
    _store(tx, task.id, canonical(asked["look"]), "engine", state, _EVERY, until)


# --- Looking --------------------------------------------------------------------------------------


def claim(home: Home) -> Looking | None:
    """The next look that is due. Nobody else gets the same one."""
    due = _due(home.db.read())
    if not due:
        return None
    with home.db.tx() as tx:
        for task_id in _due(tx):
            task = life.load(tx, task_id)
            if task.limits.expires_at is not None and task.limits.expires_at <= clock.now():
                continue  # the sweep ends it
            if looking := _begin(tx, task):
                return looking
    return None


def _due(conn: sqlite3.Connection) -> list[str]:
    now = clock.now()
    rows = conn.execute(
        "SELECT w.rule, w.kind, w.due_at, x.* FROM watches x JOIN tasks t ON t.id = x.task_id"
        " JOIN wakes w ON w.id = t.next_wake_id WHERE t.status = 'waiting_wake' ORDER BY w.due_at"
    )
    found = []
    for r in rows:
        at = parse_time(r["due_at"])
        if r["rule"] is not None:
            if r["kind"] == "schedule" and at <= now:
                found.append(r["task_id"])
        elif at > now:
            last = parse_time(r["looked_at"]) if r["looked_at"] else None
            if last is None or last + timedelta(seconds=r["every_s"]) <= now:
                found.append(r["task_id"])
    return found


def _begin(tx: sqlite3.Connection, task: Task) -> Looking | None:
    now, row = clock.now(), _row(tx, task.id)
    if row is None:
        return None
    watch = _watch(row)
    again = now + timedelta(seconds=_longest(watch.look) + _SPARE_S)
    if task.repeats:
        last = tx.execute(
            "SELECT id, status FROM tasks WHERE parent_id = ? ORDER BY rowid DESC LIMIT 1",
            (task.id,),
        ).fetchone()
        if (busy := schedules.blocking(tx, task)) and not schedules.slowed(tx, task, busy):
            schedules.note_busy(tx, task, busy)
            _plan_next(tx, task)
            return None
        # A run that waits for a judgement has done its work: what started it is compared with,
        # and stored when a newer run replaces it (`accept`).
        unjudged = bool(last) and last["status"] in life.OPEN
        if row["taken"] is not None and not unjudged:
            handled = last is not None and (
                last["status"] == "done" or schedules.not_judged(tx, last["id"])
            )
            seen = row["taken"] if handled else row["seen"]
            _set(tx, task.id, seen=seen, taken=None)
        schedules.note_missed(tx, task)
        life.move(tx, task, again)
    else:
        # Its wake is the time it starts at the latest, so `looked_at` says when to look again.
        every = watch.every or _EVERY
        _set(tx, task.id, looked_at=stamp(again - every), looks=watch.looks + 1)
    tx.execute("UPDATE tasks SET fence = fence + 1 WHERE id = ?", (task.id,))
    row = _row(tx, task.id)
    known = row and ((row["taken"] if task.repeats else None) or row["seen"])
    seen = json.loads(known) if known else None
    return Looking(replace(task, fence=task.fence + 1), watch, seen)


async def look(home: Home, looking: Looking) -> None:
    """Look, and store what follows."""
    task, watch = looking.task, looking.watch
    found, problem = None, ""
    try:
        async with asyncio.timeout(_longest(watch.look)):
            found = await _look(home, task, watch.look, looking.seen)
    except Exception as error:
        problem = contracts.explain(error)
    with home.db.tx() as tx:
        now_task, row = life.load(tx, task.id), _row(tx, task.id)
        if now_task.status != "waiting_wake" or now_task.fence != task.fence:
            return
        if now_task.wake is None or task.wake is None or now_task.wake.id != task.wake.id:
            return
        if row is None or _watch(row).look != watch.look:
            if task.repeats:
                life.move(tx, task, clock.now())  # by what the person set instead
            return
        if found is None:
            _failed(tx, task, _watch(row), problem)
        else:
            _set(tx, task.id, failing_since=None, problem=None)
        if task.repeats:
            _after_schedule(tx, task, _watch(row), found)
            # Counted when its result is stored, so that a look that was thrown away is not one.
            _set(tx, task.id, looked_at=clock.stamp(), looks=_watch(row).looks + 1)
        else:
            _after_wait(tx, task, found)


def _after_schedule(tx: sqlite3.Connection, task: Task, watch: Watch, found: _Found | None) -> None:
    now, why = clock.now(), ""
    busy = life.open_occurrence(tx, task.id)
    if busy and schedules.slowed(tx, task, busy):
        _wake_on_change(tx, task, life.load(tx, busy), found)
        _plan_next(tx, task)
        return
    if watch.started_at is None and found and not found.changed and _says_itself(watch.look):
        # Checks that pass say that there is no work. The day without a start counts from here.
        _set(tx, task.id, started_at=stamp(now))
    elif watch.started_at is None:
        why = "This is the first look, so there may be work." if found else ""
    elif found and found.changed:
        why = found.what
    elif watch.full_every is not None and now - watch.started_at >= watch.full_every - _EVERY:
        why = "Nothing seems to have changed, but it was not started for a long time."
    if not why or schedules.blocking(tx, task):
        if not why:
            schedules.note_quiet(tx, task, watch.looks + 1, watch.problem)
        else:
            schedules.end_quiet(tx, task.id)
        _plan_next(tx, task)
        return
    state = canonical(found.state) if found and found.state else None
    if found and schedules.too_soon(tx, task, state):
        _plan_next(tx, task)
        return
    schedules.end_quiet(tx, task.id)
    schedules.replace_unjudged(tx, task)  # first: it keeps what the older run was started for
    _set(tx, task.id, taken=state, started_at=stamp(now))
    life.fire_schedule(tx, task, why)


def _wake_on_change(
    tx: sqlite3.Connection, schedule: Task, run: Task, found: _Found | None
) -> None:
    """A run that waits longer than usual is woken by a real change: another state, or for its
    checks, that they pass now."""
    row = _row(tx, schedule.id)
    if found is None or row is None:
        return
    state = canonical(found.state) if found.state else None
    if (state == row["taken"]) if state else found.changed:
        return
    _set(tx, schedule.id, taken=state)
    life.wake(tx, run, f"Something new while it waited. {found.what}")


def _says_itself(look: Look) -> bool:
    """Whether one look tells if there is work, without an earlier one to compare with."""
    return isinstance(look, ChecksLook)


def _after_wait(tx: sqlite3.Connection, task: Task, found: _Found | None) -> None:
    _set(tx, task.id, looked_at=clock.stamp())
    if found is None or task.wake is None:
        return
    row = _row(tx, task.id)
    if row is not None and row["seen"] is None:
        _set(tx, task.id, seen=canonical(found.state))
    elif found.changed:
        tx.execute("DELETE FROM watches WHERE task_id = ?", (task.id,))
        life.move(tx, task, clock.now(), reason=f"{task.wake.reason} {found.what}")


def _failed(tx: sqlite3.Connection, task: Task, watch: Watch, problem: str) -> None:
    now = clock.now()
    since = watch.failing_since or now
    if now - since >= _TELL_AFTER:
        text = (
            f"TheWorker cannot look at {describe(watch.look)} for {task.title!r}: {problem} It"
            " goes on trying. Until it can look, it does not know of new work."
        )
        notices.tell_once(tx, task.owner, "watch", task.id, stamp(since), text, task.id)
    _set(tx, task.id, failing_since=stamp(since), problem=problem)


def _plan_next(tx: sqlite3.Connection, task: Task) -> None:
    if task.wake is None or task.wake.rule is None:
        raise ValueError("this task does not repeat")
    upcoming = next_occurrence(task.wake.rule, task.wake.tz, clock.now())
    if upcoming is None:
        life.close(tx, task, "expired", "The schedule has ended.", fired=True)
    else:
        life.move(tx, task, upcoming, planned=True)


# --- The four kinds -------------------------------------------------------------------------------


def _longest(look: Look) -> float:
    if isinstance(look, CommandLook):
        return look.timeout_s + 10
    return _HTTP_S + 5 if isinstance(look, HttpLook) else _LONGEST_S


async def _look(home: Home, task: Task, look: Look, seen: dict[str, Any] | None) -> _Found:
    local = task.owner == home.owner
    match look:
        case FilesLook():
            state = await asyncio.to_thread(_files, look, task.workspace)
            return _Found(_differs(state, seen), _names(look, state, seen), state)
        case HttpLook():
            return await _http(look, local, seen)
        case CommandLook():
            if not local:
                raise ValueError("commands cannot run on a shared server")
            workspace = await asyncio.to_thread(task.workspace.resolve, True)
            code, _, printed = await contracts.run_program(look.argv, workspace, look.timeout_s)
            state = {"hash": f"{code} {printed}"}
            what = f"`{shlex.join(look.argv)[:300]}` printed something else, or ended differently."
            return _Found(_differs(state, seen), what, state)
        case ChecksLook():
            problems = await contracts.problems_now(home, task)
            kinds = ", ".join(sorted({p.kind for p in problems}))
            return _Found(bool(problems), f"Its checks do not pass ({kinds}).", None)


def _differs(state: dict[str, Any], seen: dict[str, Any] | None) -> bool:
    return seen is None or state["hash"] != seen["hash"]


def _paths(workspace: Path, patterns: Sequence[str]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for pattern in patterns:
        for name, path in contracts.matching(workspace, pattern):
            found[name] = path
            if len(found) > _MAX_FILES:
                raise ValueError(f"more than {_MAX_FILES} files match")
    return dict(sorted(found.items()))


def _files(look: FilesLook, workspace: Path) -> dict[str, Any]:
    paths = _paths(workspace, look.patterns)
    if sum(p.stat().st_size for p in paths.values()) > _MAX_BYTES:
        raise ValueError(f"these files are larger than {_MAX_BYTES // 1_000_000} MB together")
    lines = re.compile(look.lines) if look.lines else None
    hashes = {
        name: _lines(path, lines) if lines else file_hash(path) for name, path in paths.items()
    }
    state: dict[str, Any] = {"hash": sha256(canonical(hashes).encode()).hexdigest()}
    if len(hashes) <= _NAMED:
        state["files"] = {name: digest[:16] for name, digest in hashes.items()}
    return state


def _lines(path: Path, wanted: re.Pattern[str]) -> str:
    if path.stat().st_size > _MAX_LINES_FILE:
        raise ValueError(f"{path.name} is larger than {_MAX_LINES_FILE // 1_000_000} MB")
    text = path.read_text("utf-8", errors="replace")
    kept = [line for line in text.splitlines() if wanted.search(line)]
    return sha256("\n".join(kept).encode("utf-8", "replace")).hexdigest()


def _names(look: FilesLook, state: dict[str, Any], seen: dict[str, Any] | None) -> str:
    now, before = state.get("files"), (seen or {}).get("files")
    if now is None or before is None:
        return f"Something changed in {', '.join(look.patterns)[:300]}."
    names = sorted({name for name, _ in now.items() ^ before.items()})
    shown = ", ".join(json.dumps(name[:200]) for name in names[:_SHOWN])
    more = f" and {len(names) - _SHOWN} more" if len(names) > _SHOWN else ""
    return f"These files changed, are new or are gone: {shown}{more}."


async def _http(look: HttpLook, local: bool, seen: dict[str, Any] | None) -> _Found:
    known = {k: v for k, v in (seen or {}).get("known", {}).items() if isinstance(v, str)}
    status, headers, body = await contracts.fetch(look.url, local, _HTTP_S, headers=known)
    what = f"{describe(look)[:300]} is not as it was."
    if status == 304 and known and seen is not None:
        return _Found(False, what, seen)
    if status != 200:
        raise ValueError(f"{look.url} answered {status}.")
    if look.value is not None:
        try:
            value = contracts.value_at(json.loads(body), look.value)
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ValueError(f"{look.url} has no {look.value} in its answer.") from error
        body = json.dumps(value, sort_keys=True).encode()
    asked = {
        "if-none-match": headers.get("etag"),
        "if-modified-since": headers.get("last-modified"),
    }
    state = {
        "hash": sha256(body).hexdigest(),
        "known": {k: v[:500] for k, v in asked.items() if v},
    }
    return _Found(_differs(state, seen), what, state)


# --- Rows -----------------------------------------------------------------------------------------


def _row(conn: sqlite3.Connection, task_id: str) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM watches WHERE task_id = ?", (task_id,)
    ).fetchone()
    return row


def _store(
    tx: sqlite3.Connection,
    task_id: str,
    look: str,
    set_by: str,
    seen: str | None,
    every: timedelta | None,
    until: datetime | None,
) -> None:
    schedules.end_quiet(tx, task_id)  # the count of looks starts again
    tx.execute(
        "INSERT OR REPLACE INTO watches(task_id, look, set_by, every_s, until, full_every_s, seen)"
        " VALUES (?,?,?,?,?,NULL,?)",
        (
            task_id,
            look,
            set_by,
            int(every.total_seconds()) if every else None,
            stamp(until) if until else None,
            seen,
        ),
    )


def _set(tx: sqlite3.Connection, task_id: str, **columns: object) -> None:
    names = ", ".join(f"{column} = ?" for column in columns)
    tx.execute(f"UPDATE watches SET {names} WHERE task_id = ?", (*columns.values(), task_id))  # noqa: S608


def _watch(r: sqlite3.Row) -> Watch:
    def time(column: str) -> datetime | None:
        return parse_time(r[column]) if r[column] else None

    def span(column: str) -> timedelta | None:
        return timedelta(seconds=r[column]) if r[column] else None

    return Watch(
        task_id=r["task_id"],
        look=_LOOKS.validate_json(r["look"]),
        set_by=r["set_by"],
        every=span("every_s"),
        until=time("until"),
        full_every=span("full_every_s"),
        started_at=time("started_at"),
        looked_at=time("looked_at"),
        looks=r["looks"],
        failing_since=time("failing_since"),
        problem=r["problem"],
    )
