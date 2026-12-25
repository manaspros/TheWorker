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

A money limit cannot be kept if a run's cost is unknown. Unknown is not zero: after such a run the
task waits for the person, until they remove the money limit. Tokens and money spent by subtasks
count against their parents too.

One writing task at a time works in a folder. Others with the same folder wait their turn.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import uuid
from collections.abc import Callable, Mapping
from contextlib import nullcontext, suppress
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from hashlib import sha256

from ..home import Home
from ..skills import place
from ..skills import registry as skills
from ..store.db import canonical, new_id, stamp
from ..store.events import emit
from ..types import Capabilities, CommandCheck, Engine, Finished, RunRequest, Started
from . import (
    approvals,
    chat,
    clock,
    contracts,
    life,
    orchestrate,
    prompts,
    reward,
    tasks,
    trials,
)
from .contracts import Proof
from .life import On, Task
from .schedule import Planned, back_off, clamp, next_time, parse_proposal
from .stream import Recorder, drive
from .workspace import fingerprint

LEASE_S = 90.0
_WATCH_S = 0.5  # how often a worker stores new events and looks whether the task is still its own
_POLL_S = 1.0  # how often new due work is looked for
_SWEEP_S = 30.0
_PROBE_S = 300.0
_MAX_MOVES = 5
_CHECKS_FIRST = (
    contracts.CONFIRMED,
    tasks.CONTRACT_SET,
    "subtasks_closed",
    tasks.RECHECK,
)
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


async def tick(home: Home, engines: Mapping[str, Engine], max_parallel: int = 2) -> list[str]:
    """Work until nothing is due. Returns the ids of the tasks it worked on, in order."""
    return await _work(home, engines, max_parallel, None)


async def serve(
    home: Home, engines: Mapping[str, Engine], stop: asyncio.Event, max_parallel: int = 2
) -> None:
    """Like `tick`, until `stop` is set. Work that is stopped half way continues next time."""
    await _work(home, engines, max_parallel, stop)


async def _work(
    home: Home, engines: Mapping[str, Engine], max_parallel: int, stop: asyncio.Event | None
) -> list[str]:
    worker = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    active: set[asyncio.Task[None]] = set()
    stopping = asyncio.create_task(stop.wait()) if stop else None
    worked: list[str] = []
    abilities: dict[str, Capabilities] = {}
    swept = probed = float("-inf")
    loop = asyncio.get_running_loop()
    try:
        while not (stop and stop.is_set()):
            if loop.time() - swept >= _SWEEP_S:
                swept = loop.time()
                await sweep(home)
            if loop.time() - probed >= _PROBE_S:
                probed = loop.time()
                abilities = await _probe(engines)
            skip: set[str] = set()
            while len(active) < max_parallel:
                try:
                    claim = claim_next(home, abilities, worker, skip)
                except sqlite3.OperationalError:
                    _log.warning("the database is busy; looking again soon")
                    claim = None
                if claim is None:
                    break
                worked.append(claim.task.id)
                active.add(asyncio.create_task(_carry(home, engines, abilities, claim)))
            if stop is None and not active:
                break
            waiting = active | ({stopping} if stopping else set())
            done, _ = await asyncio.wait(
                waiting, timeout=_POLL_S, return_when=asyncio.FIRST_COMPLETED
            )
            for finished in done & active:
                active.discard(finished)
                if error := finished.exception():
                    # Its lease runs out, and the sweeper starts the task again.
                    _log.error("a run could not be stored", exc_info=error)
        if stop is None:
            await _tidy(home)
    finally:
        if stopping:
            stopping.cancel()
        for job in active:
            job.cancel()
        await asyncio.gather(*active, return_exceptions=True)
    return list(dict.fromkeys(worked))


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
    for step in (recover, chat.recover, skills.expire_due, _withdraw_skills):
        try:
            step(home)
        except Exception:  # the next sweep tries again; due work must not wait for it
            _log.exception("the sweep failed at %s", step.__name__)
    await _tidy(home)


async def _tidy(home: Home) -> None:
    try:
        await orchestrate.tidy(home)
    except Exception:
        _log.exception("could not clean up worktrees")


def _withdraw_skills(home: Home) -> None:
    """Take suspended skills out of other agents' folders. Repeats after a crash."""
    for digest in set(place.placed(home).values()):
        if skills.unusable(skills.show(home, digest)):
            place.withdraw(home, digest)


def recover(home: Home) -> None:
    now = clock.stamp()
    _each(home, "t.status = 'running' AND t.lease_until < ?", (now,), _recover_lost)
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
    life.wake(tx, task, "The harness repaired its schedule.", "retry")


def _expire(tx: sqlite3.Connection, task: Task) -> None:
    if _expired(task):
        life.close(tx, task, "expired", "Its end date passed.")


def _recover_lost(tx: sqlite3.Connection, task: Task) -> None:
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


# --- Claiming -------------------------------------------------------------------------------------


def claim_next(
    home: Home, abilities: Mapping[str, Capabilities], worker: str, skip: set[str]
) -> Claim | None:
    """Handle due wakes until one needs a worker. `skip` collects tasks that must wait a little."""
    while True:
        with home.db.tx() as tx:
            due = [
                r["id"]
                for r in tx.execute(
                    "SELECT t.id FROM wakes w JOIN tasks t ON t.next_wake_id = w.id"
                    " WHERE w.status = 'pending' AND w.due_at <= ? ORDER BY w.due_at, w.rowid",
                    (clock.stamp(),),
                )
            ]
        task_id = next((t for t in due if t not in skip), None)
        if task_id is None:
            return None
        try:
            with home.db.tx() as tx:
                task = life.load(tx, task_id)
                if task.wake is None or task.wake.due_at > clock.now():
                    continue  # another process was quicker
                if _folder_busy(tx, task):
                    skip.add(task_id)
                    continue
                claim = _fire(tx, home, abilities, worker, task)
        except Exception:
            # One broken task must not stop the others.
            _log.exception("could not start task %s", task_id)
            skip.add(task_id)
            continue
        if claim is not None:
            return claim


def _folder_busy(tx: sqlite3.Connection, task: Task) -> bool:
    return (
        not task.repeats
        and task.access != "read_only"
        and tx.execute(
            "SELECT 1 FROM tasks WHERE status = 'running' AND access <> 'read_only'"
            " AND workspace = ?",
            (str(task.workspace),),
        ).fetchone()
        is not None
    )


def _fire(
    tx: sqlite3.Connection,
    home: Home,
    abilities: Mapping[str, Capabilities],
    worker: str,
    task: Task,
) -> Claim | None:
    """The wake is due. Either take the task, or store why it waits on."""
    if task.wake is None:
        raise ValueError("this task has no wake")
    if _expired(task):
        life.close(tx, task, "expired", "Its end date passed.", fired=True)
        return None
    if task.repeats:
        life.fire_schedule(tx, task)
        return None
    if task.wake.kind == "check_back" and (on := _still_waiting(tx, task)):
        emit(tx, task.owner, "reminder", {"on": on.kind, "text": on.text}, task_id=task.id)
        life.wait_on(tx, task, on, fired=True)
        return None
    if missing := life.needs(tx, task):
        life.wait_on(tx, task, missing, fired=True)
        return None
    engine = ""
    checks_only = _checks_first(tx, task)
    if not checks_only:
        if stopped := _limit_reached(tx, task):
            life.wait_on(tx, task, stopped, fired=True)
            return None
        chosen = _choose(tx, home, abilities, task)
        if isinstance(chosen, On):
            life.wait_on(tx, task, chosen, fired=True)
            return None
        engine = chosen
        if task.access == "full" and (on := approvals.full_access(tx, task)):
            life.wait_on(tx, task, on, fired=True)
            return None
    return _take(tx, worker, task, engine, abilities.get(engine))


def _still_waiting(tx: sqlite3.Connection, task: Task) -> On | None:
    """What a check-back finds. A person, an approval or a limit is never waited out."""
    if task.waiting_kind is None or task.waiting_on is None:
        return None
    if task.waiting_kind == "approval":
        return approvals.open_request(tx, task.id)
    if task.waiting_kind == "subtasks" and life.open_subtasks(tx, task.id) == 0:
        return None
    if task.waiting_kind == "event":
        return None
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
) -> str | On:
    local = task.owner == home.owner
    usable = [n for n, a in abilities.items() if a.available and (local or not a.local_only)]
    if task.engine != "auto" and task.engine not in usable:
        known = abilities.get(task.engine)
        why = (known.detail if known else "") or "it is not set up here"
        return On("event", f"Waiting for the engine {task.engine}: {why}")
    if not usable:
        return On("event", "Waiting for an engine: none can run here. See `worker doctor`.")
    named = None if task.engine == "auto" else task.engine
    choice = reward.choose(home, task.task_class, usable, named=named)
    emit(
        tx,
        task.owner,
        "engine_chosen",
        {"engine": choice.engine, "why": choice.reason},
        task_id=task.id,
    )
    return choice.engine


def _take(
    tx: sqlite3.Connection, worker: str, task: Task, engine: str, ability: Capabilities | None
) -> Claim:
    if task.wake is None:
        raise ValueError("this task has no wake")
    now = clock.now()
    run_id = new_id("run") if engine else None
    tx.execute(
        "UPDATE tasks SET status = 'running', waiting_kind = NULL, waiting_on = NULL,"
        " next_wake_id = NULL, lease_owner = ?, lease_until = ?, fence = fence + 1,"
        " attempts = attempts + ?, updated_at = ? WHERE id = ?",
        (worker, stamp(now + timedelta(seconds=LEASE_S)), int(bool(engine)), stamp(now), task.id),
    )
    tx.execute(
        "UPDATE wakes SET status = 'fired', fired_at = ? WHERE id = ?", (stamp(now), task.wake.id)
    )
    taken = life.load(tx, task.id)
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
                task.model,
                stamp(now),
            ),
        )
        emit(
            tx,
            task.owner,
            "run.started",
            {"engine": engine, "attempt": taken.attempts, "reason": task.wake.reason},
            task_id=task.id,
            run_id=run_id,
        )
    last = tx.execute(
        "SELECT coalesce(max(rowid), 0) FROM messages WHERE task_id = ?", (task.id,)
    ).fetchone()[0]
    return Claim(taken, worker, run_id, engine, task.wake.reason, last)


def _expired(task: Task) -> bool:
    return task.limits.expires_at is not None and task.limits.expires_at <= clock.now()


# --- Limits ---------------------------------------------------------------------------------------


def _limit_reached(tx: sqlite3.Connection, task: Task) -> On | None:
    if task.attempts >= task.limits.max_attempts:
        return On(
            "person",
            f"It tried {task.attempts} times and is not done. "
            "Answer with advice to let it go on, or cancel it.",
        )
    if task.no_progress >= task.limits.max_no_progress:
        return On(
            "person",
            f"Its last {task.no_progress} runs changed nothing. "
            "Answer with advice to let it go on, or cancel it.",
        )
    for spender in _budgets(tx, task):
        tokens, money, unknown = _spent(tx, spender.id)
        limits = spender.limits
        whose = "" if spender.id == task.id else f" of {spender.title!r}"
        if limits.max_tokens is not None and tokens >= limits.max_tokens:
            return On(
                "budget",
                f"The token limit{whose} is used up ({tokens} of {limits.max_tokens}). "
                "Raise it to go on.",
            )
        if limits.max_microusd is None:
            continue
        if unknown:
            return On(
                "budget",
                f"The cost of {unknown} run(s) is unknown, so the money limit{whose} cannot be "
                "kept. Remove the money limit to go on, or use a token limit instead.",
            )
        if money >= limits.max_microusd:
            return On(
                "budget",
                f"The money limit{whose} is used up (${money / 1e6:.2f} of "
                f"${limits.max_microusd / 1e6:.2f}). Raise it to go on.",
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


def _spent(tx: sqlite3.Connection, task_id: str) -> tuple[int, int, int]:
    """Tokens, known money and the number of runs of unknown cost, with all subtasks."""
    row = tx.execute(
        "WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL"
        " SELECT t.id FROM tasks t JOIN tree ON t.parent_id = tree.id)"
        " SELECT coalesce(sum(coalesce(json_extract(r.usage, '$.input_tokens'), 0)"
        "   + coalesce(json_extract(r.usage, '$.output_tokens'), 0)), 0) AS tokens,"
        " coalesce(sum(r.cost_microusd), 0) AS money,"
        " coalesce(sum(r.cost_microusd IS NULL), 0) AS unknown"
        " FROM runs r JOIN tree ON r.task_id = tree.id WHERE r.status <> 'running'",
        (task_id,),
    ).fetchone()
    return row["tokens"], row["money"], row["unknown"]


def _money_left(tx: sqlite3.Connection, task: Task) -> int | None:
    left = [
        b.limits.max_microusd - _spent(tx, b.id)[1]
        for b in _budgets(tx, task)
        if b.limits.max_microusd is not None
    ]
    return max(0, min(left)) if left else None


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


async def _carry(
    home: Home,
    engines: Mapping[str, Engine],
    abilities: Mapping[str, Capabilities],
    claim: Claim,
) -> None:
    """Do the claimed work while holding the lease. Ends quietly if the task is taken away."""

    def guard(tx: sqlite3.Connection) -> None:
        fenced(tx, claim)

    recorder = Recorder(home, claim.task.owner, claim.run_id or "", guard, task_id=claim.task.id)
    work = asyncio.create_task(_attempt(home, engines, abilities, claim, recorder))
    hold = asyncio.create_task(_hold(home, claim, recorder))
    try:
        await asyncio.wait({work, hold}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            work.result()
    except LeaseLost:
        pass
    except asyncio.CancelledError:
        await _stop(work)
        _give_back(home, claim)
        raise
    except Exception as error:
        _log.exception("task %s: the harness failed", claim.task.id)
        why = f"The harness failed: {str(error) or type(error).__name__}"
        with suppress(LeaseLost):
            finish(home, claim, Finished(status="error", text="", error=why), None)
    finally:
        await _stop(work)
        await _stop(hold)


async def _stop(job: asyncio.Task[None]) -> None:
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


def renew(home: Home, claim: Claim) -> None:
    with home.db.tx() as tx:
        fenced(tx, claim)
        tx.execute(
            "UPDATE tasks SET lease_until = ? WHERE id = ?",
            (stamp(clock.now() + timedelta(seconds=LEASE_S)), claim.task.id),
        )


async def _attempt(
    home: Home,
    engines: Mapping[str, Engine],
    abilities: Mapping[str, Capabilities],
    claim: Claim,
    recorder: Recorder,
) -> None:
    task = claim.task
    blocked = await orchestrate.prepare(home, task)
    if blocked is None and not task.workspace.is_dir():
        blocked = orchestrate.Blocked(f"The folder {task.workspace} does not exist any more.")
    if blocked is not None:
        finish(home, claim, Finished(status="error", text="", error=blocked.text), None, blocked)
        return
    finished = None
    if claim.run_id is not None:
        ability = abilities.get(claim.engine)
        tools = ability is not None and ability.tools
        request = _request(home, claim, tools=tools)

        def current(conn: sqlite3.Connection) -> Task:
            return fenced(conn, claim)

        async with trials.offered(home, claim.run_id, current) if tools else nullcontext():
            async for event in drive(engines[claim.engine], request):
                recorder.add(event)
                if isinstance(event, Started):
                    _note_start(home, claim, event)
                if isinstance(event, Finished):
                    finished = event
        recorder.flush()
    proof, blocked = await _prove_and_land(home, claim)
    progress = await asyncio.to_thread(_progress, task, proof)
    finish(home, claim, finished, proof, blocked, progress)


def _request(home: Home, claim: Claim, *, tools: bool) -> RunRequest:
    task = claim.task
    if claim.run_id is None:
        raise ValueError("this claim starts no engine")
    system, prompt = prompts.build(home, task, reason=claim.reason, tools=tools)
    tool_env: dict[str, str] = {}
    if tools and task.owner == home.owner:
        from ..mcp_server import tool_env as run_token  # slow to import, and only needed here

        tool_env = run_token(home, claim.run_id, workspace=task.workspace, access=task.access)
    with home.db.tx() as tx:
        money = _money_left(tx, fenced(tx, claim))
    return RunRequest(
        run_id=claim.run_id,
        prompt=prompt,
        cwd=task.workspace,
        access=task.access,
        model=task.model,
        system=system,
        max_turns=task.limits.max_turns,
        timeout_s=task.limits.run_timeout_s,
        max_microusd=money,
        allow_commands=()
        if task.access == "read_only"
        else tuple(tuple(c.argv) for c in task.contract.checks if isinstance(c, CommandCheck)),
        tool_env=tool_env,
    )


def _note_start(home: Home, claim: Claim, event: Started) -> None:
    with home.db.tx() as tx:
        fenced(tx, claim)
        tx.execute(
            "UPDATE runs SET engine_session = ?, model = coalesce(?, model) WHERE id = ?",
            (event.session_id, event.model, claim.run_id),
        )


async def _prove_and_land(home: Home, claim: Claim) -> tuple[Proof, orchestrate.Blocked | None]:
    task = claim.task
    run_id = claim.run_id or tasks.last_run(home.db.read(), task.id)
    if tasks.worktree_root(home, task) is None:
        return await contracts.prove(home, task, run_id), None
    for _ in range(_MAX_MOVES):
        commit = await orchestrate.bring_up_to_date(home, task)
        proof = await contracts.prove(home, task, run_id)
        if not proof.passed:
            return proof, None
        if isinstance(commit, orchestrate.Blocked):
            return proof, commit
        renew(home, claim)  # the last look before something outside the database changes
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
        if claim.run_id is not None:
            tx.execute(
                "UPDATE runs SET status = 'cancelled', summary = ?, ended_at = ? WHERE id = ?",
                ("The harness was stopped.", clock.stamp(), claim.run_id),
            )
            tx.execute("UPDATE tasks SET attempts = attempts - 1 WHERE id = ?", (task.id,))
        life.wait(
            tx,
            task,
            at=clock.now(),
            kind="retry",
            reason="The harness was stopped. Starting again.",
        )


# --- Storing the outcome --------------------------------------------------------------------------


def finish(
    home: Home,
    claim: Claim,
    finished: Finished | None,
    proof: Proof | None,
    blocked: orchestrate.Blocked | None = None,
    progress: str | None = None,
) -> None:
    """One transaction for everything a run leads to. Raises LeaseLost and stores nothing if the
    task is not this worker's any more."""
    with home.db.tx() as tx:
        task = fenced(tx, claim)
        if finished is not None and claim.run_id is not None:
            _store_run(tx, claim, finished)
        # Proven against checks that the person has replaced since: it says nothing now.
        outdated = proof is not None and proof.contract_hash != contracts.contract_hash(
            task.contract
        )
        suspended: list[str] = []
        if proof is not None and not outdated:
            suspended = reward.settle(tx, task, proof)
        if claim.run_id is not None and progress is not None:
            same = progress == task.progress_hash
            tx.execute(
                "UPDATE tasks SET progress_hash = ?, no_progress = ? WHERE id = ?",
                (progress, task.no_progress + 1 if same else 0, task.id),
            )
            task = life.load(tx, task.id)
        if outdated:
            life.wake(tx, task, "You changed what done means.")
        else:
            _next(tx, claim, task, finished, proof, blocked)
        tasks.recall_skills(tx, suspended)
    if suspended:
        _withdraw_skills(home)


def _store_run(tx: sqlite3.Connection, claim: Claim, finished: Finished) -> None:
    summary = "\n".join(part for part in (finished.error, finished.text.strip()) if part)
    tx.execute(
        "UPDATE runs SET status = ?, exit_code = ?, summary = ?, usage = ?, cost_microusd = ?,"
        " ended_at = ? WHERE id = ?",
        (
            finished.status,
            finished.exit_code,
            summary[:4000].encode("utf-8", "replace").decode(),
            canonical(asdict(finished.usage)),
            finished.cost_microusd,
            clock.stamp(),
            claim.run_id,
        ),
    )
    if ask := prompts.ending(finished.text):
        emit(tx, claim.task.owner, ask[0], ask[1], task_id=claim.task.id, run_id=claim.run_id)


def _next(
    tx: sqlite3.Connection,
    claim: Claim,
    task: Task,
    finished: Finished | None,
    proof: Proof | None,
    blocked: orchestrate.Blocked | None,
) -> None:
    """The one place that decides what follows a run."""
    if proof is not None and proof.passed and blocked is None:
        life.close(tx, task, "done", "Its checks passed.", proof_id=proof.id)
        return
    if _expired(task):
        life.close(tx, task, "expired", "Its end date passed.")
        return
    problem = blocked.text if blocked else None
    if proof is not None and proof.verdict == "tampered":
        problem = (
            f"{proof.results[-1].detail}. Restore them, or set the contract again if you accept "
            "the change. Then wake the task."
        )
    if problem is not None:
        emit(tx, task.owner, tasks.RECHECK, {"why": problem}, task_id=task.id)
        life.wait_on(tx, task, On("person", problem))
        return
    news = tx.execute(
        "SELECT role FROM messages WHERE task_id = ? AND rowid > ? AND role IN"
        " ('person','harness') ORDER BY role = 'person' DESC LIMIT 1",
        (task.id, claim.last_message),
    ).fetchone()
    if news is not None:
        if news["role"] == "person":
            tasks.new_round(tx, task.id)
        life.wake(tx, task, "There was a message while it worked.")
        return
    if on := _engine_wants(tx, claim, task):
        life.wait_on(tx, task, on)
        return
    if on := approvals.open_request(tx, task.id):
        life.wait_on(tx, task, on)
        return
    if life.open_subtasks(tx, task.id):
        life.wait_on(tx, task, On("subtasks", "Waiting for its subtasks."))
        return
    broke = finished is not None and finished.status != "ok"
    if proof is not None and proof.verdict == "needs_person" and not broke:
        questions = [r.detail for r in proof.results if r.status == "needs_person"]
        life.wait_on(tx, task, On("person", " ".join(questions)))
        return
    if claim.run_id is None and proof is not None:
        life.wake(tx, task, "The checks do not pass yet.", "retry")
        return
    if stopped := _limit_reached(tx, task):
        life.wait_on(tx, task, stopped)
        return
    planned = _plan(tx, claim, task, clock.now())
    reason = planned.reason
    if broke and planned.kind == "retry" and finished is not None:
        reason = f"The engine did not finish: {(finished.error or finished.status)[:300]}"
    life.wait(tx, task, at=planned.at, kind=planned.kind, reason=reason)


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


def _plan(tx: sqlite3.Connection, claim: Claim, task: Task, now: datetime) -> Planned:
    row = tx.execute(
        "SELECT data FROM events WHERE run_id = ? AND task_id = ? AND type = 'proposal'"
        " ORDER BY seq DESC LIMIT 1",
        (claim.run_id, task.id),
    ).fetchone()
    proposal = parse_proposal(json.loads(row["data"])) if row else None
    return next_time(proposal, task.attempts, task.limits, life.zone_of(tx, task.id), now)
