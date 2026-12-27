"""Schedules: what `worker schedule`, the page and the engine's tool `schedule` share.

A schedule is a repeating task, and each time it is due it makes one occurrence (see life.py).
There is no second kind of schedule. While its wake repeats, `waiting_kind` says what holds it:
None runs it, "person" is paused, "approval" is an engine's proposal that nobody has allowed yet.
"""

from __future__ import annotations

import json
import shlex
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from pydantic import TypeAdapter

from ..context import records
from ..home import Home
from ..store.db import parse_time, stamp
from ..store.events import emit
from ..types import Contract, Limits, Look, ToolContext
from . import approvals, clock, contracts, life, notices, watches
from .errors import Refused
from .life import On, Task
from .schedule import anchored, next_occurrence

PROPOSE, CHANGE = "schedule", "schedule_change"
ACTIONS = (PROPOSE, CHANGE)
KEPT_FOR = timedelta(days=7)
REMIND_AFTER = timedelta(days=30)
MAX_OPEN = 3
_TOLD_AFTER = 3
_MISSED_COUNTED = 1_000
_TOKENS = (
    "(coalesce(json_extract(usage, '$.input_tokens'), 0)"
    " + coalesce(json_extract(usage, '$.output_tokens'), 0))"
)
# A run that gave no count: its zeros are not a measurement.
_UNREPORTED = (
    "(coalesce(json_extract(usage, '$.known'), 1) = 0"
    f" OR ({_TOKENS} = 0 AND cost_microusd IS NULL))"
)
_PAUSED, _RESUMED, _EDITED = "schedule.paused", "schedule.resumed", "schedule.edited"
_UNMET = "schedule.unmet"  # on a watched schedule, after a run that did not finish
_USUAL = 6  # such starts for one event come at their usual times, and from then on less often
_UNWRITTEN = "schedule.unwritten"  # on a run that was told once to write its result again
_QUIET, _MISSED, _SKIPPED = "schedule.quiet", "schedule.missed", "occurrence_skipped"
_QUIET_END = "schedule.quiet_end"  # how many looks a quiet stretch had, once it is over
NOT_JUDGED = "schedule.not_judged"  # on a run that a newer one replaced
_NOT_JUDGED_WHY = "Not judged: a newer run replaced it before anybody said whether it was done."
_NEEDS_PERSON = ("person", "approval", "connection")
_HISTORY = (_PAUSED, _RESUMED, _EDITED, _QUIET, _MISSED, _SKIPPED)
_LOOKS: TypeAdapter[Look] = TypeAdapter(Look)

State = Literal["on", "paused", "proposed", "ended"]
Kind = Literal["run", "skipped", "quiet", "missed", "paused", "resumed", "edited"]


@dataclass(frozen=True)
class Entry:
    """One thing that happened at a time the schedule was due, or a change to it."""

    at: datetime
    kind: Kind
    text: str
    occurrence_id: str | None = None
    proven: bool | None = None  # for a run that has ended
    tokens: int | None = 0  # None: no run reported
    microusd: int | None = 0  # None: the cost is not known
    order: int = 0  # the event's place in the record, for times that are equal
    result: str = ""  # what the last engine run said
    judgement: Literal["", "awaited", "not judged"] = ""
    unreported: int = 0  # engine runs that did not report their tokens
    unpriced: int = 0  # engine runs of unknown cost
    not_checked: str | None = None  # why its result does not prove this run, in words
    not_checked_why: Literal["left_over", "passed_before"] | None = None


@dataclass(frozen=True)
class Schedule:
    task: Task
    rule: str
    tz: str
    state: State
    watch: watches.Watch | None
    next: tuple[datetime, ...]  # the times that will come if nothing changes; empty unless "on"
    last: Entry | None  # the last run
    tokens_7d: int | None
    microusd_7d: int | None
    unreported_7d: int
    unpriced_7d: int
    wrong: tuple[str, ...]  # what a person should know, in words
    change: str | None  # the approval id of a change that waits for a yes
    awaiting: str | None  # the run that waits for the person's judgement
    not_judged: int  # how many runs a newer one replaced
    kind: Literal["job", "watch", "agent"] = "agent"


def short(task_id: str) -> str:
    """The start of an id, enough to type after a command."""
    return task_id[:13]


def upcoming(rule: str, tz: str, count: int = 5, after: datetime | None = None) -> list[datetime]:
    """The next exact times. `rule` should be anchored, or a rule that names its hour."""
    at = after or clock.now()
    found: list[datetime] = []
    while len(found) < count and (at_next := next_occurrence(rule, tz, at)) is not None:
        found.append(at_next)
        at = at_next
    return found


# --- Reading --------------------------------------------------------------------------------------


def list_(home: Home, owner: str) -> list[Schedule]:
    """The schedules that have not ended, the next to run first."""
    ids = home.db.read().execute(
        "SELECT t.id FROM tasks t JOIN wakes w ON w.id = t.next_wake_id"
        " WHERE t.owner = ? AND w.rule IS NOT NULL ORDER BY w.due_at, t.rowid",
        (owner,),
    )
    return [get(home, owner, r["id"]) for r in ids.fetchall()]


def get(home: Home, owner: str, task_id: str) -> Schedule:
    conn = home.db.read()
    task = life.load(conn, task_id, owner)
    rule, tz = _rule_of(conn, task_id)
    state: State = "ended"
    if task.repeats:
        state = {None: "on", "approval": "proposed"}.get(task.waiting_kind, "paused")  # type: ignore[assignment]
    coming: list[datetime] = []
    if state == "on" and task.wake:
        first = task.wake.due_at
        if task.wake.kind == "schedule" and watches.get(home, owner, task_id) is not None:
            first = next_occurrence(rule, tz, clock.now() - timedelta(seconds=1)) or first
        coming = [first, *upcoming(rule, tz, 4, max(first, clock.now()))]
    watch = watches.get(home, owner, task_id)
    entries = _runs(conn, task_id)
    since = clock.now() - timedelta(days=7)
    week = [e for e in entries if e.at >= since]
    change = next(
        (
            a.id
            for a in approvals.pending(home, owner)
            if a.task_id == task_id and a.action == CHANGE
        ),
        None,
    )
    return Schedule(
        task=task,
        rule=rule,
        tz=tz,
        state=state,
        watch=watch,
        next=tuple(coming),
        last=entries[-1] if entries else None,
        tokens_7d=_known(sum(e.tokens or 0 for e in week), sum(e.unreported for e in week)),
        microusd_7d=_known(sum(e.microusd or 0 for e in week), sum(e.unpriced for e in week)),
        unreported_7d=sum(e.unreported for e in week),
        unpriced_7d=sum(e.unpriced for e in week),
        wrong=tuple(_wrong(conn, task, state, watch, change)),
        change=change,
        awaiting=next((e.occurrence_id for e in entries if e.judgement == "awaited"), None),
        not_judged=sum(e.judgement == "not judged" for e in entries),
        kind="job" if task.engine == "job" else "watch" if watch else "agent",
    )


def _known(total: int, unknown: int) -> int | None:
    """A sum of nothing but unknowns is not zero."""
    return None if unknown and not total else total


def history(home: Home, owner: str, task_id: str, limit: int = 100) -> list[Entry]:
    """Newest first: every time it was due, and every change."""
    conn = home.db.read()
    life.load(conn, task_id, owner)
    _rule_of(conn, task_id)
    watch = watches.get(home, owner, task_id)
    tz = _rule_of(conn, task_id)[1]
    ends = {
        data["of"]: (data["count"], parse_time(data["last"]))
        for r in conn.execute(
            "SELECT data FROM events WHERE task_id = ? AND type = ?", (task_id, _QUIET_END)
        )
        for data in [json.loads(r["data"])]
    }
    entries = _runs(conn, task_id)
    rows = conn.execute(
        f"SELECT seq, at, type, data FROM events WHERE task_id = ? AND type IN"  # noqa: S608
        f" ({','.join('?' * len(_HISTORY))}) ORDER BY seq DESC LIMIT ?",
        (task_id, *_HISTORY, limit),
    ).fetchall()
    latest = next((r["seq"] for r in rows if r["type"] == _QUIET), None)
    for r in rows:
        data = json.loads(r["data"])
        at = parse_time(data.get("at", r["at"]))
        looked = ends.get(r["seq"])
        # The latest stretch may still be going on: its looks are counted as of now.
        if not looked and r["seq"] == latest and watch and watch.looked_at:
            looked = (watch.looks - data["looks"] + 1, watch.looked_at)
        entry = _entry(conn, at, r["type"], data, looked, tz)
        entries.append(replace(entry, order=r["seq"]))
    entries.sort(key=lambda e: (e.at, e.order), reverse=True)
    return entries[:limit]


def _entry(
    conn: sqlite3.Connection,
    at: datetime,
    type_: str,
    data: dict[str, Any],
    looked: tuple[int, datetime] | None,  # for a quiet stretch: its looks and the last one
    tz: str,
) -> Entry:
    if type_ == _SKIPPED:
        return Entry(at, "skipped", _why_skipped(conn, data["still_open"]), data["still_open"])
    if type_ == _MISSED:
        count = data["count"]
        many = f"{count} more" if count < _MISSED_COUNTED else f"over {_MISSED_COUNTED} more"
        text = f"Nothing ran due work, so {many} times passed. They are made up once, not each."
        return Entry(at, "missed", text)
    if type_ == _QUIET:
        problem = data.get("problem")
        if not looked or looked[0] < 2:
            text = "Looked: nothing had changed, so no engine started."
            return Entry(
                at, "quiet", f"Looked, but the look failed: {problem}" if problem else text
            )
        count, last = looked
        text = f"Looked {count} times and nothing had changed, so no engine started."
        if problem:
            text = f"Looked {count} times and each look failed: {problem}"
        return Entry(at, "quiet", f"{text} The last of those looks: {_when(last, tz)}.")
    if type_ == _PAUSED:
        until = data.get("until")
        text = "You paused it."
        if until:
            text = f"You paused it until {_when(parse_time(until), data['tz'])}."
        return Entry(at, "paused", text)
    if type_ == _RESUMED:
        return Entry(at, "resumed", data["why"])
    return Entry(at, "edited", data["what"])


def _why_skipped(conn: sqlite3.Connection, occurrence_id: str) -> str:
    row = conn.execute(
        "SELECT status, waiting_on FROM tasks WHERE id = ?", (occurrence_id,)
    ).fetchone()
    text = f"Skipped: the run {short(occurrence_id)} was still open"
    if row and row["status"] == "waiting_on" and row["waiting_on"]:
        return f"{text}, waiting: {row['waiting_on']}"
    return f"{text}."


def _runs(conn: sqlite3.Connection, task_id: str) -> list[Entry]:
    """The occurrences, oldest first."""
    rows = conn.execute(
        "SELECT t.id, t.status, t.waiting_kind, t.waiting_on, t.created_at,"  # noqa: S608
        " (SELECT reason FROM wakes w WHERE w.task_id = t.id ORDER BY w.rowid LIMIT 1) AS why,"
        f" (SELECT coalesce(sum({_TOKENS}), 0) FROM runs r WHERE r.task_id = t.id) AS tokens,"
        " (SELECT coalesce(sum(cost_microusd), 0) FROM runs r WHERE r.task_id = t.id) AS cost,"
        " (SELECT count(*) FROM runs r WHERE r.task_id = t.id) AS runs,"
        " (SELECT count(*) FROM runs r WHERE r.task_id = t.id AND r.engine = 'job'"
        "   AND r.status IN ('lost','cancelled')) AS cut,"
        f" (SELECT count(*) FROM runs r WHERE r.task_id = t.id AND {_UNREPORTED}) AS unreported,"
        " (SELECT count(*) FROM runs r WHERE r.task_id = t.id AND cost_microusd IS NULL)"
        "   AS unpriced,"
        " (SELECT min(seq) FROM events e WHERE e.task_id = t.id) AS seq,"
        " (SELECT summary FROM runs r WHERE r.task_id = t.id ORDER BY r.rowid DESC LIMIT 1)"
        "   AS summary,"
        f" EXISTS (SELECT 1 FROM events e WHERE e.task_id = t.id AND e.type = '{NOT_JUDGED}')"
        "   AS replaced,"
        " (SELECT json_extract(data, '$.reason') FROM events e WHERE e.task_id = t.id"
        "   AND e.type = 'task.closed' ORDER BY e.seq DESC LIMIT 1) AS closed,"
        " (SELECT json_extract(data, '$.text') FROM events e WHERE e.task_id = t.id"
        "   AND e.type = 'job.compared') AS compared"
        " FROM tasks t WHERE t.parent_id = ? ORDER BY t.rowid",
        (task_id,),
    )
    found = []
    for r in rows.fetchall():
        status, proven = r["status"], None
        not_checked = contracts.not_checked(conn, r["id"])
        judgement: Literal["", "awaited", "not judged"] = ""
        if r["replaced"]:
            judgement, result = "not judged", "not judged: a newer run replaced it"
        elif status == "waiting_on" and awaits_judgement(conn, life.load(conn, r["id"])):
            judgement, result = "awaited", "finished, waits for your judgement"
        elif status == "done" and not_checked:
            result = not_checked.text
        elif status == "done":
            result, proven = "proven done", True
        elif status in ("failed", "expired", "cancelled"):
            result, proven = f"{status}, not proven: {r['closed'] or ''}".rstrip(": "), False
        elif status == "waiting_on":
            result = f"not proven, waiting: {r['waiting_on']}"
        else:
            result = "working now" if status == "running" else "not proven yet, it will continue"
        used = f"{r['runs']} run{'' if r['runs'] == 1 else 's'}" if r["runs"] else "no engine"
        text = f"{r['why']} {result[0].upper()}{result[1:].rstrip('.')}. ({used})"
        if r["cut"]:
            text += " A try before was cut off."
        if r["compared"]:
            text += f" {r['compared']}"
        found.append(
            Entry(
                parse_time(r["created_at"]),
                "run",
                text,
                r["id"],
                proven,
                _known(r["tokens"], r["unreported"]),
                _known(r["cost"], r["unpriced"]),
                r["seq"] or 0,
                r["summary"] or "",
                judgement,
                r["unreported"],
                r["unpriced"],
                not_checked.text if not_checked else None,
                not_checked.why if not_checked else None,
            )
        )
    return found


def _wrong(
    conn: sqlite3.Connection,
    task: Task,
    state: State,
    watch: watches.Watch | None,
    change: str | None,
) -> list[str]:
    found = []
    name = short(task.id)
    if state == "proposed":
        found.append(f"An agent proposed it. It runs only after `worker approve {name}`.")
    if state == "paused":
        found.append(task.wake.reason if task.wake else "Paused.")
    if change:
        found.append(f"A change waits for your yes: `worker approve {name}`.")
    if watch and watch.problem:
        found.append(f"The last look failed: {watch.problem}")
    busy = life.open_occurrence(conn, task.id)
    run = life.load(conn, busy) if busy else None
    stuck = run is not None and run.waiting_kind in (*_NEEDS_PERSON, "budget")
    if run and stuck and not awaits_judgement(conn, run):
        found.append(
            f"It stands still: run {short(run.id)} waits on you: {run.waiting_on}"
            f" (`worker show {short(run.id)}`)"
        )
    if streak := _streak(conn, task.id):
        found.append(f"The last {streak[0]} runs failed for the same reason: {streak[1]}")
    return found


def _rule_of(conn: sqlite3.Connection, task_id: str) -> tuple[str, str]:
    row = conn.execute(
        "SELECT rule, tz FROM wakes WHERE task_id = ? AND rule IS NOT NULL"
        " ORDER BY rowid DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None:
        raise Refused("That task is not a schedule. `worker schedule` lists them.")
    return row["rule"], row["tz"]


def _when(moment: datetime, tz: str) -> str:
    from .when import describe

    return describe(moment, tz)


# --- What the person does -------------------------------------------------------------------------


def pause(home: Home, owner: str, task_id: str, until: datetime | None = None) -> None:
    """Nothing starts until `resume`, or until `until`."""
    if until is not None and until <= clock.now():
        raise Refused("That time has passed.")
    with home.db.tx() as tx:
        task = _changeable(tx, owner, task_id)
        assert task.wake is not None  # noqa: S101
        assert task.wake.rule is not None  # noqa: S101
        tz = task.wake.tz
        if until:
            reason = f"Paused until {_when(until, tz)}. It starts again by itself then."
        else:
            reason = f"Paused. `worker schedule resume {short(task_id)}` starts it again."
        life.wait(
            tx,
            task,
            at=until or clock.now() + REMIND_AFTER,
            kind="check_back",
            reason=reason,
            on=On("person", reason),
            rule=task.wake.rule,
        )
        data = {"until": stamp(until) if until else None, "tz": tz}
        _note(tx, owner, task_id, _PAUSED, data)


def resume(home: Home, owner: str, task_id: str) -> datetime:
    with home.db.tx() as tx:
        task = _changeable(tx, owner, task_id)
        if task.waiting_kind != "person":
            raise Refused("This schedule is not paused.")
        return _resume(tx, task, "You resumed it.")


def edit(
    home: Home,
    owner: str,
    task_id: str,
    *,
    rule: str | None = None,
    look: Look | None = None,
    only_on_change: bool = False,
) -> None:
    """A new time or a new watch, from the next occurrence. The history stays. A rule is in the
    schedule's time zone."""
    if rule is None and look is None and not only_on_change:
        raise Refused("Say what to change: the time or what it watches.")
    if only_on_change and look is None:
        found = watches.get(home, owner, task_id)
        if found is None:
            raise Refused("This schedule watches nothing, so only its times start it.")
        look = found.look
    if look is not None:
        watches.check(home, owner, life.load(home.db.read(), task_id, owner), look)
    anchoredrule = None
    if rule is not None:
        conn = home.db.read()
        life.load(conn, task_id, owner)
        anchoredrule = anchored(rule, _rule_of(conn, task_id)[1], clock.now())
    with home.db.tx() as tx:
        task = _changeable(tx, owner, task_id)
        _edit(tx, task, anchoredrule, look, "You", only_on_change)


def note_change(tx: sqlite3.Connection, task: Task, what: str) -> None:
    """For the history."""
    _note(tx, task.owner, task.id, _EDITED, {"what": what})


def run_once(home: Home, owner: str, task_id: str) -> str:
    """One occurrence now. The plan stays. Returns the occurrence."""
    with home.db.tx() as tx:
        task = life.load(tx, task_id, owner)
        if not task.repeats:
            raise Refused("That task is not a schedule that is still running.")
        return start_one(tx, task)


def start_one(tx: sqlite3.Connection, task: Task) -> str:
    """`run_once` inside a transaction, for a schedule the caller has checked."""
    if task.waiting_kind == "approval":
        raise Refused(
            f"Nobody has allowed this schedule yet. `worker approve {short(task.id)}` does."
        )
    if busy := clear_way(tx, task):
        raise Refused(
            f"The last one ({short(busy)}) is still open. Finish it, or `worker cancel "
            f"{short(busy)}`."
        )
    return life.occurrence(tx, task, "You started it.", "manual")


def remove(home: Home, owner: str, task_id: str) -> None:
    """It never starts again. Its runs and history stay."""
    with home.db.tx() as tx:
        task = life.load(tx, task_id, owner)
        if not task.repeats:
            raise Refused("That task is not a schedule that is still running.")
        life.close(tx, task, "cancelled", "You removed it.")


def _changeable(tx: sqlite3.Connection, owner: str, task_id: str) -> Task:
    task = life.load(tx, task_id, owner)
    if not task.repeats:
        raise Refused("That task is not a schedule that is still running.")
    if task.waiting_kind == "approval":
        name = short(task_id)
        raise Refused(
            f"This is a proposal. `worker approve {name}` or `worker deny {name}` it first."
        )
    return task


def _resume(
    tx: sqlite3.Connection, task: Task, why: str, ended: datetime | None = None
) -> datetime:
    """`ended`: when the pause was to end. A time of the rule at that very moment still counts."""
    assert task.wake is not None  # noqa: S101
    assert task.wake.rule is not None  # noqa: S101
    after = ended - timedelta(microseconds=1) if ended else clock.now()
    at = next_occurrence(task.wake.rule, task.wake.tz, after)
    if at is None:
        raise Refused("This schedule has no time left. Remove it, or edit its time.")
    life.wait(
        tx,
        task,
        at=at,
        kind="schedule",
        reason="Its scheduled time.",
        rule=task.wake.rule,
    )
    _note(tx, task.owner, task.id, _RESUMED, {"why": why})
    return at


def _edit(
    tx: sqlite3.Connection,
    task: Task,
    rule: str | None,
    look: Look | None,
    who: str,
    only_on_change: bool = False,
) -> None:
    """`rule` is anchored, `look` is checked."""
    from .when import describe_rule

    assert task.wake is not None  # noqa: S101
    assert task.wake.rule is not None  # noqa: S101
    said = []
    if look is not None:
        watches.put(tx, task.owner, task.id, look, None if only_on_change else "keep")
        said.append(f"watch {watches.describe(look)}{', only on a change' * only_on_change}")
    if rule is not None:
        tz, held = task.wake.tz, task.waiting_kind
        at = task.wake.due_at if held else next_occurrence(rule, tz, clock.now())
        if at is None:
            raise Refused("That schedule never happens again. Check its dates.")
        life.wait(
            tx,
            task,
            at=at,
            kind="check_back" if held else "schedule",
            reason=task.wake.reason if held else "Its scheduled time.",
            on=On(held, task.waiting_on or "") if held else None,
            rule=rule,
        )
        said.append(describe_rule(rule))
    what = f"{who} changed it: now {' and '.join(said)}."
    _note(tx, task.owner, task.id, _EDITED, {"what": what})


# --- What an engine asks for (R18) ----------------------------------------------------------------


@dataclass(frozen=True)
class _Run:
    """Who asks: what the run has, which a proposal can never exceed."""

    by: str  # the schedule, task or chat whose open proposals are counted
    owner: str
    workspace: str
    engine: str
    model: str | None
    access: str
    bot_id: str | None
    limits: Limits
    protected: Sequence[str]
    schedule_id: str | None


def _run_of(conn: sqlite3.Connection, context: ToolContext) -> _Run:
    if context.task_id is not None:
        task = life.load(conn, context.task_id)
        above = life.load(conn, task.parent_id) if task.parent_id else None
        of_schedule = above.id if above and above.repeats else None
        return _Run(
            of_schedule or task.id,
            task.owner,
            str(task.workspace),
            task.engine,
            task.model,
            task.access,
            task.bot_id,
            task.limits,
            tuple(task.contract.protected),
            of_schedule,
        )
    row = conn.execute("SELECT * FROM chats WHERE id = ?", (context.chat_id,)).fetchone()
    if row is None:
        raise Refused("This works in a task or a chat.")
    return _Run(
        row["id"],
        row["owner"],
        row["workspace"],
        row["engine"],
        row["model"],
        context.access,
        row["bot_id"],
        Limits(),
        (),
        None,
    )


def in_schedule(home: Home, context: ToolContext) -> bool:
    """Whether this run belongs to a schedule, so that it has one to change."""
    if context.task_id is None:
        return False
    return _run_of(home.db.read(), context).schedule_id is not None


def mine(home: Home, context: ToolContext) -> list[Schedule]:
    """What this run may know about: its own proposals and its own schedule."""
    conn = home.db.read()
    run = _run_of(conn, context)
    ids = [run.schedule_id] if run.schedule_id else []
    ids += [
        r["task_id"]
        for r in conn.execute(
            "SELECT a.task_id FROM approvals a WHERE a.action = ?"
            " AND json_extract(a.payload, '$.by') = ? ORDER BY a.rowid",
            (PROPOSE, run.by),
        )
    ]
    found = (get(home, run.owner, i) for i in dict.fromkeys(ids))
    return [s for s in found if s.state != "ended"]


def propose(
    home: Home,
    context: ToolContext,
    *,
    goal: str,
    rule: str,
    tz: str,
    checks: Contract,
    look: Look | None = None,
    commands: Sequence[Sequence[str]] = (),
) -> str:
    """A schedule that waits for the person's yes. Returns its id. `checks` holds checks only.
    With `commands` it is a job: they run at its times, and no engine."""
    from . import contracts, jobs, steering, tasks

    run = _run_of(home.db.read(), context)
    workspace = Path(run.workspace)
    if commands:
        if run.owner != home.owner:
            raise Refused("Jobs run commands, so they work only on the person's own computer.")
        contract = jobs.contract(workspace, commands, extra=checks.checks, protect=run.protected)
    else:
        contract = contracts.record(workspace, checks.checks, run.protected)
    now = clock.now()
    rule = anchored(rule, tz, now)
    first = next_occurrence(rule, tz, now)
    if first is None:
        raise Refused("That schedule never happens.")
    steers = steering.look(workspace) if contract.checks else None
    with home.db.tx() as tx:
        _room(tx, run.by)
        task_id = tasks.insert(
            tx,
            home,
            run.owner,
            goal,
            workspace,
            engine=jobs.JOB if commands else run.engine,
            model=None if commands else run.model,
            access=run.access,  # type: ignore[arg-type]
            contract=contract,
            limits=run.limits,
            start_at=first,
            rule=rule,
            tz=tz,
            bot_id=run.bot_id,
        )
        records.by_program(tx, task_id)  # an agent wrote the goal, also when the person says yes
        if steers is not None:
            steering.remember(tx, run.owner, task_id, steers)
        if commands:
            emit(tx, run.owner, jobs.SET, jobs.settings(len(commands)), task_id=task_id)
        task = life.load(tx, task_id)
        if look is not None:
            watches.check(home, run.owner, task, look)
        reason = "An agent proposed it. It waits for your yes."
        life.wait(
            tx,
            task,
            at=now + KEPT_FOR,
            kind="check_back",
            reason=reason,
            on=On("approval", reason),
            rule=rule,
        )
        if look is not None:
            watches.put(tx, run.owner, task_id, look)  # nobody looks before the yes
        payload = _shown(tx, run, task, rule, tz, look) | {"goal": task.goal}
        if commands:
            payload |= {"job": _job_shown(workspace, commands)}
        approvals.ask_in(tx, task, PROPOSE, payload, KEPT_FOR)
    return task_id


def _job_shown(workspace: Path, commands: Sequence[Sequence[str]]) -> dict[str, Any]:
    """The exact commands and the text of the script files they name, for the person's yes."""
    from . import jobs

    texts = jobs.script_texts(workspace, commands)
    return {"commands": [list(argv) for argv in commands], "scripts": texts}


def change(
    home: Home,
    context: ToolContext,
    *,
    rule: str | None = None,
    look: Look | None = None,
) -> str:
    """Ask for a new time or watch for the schedule this run belongs to. Returns the schedule."""
    if rule is None and look is None:
        raise Refused("Say what to change: the time or what it watches.")
    conn = home.db.read()
    run = _run_of(conn, context)
    if run.schedule_id is None:
        raise Refused("This run does not belong to a schedule. Use `propose` for a new one.")
    task = life.load(conn, run.schedule_id, run.owner)
    assert task.wake is not None  # noqa: S101
    tz = task.wake.tz
    if rule is not None:
        rule = anchored(rule, tz, clock.now())
    if look is not None:
        watches.check(home, run.owner, task, look)
    with home.db.tx() as tx:
        task = life.load(tx, run.schedule_id, run.owner)
        _room(tx, run.by)
        payload = _shown(tx, run, task, rule, tz, look) | {"goal": task.goal}
        approvals.ask_in(tx, task, CHANGE, payload, KEPT_FOR)
    return task.id


def _room(tx: sqlite3.Connection, by: str) -> None:
    count = tx.execute(
        "SELECT count(*) FROM approvals a JOIN tasks t ON t.id = a.task_id"
        " WHERE a.action IN (?,?) AND a.status = 'asked' AND a.expires_at > ?"
        " AND json_extract(a.payload, '$.by') = ?"
        " AND t.status IN ('running','waiting_wake','waiting_on')",
        (*ACTIONS, clock.stamp(), by),
    ).fetchone()[0]
    if count >= MAX_OPEN:
        raise Refused(
            f"{MAX_OPEN} proposals already wait for the person. Do not propose more until they"
            " have answered."
        )


def _shown(
    tx: sqlite3.Connection,
    run: _Run,
    task: Task,
    rule: str | None,
    tz: str,
    look: Look | None,
) -> dict[str, Any]:
    """Exactly what the person is shown, and what the yes covers."""
    used = tx.execute(
        f"SELECT avg({_TOKENS}) FROM runs r JOIN tasks t ON t.id = r.task_id"  # noqa: S608
        f" WHERE (t.id = ? OR t.parent_id = ?) AND {_TOKENS} > 0",
        (run.by, run.by),
    ).fetchone()[0]
    times = upcoming(rule or task.wake.rule, tz, 3) if task.wake and task.wake.rule else []
    return {
        "by": run.by,
        "rule": rule,
        "tz": tz,
        "next": [stamp(t) for t in times],
        "engine": task.engine,
        "access": task.access,
        "folder": str(task.workspace),
        "checks": task.contract.model_dump(mode="json"),
        "watch": look.model_dump(mode="json") if look else None,
        "tokens_per_run": round(used) if used else None,
    }


def describe_proposal(action: str, payload: dict[str, Any]) -> list[str]:
    """What the person sees before the yes, one line each."""
    from ..cli.render import checks_in_words
    from .when import describe_rule

    new = action == PROPOSE
    lines = [f"{'A new schedule' if new else 'A change to the schedule'}: {payload['goal']}"]
    if payload["rule"]:
        lines.append(f"When: {describe_rule(payload['rule'])}")
    lines += [f"  next: {_when(parse_time(t), payload['tz'])}" for t in payload["next"]]
    if payload["watch"]:
        look = _LOOKS.validate_python(payload["watch"])
        lines.append(f"Starts only when this changed: {watches.describe(look)}")
        if new:
            lines.append("  and once a day without a change, as a safety check")
    job = payload.get("job")
    if job:
        lines.append("A job: no engine and no model. It runs, without a shell:")
        lines += [f"  {shlex.join(argv)}" for argv in job["commands"]]
        for name, text in job["scripts"].items():
            lines.append(f"{name} says:")
            lines += [f"  | {line}" for line in text.splitlines()]
    else:
        access = payload["access"].replace("_", " ")
        lines.append(f"Engine: {payload['engine']}   Access: {access}")
    lines.append(f"Folder: {payload['folder']}")
    contract = Contract.model_validate(payload["checks"])
    if job:
        contract = contract.model_copy(update={"checks": contract.checks[len(job["commands"]) :]})
    checks = checks_in_words(contract) if contract.__dict__["checks"] else []
    lines += [f"Done when: {words}" for words in checks]
    if job:
        lines.append("Done when each command exits with 0.")
        return lines
    used = payload["tokens_per_run"]
    lines.append(
        f"A run of this kind used about {used:,} tokens so far."
        if used
        else "What a run uses is not known yet."
    )
    return lines


def decided(
    tx: sqlite3.Connection, task: Task, action: str, payload: dict[str, Any], yes: bool
) -> None:
    """The person answered a proposal, in the transaction that stores the answer."""
    if action == PROPOSE:
        if not yes:
            life.close(tx, task, "cancelled", "You said no to this proposal.")
        elif task.waiting_kind == "approval":
            _resume(tx, task, "You allowed it.")
    elif yes and task.repeats:
        look = _LOOKS.validate_python(payload["watch"]) if payload["watch"] else None
        _edit(tx, task, payload["rule"], look, "An agent proposed and you")


# --- For the clockwork ----------------------------------------------------------------------------


def held_due(tx: sqlite3.Connection, task: Task) -> None:
    """The wake of a paused or proposed schedule is due: no occurrence starts from it."""
    assert task.wake is not None  # noqa: S101
    if task.waiting_kind == "approval":
        days = KEPT_FOR.days
        life.close(tx, task, "expired", f"Nobody said yes within {days} days.", fired=True)
        return
    row = tx.execute(
        "SELECT json_extract(data, '$.until') AS until FROM events WHERE task_id = ?"
        " AND type = ? ORDER BY seq DESC LIMIT 1",
        (task.id, _PAUSED),
    ).fetchone()
    if row and row["until"]:
        _resume(tx, task, "The pause ended.", parse_time(row["until"]))
        return
    emit(tx, task.owner, "reminder", {"on": "person", "text": task.waiting_on}, task_id=task.id)
    life.wait(
        tx,
        task,
        at=clock.now() + REMIND_AFTER,
        kind="check_back",
        reason=task.wake.reason,
        on=On("person", task.waiting_on or "Paused."),
        fired=True,
        rule=task.wake.rule,
    )


def note_missed(tx: sqlite3.Connection, task: Task) -> None:
    """Times that passed while nothing ran due work, so that the history can explain them."""
    wake = task.wake
    if wake is None or wake.rule is None or wake.kind != "schedule":
        return
    now, at, count = clock.now(), wake.due_at, 0
    while count < _MISSED_COUNTED:
        following = next_occurrence(wake.rule, wake.tz, at)
        if following is None or following > now:
            break
        at, count = following, count + 1
    since = stamp(wake.due_at)
    told = tx.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND type = ? AND json_extract(data, '$.since') = ?",
        (task.id, _MISSED, since),
    ).fetchone()
    if count and not told:
        _note(tx, task.owner, task.id, _MISSED, {"since": since, "count": count})


def note_quiet(tx: sqlite3.Connection, task: Task, look: int, problem: str | None) -> None:
    """A look started nothing. One event for a stretch of such looks, not one for each. A run, or
    a look with another outcome, ends the stretch. `look` is the number of this look."""
    open_ = _open_quiet(tx, task.id)
    last = _last_event(tx, task.id)
    if open_ and last and last[0] == _QUIET and open_[1].get("problem") == problem:
        ran = tx.execute(
            "SELECT min(seq) > ? FROM events WHERE task_id ="
            " (SELECT id FROM tasks WHERE parent_id = ? ORDER BY rowid DESC LIMIT 1)",
            (open_[0], task.id),
        ).fetchone()[0]
        if not ran:
            return
    end_quiet(tx, task.id)
    _note(tx, task.owner, task.id, _QUIET, {"looks": look, "problem": problem})


def end_quiet(tx: sqlite3.Connection, task_id: str) -> None:
    """Write down how many looks the open quiet stretch had. Call it before the look that ends it
    is counted: what the history says about the stretch then stays as it is."""
    open_ = _open_quiet(tx, task_id)
    if not open_:
        return
    row = tx.execute(
        "SELECT w.looks, w.looked_at, t.owner FROM watches w JOIN tasks t ON t.id = w.task_id"
        " WHERE w.task_id = ?",
        (task_id,),
    ).fetchone()
    if row is None or row["looked_at"] is None:
        return
    seq, data = open_
    ended = {"of": seq, "count": row["looks"] - data["looks"] + 1, "last": row["looked_at"]}
    _note(tx, row["owner"], task_id, _QUIET_END, ended)


def _open_quiet(conn: sqlite3.Connection, task_id: str) -> tuple[int, dict[str, Any]] | None:
    row = conn.execute(
        "SELECT seq, data FROM events q WHERE task_id = ? AND type = ? ORDER BY seq DESC LIMIT 1",
        (task_id, _QUIET),
    ).fetchone()
    if row is None:
        return None
    ended = conn.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND type = ? AND json_extract(data, '$.of') = ?",
        (task_id, _QUIET_END, row["seq"]),
    ).fetchone()
    return None if ended else (row["seq"], json.loads(row["data"]))


def note_busy(tx: sqlite3.Connection, task: Task, occurrence_id: str) -> None:
    """A look was not taken because a run is open. Said once for each run."""
    last = _last_event(tx, task.id)
    if last and last[0] == _SKIPPED and last[1]["still_open"] == occurrence_id:
        return
    note_skipped(tx, task, occurrence_id)


def note_skipped(tx: sqlite3.Connection, task: Task, occurrence_id: str) -> None:
    _note(tx, task.owner, task.id, _SKIPPED, {"still_open": occurrence_id})


def _note(
    tx: sqlite3.Connection, owner: str, task_id: str, type_: str, data: dict[str, Any]
) -> None:
    """An event of the history, with the time the core goes by."""
    emit(tx, owner, type_, data | {"at": clock.stamp()}, task_id=task_id)


def _last_event(tx: sqlite3.Connection, task_id: str) -> tuple[str, dict[str, Any]] | None:
    row = tx.execute(
        f"SELECT type, data FROM events WHERE task_id = ? AND type IN"  # noqa: S608
        f" ({','.join('?' * len(_HISTORY))}) ORDER BY seq DESC LIMIT 1",
        (task_id, *_HISTORY),
    ).fetchone()
    return (row["type"], json.loads(row["data"])) if row else None


def awaits_judgement(conn: sqlite3.Connection, run: Task) -> bool:
    """Whether a run of a schedule has finished its work and only the person's "is it done?" is
    open. A question of its own, an approval, a sign-in or files that steer a check are not that."""
    if run.parent_id is None or (run.status, run.waiting_kind) != ("waiting_on", "person"):
        return False
    row = conn.execute(
        "SELECT contract_hash, results FROM proofs WHERE task_id = ? ORDER BY rowid DESC LIMIT 1",
        (run.id,),
    ).fetchone()
    if row is None or row["contract_hash"] != life.contract_hash(run.contract):
        return False
    results = json.loads(row["results"])
    open_ = [r for r in results if r["status"] != "pass"]
    if any(r["status"] != "needs_person" or r["kind"] == contracts.STEERED for r in open_):
        return False
    # The wait is for exactly these questions of the check, not for one the engine asked.
    return bool(open_) and run.waiting_on == " ".join(r["detail"] for r in open_)


def not_judged(conn: sqlite3.Connection, task_id: str) -> bool:
    """Whether a newer run replaced this one before anybody judged it."""
    found = conn.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND type = ?", (task_id, NOT_JUDGED)
    ).fetchone()
    return found is not None


def not_judged_ids(home: Home, owner: str) -> frozenset[str]:
    rows = home.db.read().execute(
        "SELECT task_id FROM events WHERE owner = ? AND type = ?", (owner, NOT_JUDGED)
    )
    return frozenset(r["task_id"] for r in rows)


def _given_up(conn: sqlite3.Connection, run: Task) -> bool:
    """The harness stopped trying: only the person could make it go on."""
    return (
        run.waiting_kind in ("person", "budget")
        and (
            run.attempts >= run.limits.max_attempts or run.no_progress >= run.limits.max_no_progress
        )
        and not awaits_judgement(conn, run)
    )


def blocking(tx: sqlite3.Connection, schedule: Task) -> str | None:
    """The open run that keeps the next one from starting. One that was given up on ends as failed
    here. One that waits for the person is told to them once: the schedule stands still."""
    busy = life.open_occurrence(tx, schedule.id)
    if busy is None:
        return None
    run = life.load(tx, busy)
    if awaits_judgement(tx, run):
        return None
    if _given_up(tx, run):
        life.close(tx, run, "failed", _failure(tx, run.id) or run.waiting_on or "It gave up.")
        return None
    if run.waiting_kind in _NEEDS_PERSON:
        text = (
            f"The schedule {schedule.title!r} stands still: its run {short(run.id)} waits on you:"
            f" {run.waiting_on} (`worker show {short(run.id)}`)"
        )
        subject = f"still.{schedule.id}"
        notices.tell_once(tx, schedule.owner, "schedule", subject, run.id, text, run.id)
    return busy


def replace_unjudged(tx: sqlite3.Connection, schedule: Task) -> None:
    """A newer run is about to start: the one that only waits for a judgement closes, neither
    proven nor failed. What it was started for counts as seen."""
    busy = life.open_occurrence(tx, schedule.id)
    if busy and awaits_judgement(tx, run := life.load(tx, busy)):
        _note(tx, run.owner, run.id, NOT_JUDGED, {})
        life.close(tx, run, "cancelled", _NOT_JUDGED_WHY)
        watches.accept(tx, schedule.id)


def nothing_new_to_write(tx: sqlite3.Connection, run: Task, proof: contracts.Proof) -> bool:
    """What a watched run that only did not write its result again leads to. Only for a run that
    ended well and asked for nothing: the caller sees to that. A change may need nothing to be
    written, and then no number of tries writes it. So it is told the reason once, and if it then
    still does not write, it closes unproven and the looking goes on. False when this is not such
    a run."""
    left = [r for r in proof.results if r.status != "pass"]
    if run.parent_id is None or not left:
        return False
    if not all(isinstance(r, contracts.LeftOver) and r.status == "fail" for r in left):
        return False
    watched = tx.execute("SELECT 1 FROM watches WHERE task_id = ?", (run.parent_id,)).fetchone()
    if watched is None:
        return False
    told = tx.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND type = ?", (run.id, _UNWRITTEN)
    ).fetchone()
    if told is None:
        _note(tx, run.owner, run.id, _UNWRITTEN, {})
        life.wake(tx, run, "The checks did not pass yet. Trying again.")
        return True
    why = (
        "Not checked: it was told that the result is still the one from an earlier run, and did"
        " not write it. There may have been nothing to write. What it was started for counts as"
        " seen, and the schedule goes on."
    )
    life.close(tx, run, "cancelled", why)
    watches.accept(tx, run.parent_id)
    started = tx.execute(
        "SELECT reason FROM wakes WHERE task_id = ? ORDER BY rowid LIMIT 1", (run.id,)
    ).fetchone()[0]
    text = (
        f"Not checked: {run.title!r}. {started} Its run wrote no new result, so this counts as"
        f" seen. `worker show {short(run.id)}`"
    )
    notices.tell(tx, run.owner, "schedule", text, run.id)  # each event, also on the same day
    return True


# --- Starts that get nowhere ----------------------------------------------------------------------
# A watched schedule whose runs end without finishing and without changing anything is started for
# the same event again and again. After a few such starts each one waits twice as long as the last.


def note_unmet(tx: sqlite3.Connection, run: Task) -> None:
    """After an engine's run that did not pass its checks."""
    if run.parent_id is None:
        return
    row = tx.execute("SELECT taken FROM watches WHERE task_id = ?", (run.parent_id,)).fetchone()
    if row is None:
        return
    event = _event_of(tx, run.parent_id, row["taken"])
    mark = [event, run.progress_hash]
    last = _unmet(tx, run.parent_id)
    n = last["n"] + 1 if last and last["mark"] == mark else 1
    _note(tx, run.owner, run.parent_id, _UNMET, {"mark": mark, "n": n, "run": run.id})
    if n == _USUAL:
        schedule = life.load(tx, run.parent_id)
        text = (
            f"{schedule.title!r} was started {n} times for the same thing and nothing changed. It"
            " now waits longer each time, at most a day. A real change starts it at once."
            f" `worker show {short(run.id)}`"
        )
        notices.tell_once(tx, run.owner, "schedule", schedule.id, event, text, run.id)


def held_back(tx: sqlite3.Connection, run: Task, at: datetime) -> datetime:
    """When the next try of this run starts: `at`, or later if its starts get nowhere."""
    last = _unmet(tx, run.parent_id) if run.parent_id else None
    if last is None or last["run"] != run.id or last["n"] < _USUAL:
        return at
    later = max(at, clock.now() + _longer(last["n"]))
    return min(later, run.limits.expires_at or later)


def too_soon(tx: sqlite3.Connection, schedule: Task, state: str | None) -> bool:
    """Whether a look that found `state` starts nothing yet: the same thing as before, which got
    nowhere often enough."""
    last = _unmet(tx, schedule.id)
    if last is None or last["n"] < _USUAL or last["mark"][0] != _event_of(tx, schedule.id, state):
        return False
    return clock.now() < parse_time(last["at"]) + _longer(last["n"])


def slowed(tx: sqlite3.Connection, schedule: Task, run_id: str) -> bool:
    """Whether this open run waits longer than usual. Then the schedule goes on looking, so that a
    real change wakes it at once."""
    last = _unmet(tx, schedule.id)
    if last is None or last["run"] != run_id or last["n"] < _USUAL:
        return False
    run = life.load(tx, run_id)
    return run.status == "waiting_wake" and run.wake is not None and run.wake.kind != "event"


def _longer(n: int) -> timedelta:
    return min(timedelta(hours=1) * 2 ** min(n - _USUAL, 5), timedelta(hours=24))


def _event_of(tx: sqlite3.Connection, schedule_id: str, state: str | None) -> str:
    """One event: what the look saw, since the last run of the schedule that was done."""
    done = tx.execute(
        "SELECT id FROM tasks WHERE parent_id = ? AND status = 'done' ORDER BY rowid DESC LIMIT 1",
        (schedule_id,),
    ).fetchone()
    return sha256(f"{state}|{done['id'] if done else ''}".encode()).hexdigest()[:16]


def _unmet(tx: sqlite3.Connection, schedule_id: str) -> dict[str, Any] | None:
    row = tx.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq DESC LIMIT 1",
        (schedule_id, _UNMET),
    ).fetchone()
    return json.loads(row["data"]) if row else None


def clear_way(tx: sqlite3.Connection, schedule: Task) -> str | None:
    """Before a run starts. Returns the run that stands in the way, if one does."""
    if busy := blocking(tx, schedule):
        return busy
    replace_unjudged(tx, schedule)
    return None


def _failure(conn: sqlite3.Connection, task_id: str) -> str:
    """Why a run failed, in words that are the same when the reason is the same: the checks that
    did not pass."""
    row = conn.execute(
        "SELECT results FROM proofs WHERE task_id = ? AND passed = 0 ORDER BY rowid DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None:
        return ""
    failed = [r["detail"] for r in json.loads(row["results"]) if r["status"] != "pass"]
    return f"these checks did not pass: {'; '.join(failed)}" if failed else ""


def _streak(conn: sqlite3.Connection, schedule_id: str) -> tuple[int, str, str] | None:
    """(how many, why, the first of them) when the last runs failed alike, from three on."""
    count, why, first = 0, "", ""
    rows = conn.execute(
        "SELECT id, status FROM tasks WHERE parent_id = ? ORDER BY rowid DESC LIMIT 50",
        (schedule_id,),
    ).fetchall()
    for number, r in enumerate(rows):
        run = life.load(conn, r["id"])
        if not_judged(conn, run.id) or awaits_judgement(conn, run):
            continue  # neither proven nor failed
        if run.open and not _given_up(conn, run):
            if number == 0:
                continue  # the newest may still be working
            break
        if run.status in ("done", "cancelled"):
            break
        reason = _failure(conn, run.id) or _closed_why(conn, run)
        if count and reason != why:
            break
        count, why, first = count + 1, reason, run.id
    return (count, why, first) if count >= _TOLD_AFTER else None


def _closed_why(conn: sqlite3.Connection, run: Task) -> str:
    if run.open:
        return run.waiting_on or ""
    row = conn.execute(
        "SELECT json_extract(data, '$.reason') AS why FROM events WHERE task_id = ?"
        " AND type = 'task.closed' ORDER BY seq DESC LIMIT 1",
        (run.id,),
    ).fetchone()
    return (row["why"] if row else None) or run.status


def tell_of_failures(tx: sqlite3.Connection, run: Task) -> None:
    """A run failed or was given up on. After three alike, the person is told once."""
    if run.parent_id is None or run.engine == "job":  # a job tells of its failures itself
        return
    above = life.load(tx, run.parent_id)
    if not above.repeats or (found := _streak(tx, above.id)) is None:
        return
    count, why, first = found
    text = (
        f"The schedule {above.title!r} failed {count} times in a row for the same reason: {why}."
        f" It goes on. `worker schedule history {short(above.id)}` shows them."
    )
    notices.tell_once(tx, above.owner, "schedule", above.id, f"{first}:{why}", text, above.id)
