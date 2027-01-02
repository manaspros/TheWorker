"""The clockwork: claim what is due, run it, prove it, store what happens next.

Two processes may run this at once. A claim is one transaction that takes the wake, a lease and
the next fence number. From then on this worker may write only while the task still carries that
fence and its name, which every one of its transactions checks first. The last one stores the
run's result, the proof, the counts and the next state together. So a worker that slept through
its lease, or whose task was cancelled, can store nothing.

If a worker dies, its lease runs out. The next tick marks the run `lost` and starts the task again
at once; if runs keep getting lost, it backs off.

Some wakes never start an engine. A check-back reminds the person and waits again. A confirmation,
a new contract, ended subtasks or a merge that was blocked first run only the checks.

Before a retry, a proposed time or a check-back of a task that ran before, the checks run first,
under the same lease (`Claim.before`). The world may have done the rest, and then no engine is
needed. If they do not pass, what the wake was for goes on, with their fresh results. Until then
the old wait is kept on record, so that a crash cannot turn a wait for the person into a run.

A money limit cannot be kept if a run's cost is unknown. Unknown is not zero: after such a run the
task waits for the person, until they remove the money limit. Tokens and money spent by subtasks
count against their parents too. Tokens follow the same rule.

Runs at the same time share a money limit. Each is given its part when it is claimed, and that part
counts as spent until the run ends. A task that finds everything given out waits its turn.

A schedule with a watch is not claimed here: its look is (see watches.py). Looks run beside the
engines, so that a long run does not hide a change.

One writing task at a time works in a folder and in what is inside it. Others wait their turn.

A run that changes nothing counts towards `max_no_progress`. One that only waits for someone else,
such as an office that has not replied, is no sign of going in circles: if it changed nothing and
asks to be started again in an hour or more, the count stays as it is. It stays bounded, because
each run is still an attempt, and `max_attempts`, the budgets and the end date hold as always.

A run that its provider refused pauses the engine (see pauses.py). If it got no answer at all it was
no attempt either.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, nullcontext, suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, NamedTuple

from ..connect import broker
from ..context.records import Records
from ..context.tools import with_searches
from ..engines import memory
from ..home import Home
from ..memory.load import NotAnswered
from ..skills import copies, place, placed_use, updates
from ..skills import registry as skills
from ..store.db import canonical, new_id, stamp
from ..store.events import emit
from ..types import (
    Capabilities,
    CommandCheck,
    Engine,
    Finished,
    Note,
    PersonCheck,
    RunRequest,
    Started,
    ToolContext,
    ToolStarted,
    Usage,
)
from . import (
    answering,
    approvals,
    asks,
    caps,
    chat,
    choices,
    claims,
    clock,
    contracts,
    forget,
    halt,
    hold,
    holder,
    jobs,
    life,
    links,
    models,
    notices,
    orchestrate,
    pauses,
    pictures,
    prompts,
    replays,
    reward,
    saved,
    schedules,
    steering,
    suggestions,
    tasks,
    trials,
    unanswered,
    undo,
    watches,
    work,
)
from .contracts import Proof
from .errors import Refused
from .life import On, Task
from .models import Picked
from .pauses import Pause
from .reading import Purse
from .schedule import Planned, back_off, clamp, next_time, parse_proposal
from .stream import Recorder, drive, plain_error
from .workspace import fingerprint, overlap

LEASE_S = 90.0
_WATCH_S = 0.5  # how often a worker stores new events and looks whether the task is still its own
_POLL_S = 1.0  # how often new due work is looked for
_SWEEP_S = 30.0
_PROBE_S = 300.0
_MAX_MOVES = 5
_LOOKERS = 4  # looks at the same time
_ANSWERS = 3  # chats at the same time that get the answer to messages that waited
_LOOK_S = 120.0  # how long the checks may take when they are tried before the first run
_REAL_WAIT = timedelta(minutes=45)  # an hour, less the time since the engine asked
_TREE = (
    "WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL"
    " SELECT t.id FROM tasks t JOIN tree ON t.parent_id = tree.id)"
)
_CHECKS_FIRST = (
    contracts.CONFIRMED,
    tasks.CONTRACT_SET,
    "subtasks_closed",
    tasks.RECHECK,
)
_LOOK_KINDS = ("retry", "proposed", "check_back")  # wakes before which the checks run first
_LOOKED = "checks_first"
_MEMORY = "run.memory"  # the run was ended because it used too much
_TOO_BIG = (
    "Two runs in a row used more memory than the limit and were stopped. Make the task smaller. Or"
    " set a higher memory_gb under [limits] in config.toml and start TheWorker again. Then run"
    " `worker wake {}`."
)
_AFTER_A_CRASH = timedelta(minutes=5)
_log = logging.getLogger(__name__)


class LeaseLost(Exception):
    """The task is not this worker's any more. Whatever it still holds must not be stored."""


@dataclass(frozen=True)
class Claim:
    task: Task  # as it is now, with this claim's fence
    worker: str
    run_id: str | None  # None when only the checks run
    engine: str
    reason: str
    last_message: int  # rowid of the newest message when the run started
    max_microusd: int | None = None  # this run's part of the money limits
    max_tokens: int | None = None  # what is left of the token limits
    before: Task | None = None  # as it waited, while the checks run first
    picked: Picked | None = None  # None when no engine starts, or it is a job
    was: Task | None = None  # of a run of a saved script: as it waited, for the engine after it


async def tick(home: Home, engines: Mapping[str, Engine], max_parallel: int = 2) -> list[str]:
    """Work until nothing is due. Returns the ids of the tasks it worked on, in order."""
    if why := work.held(home):
        raise Refused(why)
    return await _work(home, engines, max_parallel, None)


async def serve(
    home: Home, engines: Mapping[str, Engine], stop: asyncio.Event, max_parallel: int = 2
) -> None:
    """Like `tick`, until `stop` is set or the person stops all work. What is stopped half way
    continues next time."""
    await _work(home, engines, max_parallel, stop)


async def _work(
    home: Home, engines: Mapping[str, Engine], max_parallel: int, stop: asyncio.Event | None
) -> list[str]:
    worker = holder.new_name()
    active: set[asyncio.Task[None]] = set()
    looking: set[asyncio.Task[None]] = set()
    answering: dict[str, asyncio.Task[None]] = {}  # by chat
    stopping = asyncio.create_task(stop.wait()) if stop else None
    calls: asyncio.Task[None] | None = None
    revoking: asyncio.Task[None] | None = None
    programs: asyncio.Task[None] | None = None
    worked: list[str] = []
    abilities: dict[str, Capabilities] = {}
    swept = probed = float("-inf")
    looked = work.asked_to_look(home)
    loop = asyncio.get_running_loop()
    try:
        while not (stop and stop.is_set()) and (state := work.state(home)) != "stopped":
            if loop.time() - swept >= _SWEEP_S:
                swept = loop.time()
                await sweep(home)
                if revoking is None or revoking.done():
                    revoking = asyncio.create_task(links.revoke(home))  # beside the rest too
            _take_from_the_dead(home)
            asked = work.asked_to_look(home)
            if asked != looked or loop.time() - probed >= _PROBE_S:
                looked, probed = asked, loop.time()
                abilities = await _probe(engines)
                suggestions.look_if_due(home, [n for n, a in abilities.items() if a.available])
            if state == "paused":
                pass  # what runs goes on, and nothing is begun
            elif stop is None:
                await halt.until_stopped(home, links.step(home, engines))
                await links.programs_go_on(home)
                state = halt.state(home)
            else:
                # Beside the rest: a service may take its time to answer.
                if calls is None or calls.done():
                    calls = asyncio.create_task(links.step(home, engines))
                if programs is None or programs.done():
                    programs = asyncio.create_task(links.programs_go_on(home))
            skip: set[str] = set()
            while state == "on" and len(active) < max_parallel:
                try:
                    claim = claim_next(home, abilities, worker, skip, max_parallel - len(active))
                except sqlite3.OperationalError:
                    _log.warning("the database is busy; looking again soon")
                    claim = None
                if claim is None:
                    break
                worked.append(claim.task.id)
                active.add(asyncio.create_task(_carry_on(home, engines, abilities, claim)))
            while state == "on" and len(looking) < _LOOKERS and (look := _claim_look(home)):
                looking.add(asyncio.create_task(watches.look(home, look)))
            for chat_id, owner in chat.due(home) if state == "on" else ():
                if len(answering) < _ANSWERS and chat_id not in answering:
                    job = asyncio.create_task(chat.answer(home, engines, owner, chat_id))
                    answering[chat_id] = job
            if stop is None and not active and not looking and not answering:
                break
            waiting = (
                active | looking | set(answering.values()) | ({stopping} if stopping else set())
            )
            done, _ = await asyncio.wait(
                waiting, timeout=_POLL_S, return_when=asyncio.FIRST_COMPLETED
            )
            answering = {c: job for c, job in answering.items() if job not in done}
            for finished in done - {stopping}:
                active.discard(finished)
                looking.discard(finished)
                if error := finished.exception():
                    # Its lease runs out, and the sweeper starts the task again.
                    _log.error("a run could not be stored", exc_info=error)
            if done - {stopping}:
                memory.give_back()
        if stop is None:
            if revoking and halt.state(home) != "stopped":
                await revoking
            await _tidy(home)
    finally:
        if stopping:
            stopping.cancel()
        beside = [job for job in (calls, revoking, programs) if job]
        busy = [*active, *looking, *answering.values(), *beside]
        for job in busy:
            job.cancel()
        await asyncio.gather(*busy, return_exceptions=True)
    return list(dict.fromkeys(worked))


def _claim_look(home: Home) -> watches.Looking | None:
    try:
        return watches.claim(home)
    except Exception:  # the look is due again soon, and other work must not wait for it
        _log.exception("could not start a look")
        return None


async def _probe(engines: Mapping[str, Engine]) -> dict[str, Capabilities]:
    async def one(name: str, engine: Engine) -> Capabilities:
        try:
            return await asyncio.to_thread(engine.probe)
        except Exception as error:
            return Capabilities(name=name, available=False, detail=str(error))

    found = await asyncio.gather(*(one(n, e) for n, e in engines.items()))
    return dict(zip(engines, found, strict=True))


# --- Sweeping -------------------------------------------------------------------------------------


async def sweep(home: Home) -> None:
    """Repair what dead workers left, end what has expired, and withdraw skills."""
    for step in (
        undo.recover,
        recover,
        chat.recover,
        unanswered.drop_all_old,
        skills.expire_due,
        saved.expire_due,
        _withdraw_skills,
        updates.daily,
        copies.sweep,
        pauses.tell_of_long_ones,
    ):
        try:
            step(home)
        except Exception:  # the next sweep tries again; due work must not wait for it
            _log.exception("the sweep failed at %s", step.__name__)
    try:
        await links.sweep(home)
    except Exception:
        _log.exception("could not tidy up after bots and connections")
    await _tidy(home)
    await _index(home)


async def _tidy(home: Home) -> None:
    try:
        await orchestrate.tidy(home)
    except Exception:
        _log.exception("could not clean up worktrees")
    try:
        await asyncio.to_thread(pictures.tidy, home)
    except Exception:
        _log.exception("could not remove old pictures")
    try:
        await asyncio.to_thread(forget.sweep, home)  # what a forget could not do yet
    except Exception:
        _log.exception("could not finish a forget")


async def _index(home: Home) -> None:
    """After an update there may be years of texts. A search waits for a few seconds only."""
    try:
        records = Records(home.db)
        owners = records.owners_behind()
    except Exception:
        _log.exception("could not index what was said")
        return
    for owner in owners:
        try:
            await asyncio.to_thread(records.catch_up, owner)
        except NotAnswered as error:
            _log.warning("%s", error)
        except Exception:
            _log.exception("could not index what one person's work said")


def _withdraw_skills(home: Home) -> None:
    """Take suspended skills out of other agents' folders. Repeats after a crash."""
    for digest in set(place.placed(home).values()):
        if skills.unusable(skills.show(home, digest)):
            place.withdraw(home, digest)


def recover(home: Home) -> None:
    now = clock.stamp()
    # No lease is that long. One from the future was made before the clock was set back.
    unreal = stamp(clock.now() + timedelta(seconds=2 * LEASE_S))
    _each(
        home,
        "t.status = 'running' AND (t.lease_until < ? OR t.lease_until > ?)",
        (now, unreal),
        _recover_lost,
    )
    # The database forbids the next two. If one is ever found, it is repaired and logged.
    _each(
        home,
        "t.status IN ('waiting_wake','waiting_on') AND w.status IS NOT 'pending'",
        (),
        _repair_wait,
    )
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE runs SET status = 'lost', ended_at = ? WHERE status = 'running'"
            " AND task_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM tasks t"
            " WHERE t.id = runs.task_id AND t.status = 'running' AND t.fence = runs.fence)",
            (now,),
        )
    _each(
        home,
        "t.status IN ('waiting_wake','waiting_on')"
        " AND json_extract(t.limits, '$.expires_at') IS NOT NULL",
        (),
        _expire,
    )


def _take_from_the_dead(home: Home) -> None:
    """As when a lease has run out, but at once, for a worker that has certainly ended. Each task
    changes hands in one transaction, so of two that see it only one takes it."""
    try:
        rows = home.db.read().execute(
            "SELECT DISTINCT lease_owner AS name FROM tasks WHERE status = 'running'"
        )
        for name in [r["name"] for r in rows if holder.is_dead(r["name"])]:
            _each(home, "t.status = 'running' AND t.lease_owner = ?", (name,), _recover_lost)
    except sqlite3.OperationalError:
        _log.warning("the database is busy; looking after lost tasks again soon")


def _each(
    home: Home,
    where: str,
    values: tuple[object, ...],
    repair: Callable[[sqlite3.Connection, Task], None],
) -> None:
    """Repair each task alone and as it is by then, so that one bad task cannot stop the rest."""
    rows = home.db.read().execute(
        f"SELECT t.id FROM tasks t LEFT JOIN wakes w ON w.id = t.next_wake_id WHERE {where}",  # noqa: S608
        values,
    )
    for row in rows.fetchall():
        try:
            with home.db.tx() as tx:
                for task in life.select(tx, f"t.id = ? AND {where}", (row["id"], *values)):
                    repair(tx, task)
        except Exception:
            _log.exception("could not repair task %s", row["id"])


def _repair_wait(tx: sqlite3.Connection, task: Task) -> None:
    _log.error("task %s waited without a wake", task.id)
    emit(tx, task.owner, "task.repaired", {"why": "no pending wake"}, task_id=task.id)
    life.wake(tx, task, "TheWorker repaired its schedule.", "retry")


def _expire(tx: sqlite3.Connection, task: Task) -> None:
    if _expired(task):
        life.close(tx, task, "expired", "Its end date passed.")


def _recover_lost(tx: sqlite3.Connection, task: Task) -> None:
    if _wait_as_before(tx, task):
        return
    tx.execute(
        "UPDATE runs SET status = 'lost', ended_at = ? WHERE task_id = ? AND status = 'running'",
        (clock.stamp(), task.id),
    )
    in_a_row = 0
    for run in tx.execute(
        "SELECT status FROM runs WHERE task_id = ? ORDER BY rowid DESC", (task.id,)
    ):
        if run["status"] != "lost":
            break
        in_a_row += 1
    emit(tx, task.owner, "run.lost", {"in_a_row": in_a_row}, task_id=task.id)
    now = clock.now()
    at = (
        now
        if in_a_row <= 1
        else clamp(back_off(in_a_row - 1, life.zone_of(tx, task.id), now), task.limits, now)
    )
    life.wait(tx, task, at=at, kind="retry", reason="The last run was cut off. Starting again.")


def _wait_as_before(tx: sqlite3.Connection, task: Task) -> bool:
    """If the worker died while the checks ran first, the task waits for what it waited for. It is
    tried again at once, and later if that happens again: the check itself may end the worker."""
    row = tx.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ? AND"
        " json_extract(data, '$.fence') = ? AND NOT EXISTS"
        " (SELECT 1 FROM runs WHERE task_id = ? AND fence = ?)",
        (task.id, _LOOKED, task.fence, task.id, task.fence),
    ).fetchone()
    if row is None:
        return False
    was = json.loads(row["data"])
    on = On(was["on"], was["text"]) if was["on"] else None
    (tried,) = tx.execute(
        "SELECT count(*) FROM events WHERE task_id = ? AND type = ? AND seq > coalesce((SELECT"
        " max(seq) FROM events WHERE task_id = ? AND type IN ('proof', 'run.started')), 0)",
        (task.id, _LOOKED, task.id),
    ).fetchone()
    at = clock.now() + (_AFTER_A_CRASH if tried > 1 else timedelta())
    life.wait(tx, task, at=at, kind=was["kind"], reason=was["reason"], on=on)
    return True


# --- Claiming -------------------------------------------------------------------------------------


def claim_next(
    home: Home,
    abilities: Mapping[str, Capabilities],
    worker: str,
    skip: set[str],
    slots: int = 1,
) -> Claim | None:
    """Handle due wakes until one needs a worker. `skip` collects tasks that must wait a little.
    `slots` is how many runs can start now, which then share the money that is left."""
    while True:
        with home.db.tx() as tx:
            due = [
                r["id"]
                for r in tx.execute(
                    "SELECT t.id FROM wakes w JOIN tasks t ON t.next_wake_id = w.id"
                    " WHERE w.status = 'pending' AND w.due_at <= ? AND NOT (w.kind = 'schedule'"
                    " AND EXISTS (SELECT 1 FROM watches x WHERE x.task_id = t.id))"
                    " ORDER BY w.due_at, w.rowid",
                    (clock.stamp(),),
                )
            ]
        task_id = next((t for t in due if t not in skip), None)
        if task_id is None:
            return None
        try:
            with home.db.tx() as tx:
                if halt.read(tx)[0] != "on":
                    return None  # said just now
                task = life.load(tx, task_id)
                if task.wake is None or task.wake.due_at > clock.now():
                    continue  # another process was quicker
                money = _allowance(tx, task, slots)
                if money == 0 or _folder_busy(tx, task):
                    skip.add(task_id)
                    continue
                claim = _fire(tx, home, abilities, worker, task, money)
        except Exception:
            # One broken task must not stop the others.
            _log.exception("could not start task %s", task_id)
            skip.add(task_id)
            continue
        if claim is not None:
            return claim


def _folder_busy(tx: sqlite3.Connection, task: Task) -> bool:
    if task.repeats or task.access == "read_only":
        return False
    writing = tx.execute(
        "SELECT workspace FROM tasks WHERE status = 'running' AND access <> 'read_only'"
    )
    return any(overlap(task.workspace, Path(r["workspace"])) for r in writing)


def _fire(
    tx: sqlite3.Connection,
    home: Home,
    abilities: Mapping[str, Capabilities],
    worker: str,
    task: Task,
    money: int | None,
) -> Claim | None:
    """The wake is due. Either take the task, or store why it waits on."""
    if task.wake is None:
        raise ValueError("this task has no wake")
    if _expired(task):
        life.close(tx, task, "expired", "Its end date passed.", fired=True)
        return None
    if links.left(tx, task):
        life.close(tx, task, "cancelled", links.GONE, fired=True)
        return None
    if task.repeats:
        if task.waiting_kind:
            schedules.held_due(tx, task)
        else:
            life.fire_schedule(tx, task)
        return None
    if task.engine == jobs.JOB and jobs.of(tx, task):  # never an engine, so never a model
        if jobs.blocked(tx, task):
            return None
        return _take(tx, worker, task, jobs.JOB, None, None)
    if _checks_may_do(tx, task):
        return _take(tx, worker, task, "", None, None, first=True)
    return _start(tx, home, abilities, worker, task, money)


def _checks_may_do(tx: sqlite3.Connection, task: Task) -> bool:
    """Whether to look first if the task is done by now, without an engine."""
    if task.wake is None or task.wake.kind not in _LOOK_KINDS or _checks_first(tx, task):
        return False
    if all(isinstance(c, PersonCheck) for c in task.contract.checks):
        return False
    if task.waiting_kind == "engine" and pauses.any_(tx):
        return False  # many may wait for one engine, and look again each time it is tried
    return tasks.last_run(tx, task.id) is not None


def _start(
    tx: sqlite3.Connection,
    home: Home,
    abilities: Mapping[str, Capabilities],
    worker: str,
    task: Task,
    money: int | None,
    held: Claim | None = None,
) -> Claim | None:
    """Start an engine, or store why the task waits on. `held` is the claim under which the checks
    ran first; then the task is running, and `task` still shows the wait it left."""
    if task.wake is None:
        raise ValueError("this task has no wake")
    fired = held is None
    if task.wake.kind == "check_back" and (on := _still_waiting(tx, task)):
        emit(tx, task.owner, "reminder", {"on": on.kind, "text": on.text}, task_id=task.id)
        life.wait_on(tx, task, on, fired=fired)
        return None
    if missing := life.needs(tx, task):
        if missing.kind == "person":
            missing = On("person", f"{missing.text} Run `worker cancel {_name(task)}`.")
        life.wait_on(tx, task, missing, fired=fired)
        return None
    if off := links.blocked(tx, task):
        life.wait_on(tx, task, off, fired=fired)
        return None
    picked = None
    checks_only = _checks_first(tx, task)
    # A saved script goes first. It costs nothing, so no limit of tokens or money holds it back.
    if not checks_only and held is None and (found := saved.next_piece(tx, home, task)):
        claim = _take(tx, worker, task, saved.ENGINE, None, 0)
        saved.note_start(tx, claim.task, claim.run_id or "", found)
        return claim
    if not checks_only:
        if stopped := _limit_reached(tx, task):
            life.wait_on(tx, task, stopped, fired=fired)
            return None
        if hold := caps.reached(tx, task):
            life.wait(
                tx,
                task,
                at=hold.until,
                kind="check_back",
                reason=task.wake.reason,
                on=hold.on,
                fired=fired,
            )
            return None
        chosen = _choose(tx, home, abilities, task)
        if isinstance(chosen, On):
            life.wait_on(tx, task, chosen, fired=fired)
            return None
        if isinstance(chosen, Pause):
            pauses.wait(tx, task, chosen, task.wake.reason, fired=fired)
            return None
        picked = chosen
        if task.access == "full" and (on := approvals.full_access(tx, task)):
            life.wait_on(tx, task, on, fired=fired)
            return None
        pauses.trying(tx, pauses.name_of(picked.engine, picked.model))
    if picked is None:
        return _take(tx, worker, task, "", None, money, held=held)
    ability = abilities.get(picked.engine)
    return _take(tx, worker, task, picked.engine, ability, money, held=held, picked=picked)


def _still_waiting(tx: sqlite3.Connection, task: Task) -> On | None:
    """What a check-back finds. A person or an approval is never waited out. A limit is looked at
    again, because a cap for a day ends with the day."""
    if task.waiting_kind is None or task.waiting_on is None:
        return None
    if task.waiting_kind == "approval":
        return approvals.open_request(tx, task.id)
    if task.waiting_kind == "subtasks" and life.open_subtasks(tx, task.id) == 0:
        return None
    if task.waiting_kind in ("event", "engine"):
        return None
    if task.waiting_kind == "budget":
        return _limit_reached(tx, task)
    if task.waiting_kind == "connection":
        return links.waits(tx, task)
    return On(task.waiting_kind, task.waiting_on)


def _checks_first(tx: sqlite3.Connection, task: Task) -> bool:
    """Something changed that may already make the task done, so an engine is not needed yet."""
    marks = ",".join("?" * len(_CHECKS_FIRST))
    row = tx.execute(
        f"SELECT type, seq, at FROM events WHERE task_id = ? AND type IN ({marks})"  # noqa: S608
        " AND seq > coalesce((SELECT max(seq) FROM events WHERE task_id = ? AND type = 'proof'), 0)"
        " ORDER BY seq DESC LIMIT 1",
        (task.id, *_CHECKS_FIRST, task.id),
    ).fetchone()
    if row is None:
        return False
    if row["type"] != tasks.RECHECK:
        return True
    # The person was asked to put something right. An answer hands it to the engine instead.
    answered = tx.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND type = 'message' AND seq > ?"
        " AND json_extract(data, '$.role') = 'person'",
        (task.id, row["seq"]),
    ).fetchone()
    return answered is None


def _choose(
    tx: sqlite3.Connection, home: Home, abilities: Mapping[str, Capabilities], task: Task
) -> Picked | On | Pause:
    """The engine and model to start now, or what has to be waited for."""
    local = task.owner == home.owner
    usable = [n for n, a in abilities.items() if a.available and (local or not a.local_only)]
    if task.engine != "auto" and task.engine not in usable:
        known = abilities.get(task.engine)
        why = (known.detail if known else "") or "it is not set up here"
        return On("event", f"Waiting for the engine {task.engine}: {why}")
    if not usable:
        return On("event", "Waiting for an engine: none can run here. See `worker doctor`.")

    def can(engine: str, model: str | None) -> bool:
        return engine in usable and pauses.holds(tx, pauses.name_of(engine, model)) is None

    if planned := choices.pick(tx, home, task, usable, can):
        return planned
    named = None if task.engine == "auto" else task.engine
    names = [named] if named else usable
    if task.wake is None or task.wake.kind != "manual":  # a person who wakes it wants a try
        held = {n: p for n in names if (p := pauses.holds(tx, pauses.name_of(n, task.model)))}
        if len(held) == len(names):
            return min(held.values(), key=lambda p: p.probe_at)
        names = [n for n in names if n not in held]
    choice = reward.choose(home, task.task_class, names, named=named, model=task.model)
    emit(
        tx,
        task.owner,
        "engine_chosen",
        {"engine": choice.engine, "why": choice.reason},
        task_id=task.id,
    )
    return Picked(choice.engine, task.model, models.known(home, choice.engine, task.model).name)


def _take(
    tx: sqlite3.Connection,
    worker: str,
    task: Task,
    engine: str,
    ability: Capabilities | None,
    money: int | None,
    *,
    first: bool = False,
    held: Claim | None = None,
    picked: Picked | None = None,
) -> Claim:
    """Take the lease and store the run. With `first`, only the checks run for now."""
    if task.wake is None:
        raise ValueError("this task has no wake")
    now = clock.now()
    run_id = new_id("run") if engine else None
    tx.execute(
        "UPDATE tasks SET status = 'running', waiting_kind = NULL, waiting_on = NULL,"
        " next_wake_id = NULL, lease_owner = ?, lease_until = ?, fence = fence + ?,"
        " attempts = attempts + ?, updated_at = ? WHERE id = ?",
        (
            worker,
            stamp(now + timedelta(seconds=LEASE_S)),
            int(held is None),
            int(bool(engine) and engine != saved.ENGINE),  # a script uses no attempt
            stamp(now),
            task.id,
        ),
    )
    if held is None:
        tx.execute(
            "UPDATE wakes SET status = 'fired', fired_at = ? WHERE id = ?",
            (stamp(now), task.wake.id),
        )
        tx.execute("DELETE FROM watches WHERE task_id = ?", (task.id,))  # the wait is over
    taken = life.load(tx, task.id)
    if first:
        data = {
            "fence": taken.fence,
            "kind": task.wake.kind,
            "reason": task.wake.reason,
            "on": task.waiting_kind,
            "text": task.waiting_on,
        }
        emit(tx, task.owner, _LOOKED, data, task_id=task.id)
    if run_id is not None:
        tx.execute(
            "INSERT INTO runs(id, task_id, fence, engine, engine_version, model, status,"
            " started_at) VALUES (?,?,?,?,?,?,'running',?)",
            (
                run_id,
                task.id,
                taken.fence,
                engine,
                ability.version if ability else None,
                picked.model if picked else None,
                stamp(now),
            ),
        )
        if picked is not None:
            tx.execute(
                "INSERT INTO run_models(run_id, asked, pick, choice_id) VALUES (?,?,?,?)",
                (run_id, picked.asked, picked.pick, picked.choice_id),
            )
        emit(
            tx,
            task.owner,
            "run.started",
            {
                "engine": engine,
                "attempt": taken.attempts,
                "reason": task.wake.reason,
                "max_microusd": money,
            },
            task_id=task.id,
            run_id=run_id,
        )
    last = tx.execute(
        "SELECT coalesce(max(rowid), 0) FROM messages WHERE task_id = ?", (task.id,)
    ).fetchone()[0]
    before = task if first else None
    left = _tokens_left(tx, task)
    was = task if engine == saved.ENGINE else None
    return Claim(
        taken, worker, run_id, engine, task.wake.reason, last, money, left, before, picked, was
    )


def _expired(task: Task) -> bool:
    return task.limits.expires_at is not None and task.limits.expires_at <= clock.now()


# --- Limits ---------------------------------------------------------------------------------------


def _name(task: Task) -> str:
    """The start of the id that the person can type after a command."""
    return task.id[:12]


def _limit_reached(tx: sqlite3.Connection, task: Task) -> On | None:
    if task.attempts >= task.limits.max_attempts:
        return On(
            "person",
            f"It tried {task.attempts} times and is not done. "
            f'Run `worker answer {_name(task)} "your advice"` to let it go on, '
            f"or `worker cancel {_name(task)}`.",
        )
    if task.no_progress >= task.limits.max_no_progress:
        return On(
            "person",
            f"Its last {task.no_progress} runs changed nothing. "
            f'Run `worker answer {_name(task)} "your advice"` to let it go on, '
            f"or `worker cancel {_name(task)}`.",
        )
    for spender in _budgets(tx, task):
        tokens, money, unmeasured, unpriced = _spent(tx, spender.id)
        limits = spender.limits
        whose = "" if spender.id == task.id else f" of {spender.title!r}"
        if limits.max_tokens is not None and unmeasured:
            return On(
                "budget",
                f"It is unknown how many tokens {unmeasured} run(s) used, so the token limit{whose}"
                " cannot be kept. Run `worker limits "
                f"{_name(spender)} --max-tokens none` to remove the limit and go on.",
            )
        if limits.max_tokens is not None and tokens >= limits.max_tokens:
            return On(
                "budget",
                f"The token limit{whose} is used up ({tokens} of {limits.max_tokens}). "
                f"Run `worker limits {_name(spender)} --max-tokens N` with a higher N, or none, "
                "to go on.",
            )
        if limits.max_microusd is None:
            continue
        if unpriced:
            return On(
                "budget",
                f"The cost of {unpriced} run(s) is unknown, so the money limit{whose} cannot be "
                f"kept. Run `worker limits {_name(spender)} --max-usd none` to remove the limit "
                "and go on.",
            )
        if money >= limits.max_microusd:
            return On(
                "budget",
                f"The money limit{whose} is used up (${money / 1e6:.2f} of "
                f"${limits.max_microusd / 1e6:.2f}). Run `worker limits {_name(spender)} "
                "--max-usd AMOUNT` with a higher amount, or none, to go on.",
            )
    return None


def _budgets(tx: sqlite3.Connection, task: Task) -> list[Task]:
    """The task and the tasks above it. A schedule's limits apply to each occurrence alone."""
    found = [task]
    while (above := found[-1].parent_id) is not None:
        parent = life.load(tx, above)
        if tx.execute(
            "SELECT 1 FROM wakes WHERE task_id = ? AND rule IS NOT NULL", (above,)
        ).fetchone():
            break
        found.append(parent)
    return found


class Spent(NamedTuple):
    tokens: int
    money: int
    unmeasured: int  # runs that used an unknown number of tokens
    unpriced: int  # runs of unknown cost


def _spent(tx: sqlite3.Connection, task_id: str) -> Spent:
    """What the ended runs of a task and its subtasks used. A run without tokens and without a cost
    was not measured, whatever its engine says."""
    row = tx.execute(
        f"{_TREE}, used AS (SELECT r.cost_microusd AS cost,"  # noqa: S608
        " coalesce(json_extract(r.usage, '$.input_tokens'), 0)"
        "   + coalesce(json_extract(r.usage, '$.output_tokens'), 0) AS tokens,"
        " coalesce(json_extract(r.usage, '$.known'), 1) AS known"
        " FROM runs r JOIN tree ON r.task_id = tree.id WHERE r.status <> 'running')"
        " SELECT coalesce(sum(tokens), 0), coalesce(sum(cost), 0),"
        " coalesce(sum(NOT known OR (tokens = 0 AND cost IS NULL)), 0),"
        " coalesce(sum(cost IS NULL), 0) FROM used",
        (task_id,),
    ).fetchone()
    tokens, money, unmeasured, unpriced = row
    # Its questions about other agents. One of unknown use is charged with the most that it may
    # use, so that it does not stop the task for good.
    for one in asks.used(tx, f"a.task_id IN ({_TREE} SELECT id FROM tree)", (task_id,)):  # noqa: S608
        if not one.working:
            tokens += one.charged[0]
            money += one.charged[1]
    return Spent(tokens, money, unmeasured, unpriced)


def _allowance(tx: sqlite3.Connection, task: Task, slots: int) -> int | None:
    """What a run of this task may cost: its part of what is left of each money limit above it.

    None means no limit, and 0 that other runs hold all that is left for now. When a limit is used
    up or cannot be kept, `_limit_reached` says so, not this.
    """
    parts = []
    for spender in _budgets(tx, task):
        limit = spender.limits.max_microusd
        if limit is None:
            continue
        left = limit - _spent(tx, spender.id).money
        held = tx.execute(
            f"{_TREE} SELECT sum(coalesce(json_extract(e.data, '$.max_microusd'), ?))"  # noqa: S608
            " FROM runs r JOIN tree ON r.task_id = tree.id JOIN events e ON e.task_id = r.task_id"
            " AND e.run_id = r.id AND e.type = 'run.started' WHERE r.status = 'running'",
            (spender.id, limit),
        ).fetchone()[0]
        if held is None and left <= 0:
            continue
        others = tx.execute(
            f"{_TREE} SELECT count(*) FROM tree JOIN tasks t ON t.id = tree.id"  # noqa: S608
            " JOIN wakes w ON w.id = t.next_wake_id"
            " WHERE t.status = 'waiting_wake' AND w.rule IS NULL AND w.due_at <= ? AND t.id <> ?",
            (spender.id, clock.stamp(), task.id),
        ).fetchone()[0]
        free = max(0, left - (held or 0))
        parts.append(max(min(free, 1), free // max(1, min(slots, 1 + others))))
    return min(parts) if parts else None


def _tokens_left(tx: sqlite3.Connection, task: Task) -> int | None:
    """What the token limits leave, less what runs at work have noted. They do not share it out as
    they do with money, so runs at the same time can pass a limit together."""
    left = []
    for spender in _budgets(tx, task):
        if (limit := spender.limits.max_tokens) is not None:
            noted = tx.execute(
                f"{_TREE} SELECT coalesce(sum(coalesce(json_extract(r.usage, '$.input_tokens'), 0)"  # noqa: S608
                " + coalesce(json_extract(r.usage, '$.output_tokens'), 0)), 0)"
                " FROM runs r JOIN tree ON r.task_id = tree.id WHERE r.status = 'running'",
                (spender.id,),
            ).fetchone()[0]
            left.append(max(1, limit - _spent(tx, spender.id).tokens - noted))
    return min(left) if left else None


def _purse(tx: sqlite3.Connection, task: Task) -> Purse:
    """Whether the limits of a task at work leave something for a question about another agent. What
    its own run costs is known when that has ended, so questions can pass a money limit by a little:
    three of them, at the most that one may cost. The questions alone cannot pass it."""
    below = f"a.task_id IN ({_TREE} SELECT id FROM tree)"  # noqa: S608
    crowded, left = caps.crowded(tx, task), caps.left(tx, task)
    for spender in _budgets(tx, task):
        limits, spent = spender.limits, _spent(tx, spender.id)
        held = asks.reserved(tx, below, (spender.id,))
        money = tokens = None
        if limits.max_microusd is not None and (money := limits.max_microusd - spent.money) <= 0:
            return Purse("The money limit is used up.")
        if limits.max_tokens is not None:
            if (tokens := limits.max_tokens - spent.tokens) <= 0:
                return Purse("The token limit is used up.")
            crowded = crowded or tokens <= held[0]
        left.append(caps.Left(tokens, money, held))
    if reached := caps.reached(tx, task):
        return Purse(reached.on.text)
    if (tokens_left := _tokens_left(tx, task)) is not None:
        if tokens_left <= 1:
            return Purse("The token limit is used up.")
        left.append(caps.Left(tokens_left, None, asks.reserved(tx, below, (task.id,))))
    return Purse(later=asks.CROWDED if crowded else None).within(left)


# --- Working --------------------------------------------------------------------------------------


def fenced(tx: sqlite3.Connection, claim: Claim) -> Task:
    """The task, if it is still this worker's. Every write of a worker starts here."""
    row = tx.execute(
        "SELECT 1 FROM tasks WHERE id = ? AND status = 'running' AND fence = ? AND lease_owner = ?",
        (claim.task.id, claim.task.fence, claim.worker),
    ).fetchone()
    if row is None:
        raise LeaseLost
    return life.load(tx, claim.task.id)


async def _carry_on(
    home: Home,
    engines: Mapping[str, Engine],
    abilities: Mapping[str, Capabilities],
    claim: Claim,
) -> None:
    following = await _carry(home, engines, abilities, claim)
    if following is not None:
        await _carry(home, engines, abilities, following)


async def _carry(
    home: Home,
    engines: Mapping[str, Engine],
    abilities: Mapping[str, Capabilities],
    claim: Claim,
) -> Claim | None:
    """Do the claimed work while holding the lease. Ends quietly if the task is taken away. Returns
    the claim to go on with, when the checks ran first and an engine is needed."""

    def guard(tx: sqlite3.Connection) -> None:
        fenced(tx, claim)

    recorder = Recorder(home, claim.task.owner, claim.run_id or "", guard, task_id=claim.task.id)
    work = asyncio.create_task(_attempt(home, engines, abilities, claim, recorder))
    hold = asyncio.create_task(_hold(home, claim, recorder))
    try:
        await asyncio.wait({work, hold}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
    except LeaseLost:
        pass
    except asyncio.CancelledError:
        await _stop(work)
        _give_back(home, claim)
        raise
    except Exception as error:
        _log.exception("task %s: the harness failed", claim.task.id)
        why = f"TheWorker failed: {str(error) or type(error).__name__}"
        with suppress(LeaseLost):
            if claim.before is not None:
                with home.db.tx() as tx:
                    _wait_as_before(tx, fenced(tx, claim))
                return None
            finish(home, claim, Finished(status="error", text="", error=why), None)
    finally:
        await _stop(work)
        await _stop(hold)
    return None


async def _stop[T](job: asyncio.Task[T]) -> None:
    job.cancel()
    await asyncio.gather(job, return_exceptions=True)


async def _hold(home: Home, claim: Claim, recorder: Recorder) -> None:
    """Returns when the task is no longer ours."""
    loop = asyncio.get_running_loop()
    renewed = loop.time()
    while True:
        await asyncio.sleep(_WATCH_S)
        try:
            recorder.flush()
            if loop.time() - renewed >= LEASE_S / 3:
                renew(home, claim)
                renewed = loop.time()
            else:
                fenced(home.db.read(), claim)
        except LeaseLost:
            return
        except sqlite3.OperationalError:
            _log.warning("task %s: the database is busy", claim.task.id)


def renew(home: Home, claim: Claim) -> Task:
    with home.db.tx() as tx:
        task = fenced(tx, claim)
        tx.execute(
            "UPDATE tasks SET lease_until = ? WHERE id = ?",
            (stamp(clock.now() + timedelta(seconds=LEASE_S)), claim.task.id),
        )
    return task


def _not_finished(
    conn: sqlite3.Connection, claim: Claim, proof: Proof, finished: Finished | None
) -> bool:
    """Whether a pass must not end the task. If the checks passed before the first run, as they do
    for a refactor, they cannot tell that the work is done. Then what else the run left counts: it
    broke, it asked for something or for more time, or the person wrote while it worked."""
    if hold.open_(conn, claim.task):
        return True  # what the task was to do has not happened yet
    if not contracts.passed_before(conn, proof.task_id, proof.contract_hash):
        return False
    if claim.before is not None:
        return True
    if finished is not None and (finished.status != "ok" or prompts.ending(finished.text)):
        return True
    task_id = claim.task.id
    asked = conn.execute(
        "SELECT 1 FROM events WHERE run_id = ? AND type IN (?, ?, 'proposal')",
        (claim.run_id, tasks.QUESTION, tasks.CANNOT),
    ).fetchone()
    return (
        asked is not None
        or _news(conn, claim) is not None
        or approvals.open_request(conn, task_id) is not None
        or life.open_subtasks(conn, task_id) > 0
        or links.waits(conn, claim.task) is not None
        or broker.fresh(conn, task_id)
    )


def _news(conn: sqlite3.Connection, claim: Claim) -> str | None:
    """Who wrote while the task was worked on. The person comes first."""
    row = conn.execute(
        "SELECT role FROM messages WHERE task_id = ? AND rowid > ? AND role IN"
        " ('person','harness') ORDER BY role = 'person' DESC LIMIT 1",
        (claim.task.id, claim.last_message),
    ).fetchone()
    return row["role"] if row else None


async def _attempt(
    home: Home,
    engines: Mapping[str, Engine],
    abilities: Mapping[str, Capabilities],
    claim: Claim,
    recorder: Recorder,
) -> Claim | None:
    task = claim.task
    if claim.run_id is not None and (saw := await watches.before_work(home, task)):
        with home.db.tx() as tx:
            fenced(tx, claim)
            emit(tx, task.owner, watches.SAW, saw, task_id=task.id, run_id=claim.run_id)
    if claim.engine == jobs.JOB and claim.run_id is not None:
        async with pictures.around(home, task.workspace, claim.run_id, task.owner, task=task.id):
            await jobs.run(home, claim)
        return None
    blocked = await orchestrate.prepare(home, task)
    if blocked is None and not task.workspace.is_dir():
        blocked = orchestrate.Blocked(f"The folder {task.workspace} does not exist any more.")
    if blocked is not None:
        # No engine started, so the cost is known: nothing.
        nothing = Finished(status="error", text="", error=blocked.text, cost_microusd=0)
        finish(home, claim, nothing, None, blocked)
        return None
    # Also around the checks, as they run what the engine wrote.
    pictured: AbstractAsyncContextManager[None] = nullcontext()
    if claim.run_id is not None and (task.access != "read_only"):
        pictured = pictures.around(home, task.workspace, claim.run_id, task.owner, task=task.id)
    async with pictured:
        if task.owner == home.owner:  # nobody else's checks can be commands
            await asyncio.to_thread(
                steering.remember_first, home, task.owner, task.id, task.workspace
            )
            await asyncio.to_thread(replays.note_start, home, task)
        finished = None
        if claim.run_id is not None:
            await contracts.look_before(home, task, _LOOK_S)
            if claim.engine == saved.ENGINE:
                return await _run_saved(home, abilities, claim)
            ability = abilities.get(claim.engine)
            tools = ability is not None and ability.tools
            told = claim
            if claim.picked is not None and (failed := claim.picked.failed_run):
                clean = await orchestrate.put_aside(home, task, failed)
                told = replace(claim, reason=f"{claim.reason}\n{choices.NOTE[clean]}")
            # Never the work of a script that passed.
            elif (
                script := saved.script_before(home.db.read(), task.id, claim.run_id)
            ) and script.put_aside:
                clean = await orchestrate.put_aside(home, task, script.run_id)
                told = replace(claim, reason=f"{claim.reason}\n{saved.PUT[clean]}")
            save = ""
            try:
                save = saved.offer(home, task, claim.run_id, tools)
            except Exception:  # the task is done all the same
                _log.exception("task %s: could not offer to save its work", task.id)
            request = _request(home, told, tools=tools, save=save)
            paused = pauses.find(home.db.read(), _engine_of(claim)) is not None

            def current(conn: sqlite3.Connection) -> Task:
                return fenced(conn, claim)

            def able() -> dict[str, Engine]:
                there = {name for name, found in abilities.items() if found.available}
                return {name: engine for name, engine in engines.items() if name in there}

            def pays(tx: sqlite3.Connection) -> Purse:
                return _purse(tx, fenced(tx, claim))

            # A placed copy that the engine loads is a use of the skill like any other.
            seen = placed_use.Watch(
                home,
                ToolContext(claim.run_id, task.owner, task.workspace, task.access, task_id=task.id),
            )
            async with (
                trials.offered(home, claim.run_id, current) if tools else nullcontext(),
                broker.offered(home, claim.run_id) if tools and task.bot_id else nullcontext(),
                answering.offered(home, claim.run_id, able, pays) if tools else nullcontext(),
            ):
                async for event in drive(engines[claim.engine], request):
                    if isinstance(event, Note) and event.kind == "usage":
                        _note_usage(home, claim, event)
                        continue
                    recorder.add(event)
                    seen.see(event)
                    if paused and isinstance(event, ToolStarted):
                        paused = False
                        _note_answer(home, claim)
                    if isinstance(event, Started):
                        _note_start(home, claim, event)
                    if isinstance(event, Note) and event.kind == "another_model":
                        _note_mixed(home, claim)
                    if isinstance(event, Finished):
                        finished = event
            recorder.flush()
        proof, blocked = await _prove_and_land(home, claim, finished)
    report = await asyncio.to_thread(_checked_words, home, claim, finished, proof)
    if (
        claim.before is not None
        and blocked is None
        and proof.verdict != "tampered"
        and (not proof.passed or _not_finished(home.db.read(), claim, proof, None))
    ):
        return _after_the_checks(home, abilities, claim, claim.before, proof)
    progress = await asyncio.to_thread(_progress, task, proof)
    finish(home, claim, finished, proof, blocked, progress, report)
    if claim.run_id is not None and finished is not None:
        _settle_saved(home, task, claim.run_id, finished)
    return None


def _settle_saved(home: Home, task: Task, run_id: str, finished: Finished) -> None:
    try:
        done = life.load(home.db.read(), task.id).status == "done"
        saved.settle(home, task, run_id, done, finished.status == "ok")
    except Exception:  # only saved work is at stake, and the run is stored
        _log.exception("task %s: could not keep what its run saved", task.id)


async def _run_saved(
    home: Home, abilities: Mapping[str, Capabilities], claim: Claim
) -> Claim | None:
    """The saved script as the engine. If the checks do not pass, the usual engine goes on in the
    same task, at once."""
    assert claim.run_id is not None  # noqa: S101
    assert claim.was is not None  # noqa: S101
    proof = None
    blind = saved.blind(home.db.read(), claim.task)
    if blind:  # nothing could judge it, so it is not run
        finished = Finished("error", "", Usage(), 0, exit_code=1)
    else:
        finished = await saved.run(home, claim.task, claim.run_id)
    # A script that ended badly did not do the job, whatever the checks would say. Nothing lands.
    if finished.status == "ok":
        proof, blocked = await _prove_and_land(home, claim, finished)
        progress = await asyncio.to_thread(_progress, claim.task, proof)
        if proof.passed or blocked or proof.verdict != "fail":
            finish(home, claim, finished, proof, blocked, progress)
            return None
    suspended: list[str] = []
    following = None
    with home.db.tx() as tx:
        task = fenced(tx, claim)
        _store_run(tx, claim, finished)
        if proof and proof.contract_hash == life.contract_hash(task.contract):
            suspended = reward.settle(tx, task, proof)
        if blind:
            saved.skipped(tx, home, task, claim.run_id)
        else:
            saved.ran(tx, home, task, claim.run_id, False, finished.text)
        if news := _news(tx, claim):
            if news == "person":
                tasks.new_round(tx, task.id)
            life.wake(tx, task, "There was a message while a saved script ran.")
        elif work.held(home) or (money := _allowance(tx, task, 1)) == 0:
            why = "was not run" if blind else "did not pass"
            life.wake(tx, task, f"The saved script {why}.", "retry")
        else:
            waited = replace(
                task,
                wake=claim.was.wake,
                waiting_kind=claim.was.waiting_kind,
                waiting_on=claim.was.waiting_on,
            )
            following = _start(tx, home, abilities, claim.worker, waited, money, claim)
        tasks.recall_skills(tx, suspended)
    if suspended:
        _withdraw_skills(home)
    return following


def _checked_words(
    home: Home, claim: Claim, finished: Finished | None, proof: Proof
) -> dict[str, Any] | None:
    """What the closing text says was done, against the log. It changes nothing of the task."""
    if finished is None or claim.run_id is None or not finished.text.strip():
        return None
    task = claim.task
    return claims.look(
        home,
        text=finished.text,
        run_id=claim.run_id,
        engine=claim.engine,
        folder=task.workspace,
        task_id=task.id,
        contract=task.contract,
        results=proof.results,
    )


def _after_the_checks(
    home: Home, abilities: Mapping[str, Capabilities], claim: Claim, before: Task, proof: Proof
) -> Claim | None:
    """The checks ran first and the task is not done. Go on with what its wake was for."""
    suspended: list[str] = []
    with home.db.tx() as tx:
        task = fenced(tx, claim)
        if proof.contract_hash != life.contract_hash(task.contract):
            life.wake(tx, task, "You changed what done means.")
            return None
        if proof.passed:
            contracts.store(tx, task.owner, proof)  # it says nothing about the last run
        else:
            suspended = reward.settle(tx, task, proof)
        following = None
        if news := _news(tx, claim):
            if news == "person":
                tasks.new_round(tx, task.id)
            life.wake(tx, task, "There was a message while its checks ran.")
        elif work.held(home) or (money := _allowance(tx, task, 1)) == 0:
            _wait_as_before(tx, task)
        else:
            was = replace(
                task,
                wake=before.wake,
                waiting_kind=before.waiting_kind,
                waiting_on=before.waiting_on,
            )
            following = _start(tx, home, abilities, claim.worker, was, money, claim)
        tasks.recall_skills(tx, suspended)
    if suspended:
        _withdraw_skills(home)
    return following


def _request(home: Home, claim: Claim, *, tools: bool, save: str = "") -> RunRequest:
    task = claim.task
    if claim.run_id is None:
        raise ValueError("this claim starts no engine")
    news: list[str] = []
    if task.bot_id is not None:
        with home.db.tx() as tx:
            news = broker.news(tx, task.id, claim.run_id)
    reason = claim.reason
    if failed := saved.note_for(home.db.read(), task.id, claim.run_id):
        reason = f"{reason}\n{failed}"
    arm = (claim.engine, claim.picked.model if claim.picked else None)
    system, prompt = prompts.build(
        home, task, reason=reason, tools=tools, news=news, save=save, arm=arm
    )
    tool_env: dict[str, str] = {}
    if tools and task.owner == home.owner:
        from ..mcp_server import tool_env as run_token  # slow to import, and only needed here

        tool_env = run_token(home, claim.run_id, workspace=task.workspace, access=task.access)
    return RunRequest(
        run_id=claim.run_id,
        prompt=prompt,
        cwd=task.workspace,
        access=task.access,
        model=claim.picked.model if claim.picked else None,
        system=system,
        max_turns=task.limits.max_turns,
        timeout_s=task.limits.run_timeout_s,
        max_microusd=claim.max_microusd,
        max_tokens=claim.max_tokens,
        allow_commands=()
        if task.access == "read_only"
        else tuple(tuple(c.argv) for c in task.contract.checks if isinstance(c, CommandCheck)),
        tool_env=tool_env,
        task_id=task.id,
        goal=task.goal,
    )


def _note_start(home: Home, claim: Claim, event: Started) -> None:
    with home.db.tx() as tx:
        fenced(tx, claim)
        tx.execute(
            "UPDATE runs SET engine_session = ?, model = coalesce(?, model) WHERE id = ?",
            (event.session_id, event.model, claim.run_id),
        )


def _note_mixed(home: Home, claim: Claim) -> None:
    """Nobody can say which of the two did the work, so the run is evidence for neither."""
    with home.db.tx() as tx:
        fenced(tx, claim)
        tx.execute("UPDATE run_models SET mixed = 1 WHERE run_id = ?", (claim.run_id,))


def _engine_of(claim: Claim) -> str:
    return pauses.name_of(claim.engine, claim.picked.model if claim.picked else None)


def _note_answer(home: Home, claim: Claim) -> None:
    """The others need not wait until this run ends to know that the engine answers."""
    with home.db.tx() as tx:
        fenced(tx, claim)
        pauses.answered(tx, claim.task.owner, _engine_of(claim), claim.task.id)


def _note_usage(home: Home, claim: Claim, event: Note) -> None:
    """Used so far. Stored at once, because a run that is cancelled or whose process dies never
    says how much it used. Then only the answer that was cut off is missing from the count."""
    with home.db.tx() as tx:
        fenced(tx, claim)
        tx.execute(
            "UPDATE runs SET usage = ? WHERE id = ?",
            (canonical(asdict(Usage(**event.data))), claim.run_id),
        )


async def _prove_and_land(
    home: Home, claim: Claim, finished: Finished | None
) -> tuple[Proof, orchestrate.Blocked | None]:
    task = claim.task
    run_id = claim.run_id or tasks.last_run(home.db.read(), task.id)
    if tasks.worktree_root(home, task) is None:
        return await contracts.prove(home, task, run_id), None
    for _ in range(_MAX_MOVES):
        commit = await orchestrate.bring_up_to_date(home, task)
        proof = await contracts.prove(home, task, run_id)
        if not proof.passed or _not_finished(home.db.read(), claim, proof, finished):
            return proof, None
        if isinstance(commit, orchestrate.Blocked):
            return proof, commit
        # The last look before something outside the database changes.
        if life.contract_hash(renew(home, claim).contract) != proof.contract_hash:
            return proof, None  # `finish` sees this too, and starts again with the new checks
        async with pictures.around(
            home, orchestrate.parent_folder(home, task), run_id or "", task.owner, task=task.id
        ):
            landed = await orchestrate.land(home, task, commit)
        if not isinstance(landed, orchestrate.Moved):
            return proof, landed
    return proof, orchestrate.Blocked(
        "The work is proven, but its parent keeps changing. Wake the task when that is quiet."
    )


_CHANGES_EVERY_TIME = re.compile(
    r"\d+(\.\d+)?\s*(ms|s|sec|seconds|minutes)\b|\d{1,2}:\d\d(:\d\d)?|0x[0-9a-f]+", re.IGNORECASE
)


def _progress(task: Task, proof: Proof) -> str:
    """The same twice means that a run changed neither the folder nor what the checks say."""
    said = [(r.kind, r.status, _CHANGES_EVERY_TIME.sub("", r.detail)) for r in proof.problems]
    return sha256(f"{fingerprint(task.workspace)}{said}".encode()).hexdigest()


def _give_back(home: Home, claim: Claim) -> None:
    """We are being stopped. The task did nothing wrong, so this attempt is not counted."""
    with suppress(LeaseLost), home.db.tx() as tx:
        task = fenced(tx, claim)
        if claim.before is not None and _wait_as_before(tx, task):
            return
        if claim.run_id is not None:
            tx.execute(
                "UPDATE runs SET status = 'cancelled', summary = ?, ended_at = ? WHERE id = ?",
                ("TheWorker was stopped.", clock.stamp(), claim.run_id),
            )
            if claim.engine != saved.ENGINE:
                tx.execute("UPDATE tasks SET attempts = attempts - 1 WHERE id = ?", (task.id,))
        life.wait(
            tx,
            task,
            at=clock.now(),
            kind="retry",
            reason="TheWorker was stopped. Starting again.",
        )


# --- Storing the outcome --------------------------------------------------------------------------


def finish(
    home: Home,
    claim: Claim,
    finished: Finished | None,
    proof: Proof | None,
    blocked: orchestrate.Blocked | None = None,
    progress: str | None = None,
    report: Mapping[str, Any] | None = None,
) -> None:
    """One transaction for everything a run leads to. Raises LeaseLost and stores nothing if the
    task is not this worker's any more."""
    with home.db.tx() as tx:
        task = fenced(tx, claim)
        if finished is not None and claim.run_id is not None:
            _store_run(tx, claim, finished)
            _note_provider(tx, claim, finished)
            if finished.status == "ok":
                broker.told(tx, claim.run_id)
        # Proven against checks that the person has replaced since: it says nothing now.
        outdated = proof is not None and proof.contract_hash != life.contract_hash(task.contract)
        suspended: list[str] = []
        if proof is not None and not outdated:
            suspended = reward.settle(tx, task, proof)
        if claim.picked is not None and claim.picked.pick == "first":
            choices.after_run(tx, home, claim.picked)
        if claim.engine == saved.ENGINE and claim.run_id is not None and finished is not None:
            passed = proof is not None and proof.passed and finished.status == "ok"
            saved.ran(tx, home, task, claim.run_id, passed, finished.text)
        if claim.run_id is not None and progress is not None:
            count = 0
            if progress == task.progress_hash:
                waits = (
                    (finished is not None and finished.stopped is not None)
                    or _used_nothing(finished)
                    or _really_waits(tx, claim, task, finished)
                    or broker.did_something(tx, claim.run_id)
                )
                count = task.no_progress + (not waits)
            tx.execute(
                "UPDATE tasks SET progress_hash = ?, no_progress = ? WHERE id = ?",
                (progress, count, task.id),
            )
            task = life.load(tx, task.id)
        ran = claim.run_id is not None and finished is not None and finished.stopped is None
        if ran and proof is not None and not outdated:
            schedules.note_asked(tx, task, claim.run_id or "", proof.passed)
        if report is not None and claim.run_id is not None:
            claims.store(tx, task.owner, report, run_id=claim.run_id, task_id=task.id)
        if outdated:
            life.wake(tx, task, "You changed what done means.")
        else:
            _next(tx, claim, task, finished, proof, blocked)
            _tell_of_words(tx, task, report)
        tasks.recall_skills(tx, suspended)
    if suspended:
        _withdraw_skills(home)


def _tell_of_words(tx: sqlite3.Connection, task: Task, report: Mapping[str, Any] | None) -> None:
    """Only for a task that finished, and only for what the log contradicts."""
    wrong = claims.contradicted(report)
    if not wrong or life.load(tx, task.id).status != "done":
        return
    more = f" and {len(wrong) - 1} more" if len(wrong) > 1 else ""
    text = (
        f"{task.title!r} is done, but its report says something that the log contradicts"
        f" ({wrong[0]['why']}{more}). `worker show {_name(task)}`"
    )
    said = "\n".join(claim["said"] for claim in wrong[:3])
    notices.tell(tx, task.owner, "claim", text, task.id, theirs=said)


def _store_run(tx: sqlite3.Connection, claim: Claim, finished: Finished) -> None:
    if claim.run_id is None:
        raise ValueError("this claim started no engine")
    row = tx.execute("SELECT usage FROM runs WHERE id = ?", (claim.run_id,)).fetchone()
    noted = Usage(**json.loads(row["usage"]))
    # A run that broke or took too long may end without the count it had given before.
    used = max(finished.usage, noted, key=lambda u: u.input_tokens + u.output_tokens)
    if not used.input_tokens + used.output_tokens and finished.cost_microusd is None:
        used = replace(used, known=False)  # said here, because a search below would hide it
    finished = with_searches(tx, claim.run_id, replace(finished, usage=used))
    why = plain_error(finished.status, finished.stopped, finished.error)
    summary = "\n".join(part for part in (why, finished.text.strip()) if part)
    tx.execute(
        "UPDATE runs SET status = ?, exit_code = ?, summary = ?, usage = ?, cost_microusd = ?,"
        " ended_at = ?, peak_mb = ? WHERE id = ?",
        (
            finished.status,
            finished.exit_code,
            summary[:4000].encode("utf-8", "replace").decode(),
            canonical(asdict(finished.usage)),
            finished.cost_microusd,
            clock.stamp(),
            finished.peak_mb,
            claim.run_id,
        ),
    )
    if finished.over_memory:
        data = {"in_a_row": _over_memory(tx, claim) + 1, "peak_mb": finished.peak_mb}
        emit(tx, claim.task.owner, _MEMORY, data, task_id=claim.task.id, run_id=claim.run_id)
    if ask := prompts.ending(finished.text):
        emit(tx, claim.task.owner, ask[0], ask[1], task_id=claim.task.id, run_id=claim.run_id)


def _over_memory(tx: sqlite3.Connection, claim: Claim, *, this: bool = False) -> int:
    """How many runs in a row ended for their memory, up to the one before or up to this one."""
    row = tx.execute(
        "SELECT (SELECT json_extract(e.data, '$.in_a_row') FROM events e WHERE e.run_id = r.id"
        " AND e.task_id = r.task_id AND e.type = ?) FROM runs r"
        " WHERE r.task_id = ? AND (? OR r.id <> ?) ORDER BY r.rowid DESC LIMIT 1",
        (_MEMORY, claim.task.id, this, claim.run_id),
    ).fetchone()
    return int(row[0] or 0) if row else 0


def _note_provider(tx: sqlite3.Connection, claim: Claim, finished: Finished) -> None:
    """What the end of a run says about its engine: it was refused, or it answered."""
    task, run_id = claim.task, claim.run_id or ""
    if finished.stopped is not None:
        pauses.refused(tx, task.owner, _engine_of(claim), finished, task.id)
        if pauses.got_nothing(tx, run_id, finished):
            tx.execute("UPDATE tasks SET attempts = attempts - 1 WHERE id = ?", (task.id,))
    elif claim.engine != saved.ENGINE and (finished.status == "ok" or finished.usage.output_tokens):
        pauses.answered(tx, task.owner, _engine_of(claim), task.id)


def _next(
    tx: sqlite3.Connection,
    claim: Claim,
    task: Task,
    finished: Finished | None,
    proof: Proof | None,
    blocked: orchestrate.Blocked | None,
) -> None:
    """The one place that decides what follows a run."""
    broke = finished is not None and finished.status != "ok"
    if (
        proof is not None
        and proof.passed
        and blocked is None
        and not _not_finished(tx, claim, proof, finished)
    ):
        why = "Its checks passed."
        if contracts.passed_before(tx, task.id, proof.contract_hash):
            why += " They passed already before the first run, so they do not show that the work"
            why += " was done."
        life.close(tx, task, "done", why, proof_id=proof.id)
        return
    if _expired(task):
        life.close(tx, task, "expired", "Its end date passed.")
        return
    problem = None
    if blocked:
        problem = f"{blocked.text} When that is done, run `worker wake {_name(task)}`."
    if proof is not None and proof.verdict == "tampered":
        problem = (
            f"{proof.results[-1].detail}. To accept the change, run `worker accept "
            f"{_name(task)}`. Or restore the files and run `worker wake {_name(task)}`."
        )
    if problem is not None:
        emit(tx, task.owner, tasks.RECHECK, {"why": problem}, task_id=task.id)
        life.wait_on(tx, task, On("person", problem))
        return
    if news := _news(tx, claim):
        if news == "person":
            tasks.new_round(tx, task.id)
        life.wake(tx, task, "There was a message while it worked.")
        return
    if broker.fresh(tx, task.id):
        life.wake(tx, task, "A call that waited has ended.")
        return
    wanted = _engine_wants(tx, claim, task)
    # What it asked is on record. The call is what the work waits for, and its end wakes the task.
    if on := links.waits(tx, task) or wanted:
        life.wait_on(tx, task, on)
        return
    if on := approvals.open_request(tx, task.id):
        life.wait_on(tx, task, on)
        return
    if allowed := hold.after_run(tx, task, claim.run_id):
        command, missed = allowed
        if stopped := _limit_reached(tx, task) or (
            On(
                "person",
                f"You allowed this command, but the run did not run it: {command}. Answer to let"
                " it try again, or cancel the task.",
            )
            if missed
            else None
        ):
            emit(tx, task.owner, tasks.RECHECK, {"why": stopped.text}, task_id=task.id)
            life.wait_on(tx, task, stopped)
        else:
            life.wake(tx, task, f"The person approved: run_command, once, exactly: {command}.")
        return
    if life.open_subtasks(tx, task.id):
        life.wait_on(tx, task, On("subtasks", "Waiting for its subtasks."))
        return
    if proof is not None and proof.verdict == "needs_person" and not broke:
        questions = [r.detail for r in proof.results if r.status == "needs_person"]
        life.wait_on(tx, task, On("person", " ".join(questions)))
        return
    if claim.run_id is None and proof is not None:
        life.wake(tx, task, "The checks do not pass yet.")
        return
    if stopped := _limit_reached(tx, task):
        life.wait_on(tx, task, stopped)
        return
    if finished is not None and finished.stopped is not None:
        pause = pauses.find(tx, _engine_of(claim))
        if pause is None or task.engine == "auto":  # another engine may do it at once
            life.wake(tx, task, claim.reason)
        else:
            pauses.wait(tx, task, pause, claim.reason)
        return
    if finished is not None and finished.over_memory:
        if _over_memory(tx, claim, this=True) > 1:
            life.wait_on(tx, task, On("person", _TOO_BIG.format(_name(task))))
        else:
            life.wake(tx, task, f"The engine did not finish: {finished.error}", "retry")
        return
    planned = _plan(tx, claim, task, clock.now())
    # A run that broke or asked to go on later has not said that there is nothing to write.
    plain = not broke and planned.kind == "retry"
    if plain and proof is not None and schedules.nothing_new_to_write(tx, task, proof):
        return
    reason = planned.reason
    if broke and planned.kind == "retry" and finished is not None:
        told = plain_error(finished.status, finished.stopped, finished.error)
        reason = f"The engine did not finish: {told or finished.status}"
    first = claim.picked is not None and claim.picked.pick == "first"
    at = clock.now() if first and planned.kind == "retry" and not broke else planned.at
    life.wait(tx, task, at=at, kind=planned.kind, reason=reason)
    if planned.kind == "proposed":
        watches.follow(tx, task, claim.run_id, planned.at)


def _engine_wants(tx: sqlite3.Connection, claim: Claim, task: Task) -> On | None:
    row = tx.execute(
        "SELECT type, json_extract(data, '$.text') AS text FROM events WHERE run_id = ?"
        " AND task_id = ? AND type IN (?, ?) ORDER BY seq DESC LIMIT 1",
        (claim.run_id, task.id, tasks.QUESTION, tasks.CANNOT),
    ).fetchone()
    if row is None:
        return None
    text = row["text"] if row["type"] == tasks.QUESTION else f"It says it cannot: {row['text']}"
    life.say(tx, task.owner, "agent", text, task_id=task.id)
    return On("person", text)


def _used_nothing(finished: Finished | None) -> bool:
    """Refused before any model call. The engine says so with a cost of 0 and a known count."""
    return (
        finished is not None
        and finished.status != "ok"
        and finished.cost_microusd == 0
        and finished.usage == Usage()
    )


def _really_waits(
    tx: sqlite3.Connection, claim: Claim, task: Task, finished: Finished | None
) -> bool:
    if finished is None or finished.status != "ok":
        return False
    now = clock.now()
    planned = _plan(tx, claim, task, now)
    return planned.kind == "proposed" and planned.at >= now + _REAL_WAIT


def _plan(tx: sqlite3.Connection, claim: Claim, task: Task, now: datetime) -> Planned:
    row = tx.execute(
        "SELECT data FROM events WHERE run_id = ? AND task_id = ? AND type = 'proposal'"
        " ORDER BY seq DESC LIMIT 1",
        (claim.run_id, task.id),
    ).fetchone()
    proposal = parse_proposal(json.loads(row["data"])) if row else None
    return next_time(proposal, task.attempts, task.limits, life.zone_of(tx, task.id), now)
