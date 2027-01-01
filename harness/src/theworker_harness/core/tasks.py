"""Tasks: what a person can ask, change and see, and what an engine may ask for during its run.

Functions that take `owner` act for that person and refuse everything that is not theirs. The
functions without `owner` are for an engine's tools. They work only while that task is running,
and none of them can approve, change a contract, a limit or an access level, or end a task.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from ..connect import bots
from ..connect import rows as connect_rows
from ..connect.person import is_a_run
from ..context import records
from ..home import Home
from ..store.db import canonical, new_id, parse_time, stamp
from ..store.events import emit
from ..types import (
    Access,
    CheckResult,
    CommandCheck,
    Contract,
    Limits,
    PersonCheck,
    RunStatus,
    TaskStatus,
    Usage,
)
from . import clock, contracts, life, reward, schedules, steering
from .errors import NotFound, Refused
from .life import Task as Task
from .life import Wake as Wake
from .schedule import anchored, next_occurrence, zone
from .workspace import fingerprint, same_place

QUESTION = "question"
CANNOT = "cannot_do"
CLAIMED = "claimed_done"
RECHECK = "recheck"  # the person must put something right; then the checks run first
CONTRACT_SET = "contract_set"
MAX_TEXT = 20_000
_CLASS = re.compile(r"[a-z0-9][a-z0-9 ._-]{0,39}")
_FOR_WORK = (("workspaces",), ("worktrees",))
Also = Callable[[sqlite3.Connection, str], None]  # with the ID of the new task


@dataclass(frozen=True)
class RunInfo:
    id: str
    engine: str
    engine_version: str | None
    model: str | None
    status: RunStatus
    exit_code: int | None
    summary: str | None
    usage: Usage
    cost_microusd: int | None  # None means unknown
    started_at: datetime
    ended_at: datetime | None


@dataclass(frozen=True)
class ProofInfo:
    id: str
    run_id: str | None
    passed: bool
    results: tuple[CheckResult, ...]
    created_at: datetime


@dataclass(frozen=True)
class Message:
    id: str
    role: str  # person, agent or harness
    text: str
    created_at: datetime


def create(
    home: Home,
    owner: str,
    goal: str,
    workspace: Path | str,
    *,
    title: str | None = None,
    engine: str = "auto",
    model: str | None = None,
    access: Access = "read_only",
    contract: Contract | None = None,
    limits: Limits | None = None,
    task_class: str = "general",
    start_at: datetime | None = None,
    rule: str | None = None,
    tz: str = "UTC",
    parent_id: str | None = None,
    needs: Sequence[str] = (),
    bot_id: str | None = None,
    also: Also | None = None,
) -> str:
    """A new task, due now or at `start_at`. With `rule`, a repeating task (see life.py). `also`
    is called in the same transaction, so before the task can start."""
    folder = Path(workspace).expanduser()
    if not folder.is_dir():
        raise Refused(f"The folder {folder} does not exist. Create it, or choose another one.")
    folder = folder.resolve()
    check_folder(home, folder, access)
    contract = contract or Contract()
    steers = None
    if any(isinstance(c, CommandCheck) for c in contract.checks):
        steers = steering.look(folder)
    if rule:
        rule, start_at = _first(rule, tz, start_at)
    with home.db.tx() as tx:
        task_id = insert(
            tx,
            home,
            owner,
            goal,
            folder,
            title=title,
            engine=engine,
            model=model,
            access=access,
            contract=contract,
            limits=limits or Limits(),
            task_class=task_class,
            start_at=start_at,
            rule=rule,
            tz=tz,
            parent_id=parent_id,
            needs=needs,
            bot_id=bot_id,
        )
        if steers is not None:
            steering.remember(tx, owner, task_id, steers)
        if also is not None:
            also(tx, task_id)
        return task_id


def _first(rule: str, tz: str, start_at: datetime | None) -> tuple[str, datetime]:
    """The rule as it is stored, and its first time. Done before the transaction: it is work."""
    start = start_at or clock.now()
    if start.tzinfo is None:
        raise Refused("A time needs a time zone.")
    rule = anchored(rule, tz, start)
    first = next_occurrence(rule, tz, start - timedelta(microseconds=1))
    if first is None:
        raise Refused("This schedule never happens again. Check its dates.")
    return rule, first


def class_name(given: str) -> str:
    """The kind of work, as the person names it. Results are counted by it, so nobody guesses it."""
    name = " ".join(given.lower().split(" "))
    if not _CLASS.fullmatch(name):
        raise Refused(
            "A kind of work is a short name, for example code or letters: at most 40 letters,"
            " digits, spaces, dots and dashes."
        )
    return name


def check_folder(home: Home, folder: Path, access: Access) -> None:
    """The harness's own folder names the commands it starts and holds its records, so no engine
    may write there. The folders it makes for work are the exception."""
    if access == "read_only" or not same_place(folder, own := home.path.resolve()):
        return
    if folder.is_relative_to(own) and folder.relative_to(own).parts[:1] in _FOR_WORK:
        return
    raise Refused(
        f"TheWorker keeps its own data in {own}, so nothing may write in {folder}. Choose a"
        " folder that does not contain it, or give read access only."
    )


def insert(
    tx: sqlite3.Connection,
    home: Home,
    owner: str,
    goal: str,
    workspace: Path,
    *,
    title: str | None = None,
    engine: str = "auto",
    model: str | None = None,
    access: Access = "read_only",
    contract: Contract,
    limits: Limits,
    task_class: str = "general",
    start_at: datetime | None = None,
    rule: str | None = None,
    tz: str = "UTC",
    parent_id: str | None = None,
    needs: Sequence[str] = (),
    task_id: str | None = None,
    bot_id: str | None = None,
) -> str:
    """`create` inside a transaction, for a folder that may not exist yet. A rule must be
    `anchored`, and `start_at` its first time."""
    if tx.execute("SELECT 1 FROM people WHERE id = ?", (owner,)).fetchone() is None:
        raise NotFound("person")
    if bot := check_bot(tx, bot_id, owner):
        engine = bot["engine"] if engine == "auto" else engine
        model = model or (bot["model"] if engine == bot["engine"] else None)
    goal = goal.strip()
    if not goal:
        raise Refused("Say what the task should achieve.")
    if len(goal) > MAX_TEXT:
        raise Refused(f"The goal is longer than {MAX_TEXT} characters. Put details in a file.")
    _check_allowed(home, owner, access, contract)
    for moment in (start_at, limits.expires_at):
        if moment is not None and moment.tzinfo is None:
            raise Refused("A time needs a time zone.")
    zone(tz)
    task_class = class_name(task_class)
    for other in [*needs, *([parent_id] if parent_id else [])]:
        life.load(tx, other, owner)
    if rule and needs:
        raise Refused("A repeating task cannot wait for other tasks.")
    due = start_at or clock.now()
    task_id = task_id or new_id("task")
    life.insert(
        tx,
        task_id=task_id,
        owner=owner,
        goal=goal,
        title=(title or goal.splitlines()[0]).strip()[:120],
        workspace=workspace,
        engine=engine,
        model=model,
        access=access,
        contract=contract,
        limits=limits,
        task_class=task_class,
        due=due,
        kind="schedule" if rule else "start",
        reason="Its scheduled time." if rule else "A new task.",
        rule=rule,
        tz=tz,
        parent_id=parent_id,
        needs=tuple(dict.fromkeys(needs)),
        bot_id=bot_id,
    )
    return task_id


def check_bot(conn: sqlite3.Connection, bot_id: str | None, person: str) -> sqlite3.Row | None:
    """The bot, if this person may start work with it now."""
    if bot_id is None:
        return None
    row: sqlite3.Row | None = conn.execute("SELECT * FROM bots WHERE id = ?", (bot_id,)).fetchone()
    if row is None or connect_rows.role(conn, bot_id, person) is None:
        raise NotFound("bot")
    if why := bots.barred(conn, bot_id, person):
        raise Refused(why)
    return row


def _check_allowed(home: Home, owner: str, access: Access, contract: Contract) -> None:
    if owner == home.owner:
        return
    if access == "full" or any(isinstance(c, CommandCheck) for c in contract.checks):
        raise Refused("Commands and full access work only on your own computer, not on a server.")


# --- Reading --------------------------------------------------------------------------------------


def get(home: Home, owner: str, task_id: str) -> Task:
    return life.load(home.db.read(), task_id, owner)


def list_(
    home: Home,
    owner: str,
    *,
    open_only: bool = False,
    parent_id: str | None = None,
    limit: int = 200,
) -> list[Task]:
    """Newest change first."""
    return life.select(
        home.db.read(),
        "t.owner = ? AND (? IS NULL OR t.parent_id = ?)"
        " AND (NOT ? OR t.status IN ('running','waiting_wake','waiting_on'))"
        " ORDER BY t.updated_at DESC, t.rowid DESC LIMIT ?",
        (owner, parent_id, parent_id, open_only, limit),
    )


def runs(home: Home, owner: str, task_id: str) -> list[RunInfo]:
    """Oldest first."""
    get(home, owner, task_id)
    rows = home.db.read().execute("SELECT * FROM runs WHERE task_id = ? ORDER BY rowid", (task_id,))
    return [
        RunInfo(
            id=r["id"],
            engine=r["engine"],
            engine_version=r["engine_version"],
            model=r["model"],
            status=r["status"],
            exit_code=r["exit_code"],
            summary=r["summary"],
            usage=Usage(**json.loads(r["usage"])),
            cost_microusd=r["cost_microusd"],
            started_at=parse_time(r["started_at"]),
            ended_at=parse_time(r["ended_at"]) if r["ended_at"] else None,
        )
        for r in rows
    ]


def proofs(home: Home, owner: str, task_id: str) -> list[ProofInfo]:
    """Oldest first."""
    get(home, owner, task_id)
    rows = home.db.read().execute(
        "SELECT * FROM proofs WHERE task_id = ? ORDER BY rowid", (task_id,)
    )
    return [
        ProofInfo(
            id=r["id"],
            run_id=r["run_id"],
            passed=bool(r["passed"]),
            results=tuple(contracts.read_result(c) for c in json.loads(r["results"])),
            created_at=parse_time(r["created_at"]),
        )
        for r in rows
    ]


def messages(home: Home, owner: str, task_id: str) -> list[Message]:
    """Oldest first."""
    get(home, owner, task_id)
    rows = home.db.read().execute(
        "SELECT * FROM messages WHERE task_id = ? ORDER BY rowid", (task_id,)
    )
    return [Message(r["id"], r["role"], r["text"], parse_time(r["created_at"])) for r in rows]


# --- What the person does -------------------------------------------------------------------------


def cancel(home: Home, owner: str, task_id: str, reason: str = "") -> None:
    """Ends the task and its open subtasks. A running engine is stopped within seconds."""
    with home.db.tx() as tx:
        life.close(tx, _open(tx, owner, task_id), "cancelled", reason or "You cancelled it.")


def fail(home: Home, owner: str, task_id: str, reason: str) -> None:
    """The person gives up on the task."""
    with home.db.tx() as tx:
        life.close(tx, _open(tx, owner, task_id), "failed", reason)


def wake_now(home: Home, owner: str, task_id: str) -> None:
    """Continue now. For a repeating task: one extra occurrence now, the schedule stays. Not while
    the last one is open, as for a planned one."""
    with home.db.tx() as tx:
        task = _open(tx, owner, task_id)
        if task.status == "running":
            raise Refused("This task is already working.")
        if task.repeats:
            schedules.start_one(tx, task)
        else:
            life.wake(tx, task, "You woke it.", "manual")


def reschedule(home: Home, owner: str, task_id: str, at: datetime) -> datetime:
    """Move the next wake to the time the person chose. Returns the time that was stored.

    What the task waits on stays: for a task that waits for the person, this moves the reminder.
    For a repeating task it moves one occurrence; later ones follow the rule. A past time means
    now, and a time after the task's end date means that date. The shortest and longest wait bind
    engines, not the person.
    """
    if at.tzinfo is None:
        raise Refused("The time needs a time zone.")
    with home.db.tx() as tx:
        task = _open(tx, owner, task_id)
        if task.status == "running" or task.wake is None:
            raise Refused("This task is working right now. Choose a time when it stops.")
        # The person's time counts, not an earlier start that the engine asked for.
        tx.execute("DELETE FROM watches WHERE task_id = ? AND set_by = 'engine'", (task_id,))
        on = life.On(task.waiting_kind, task.waiting_on or "") if task.waiting_kind else None
        at = max(at, clock.now())
        if task.limits.expires_at is not None:
            at = min(at, task.limits.expires_at)
        if task.repeats:
            place = life.moved_from(tx, task_id) if task.wake.kind == "manual" else None
            data = {"from": stamp(place or task.wake.due_at), "to": stamp(at)}
            emit(tx, owner, life.MOVED, data, task_id=task_id)
        life.wait(
            tx,
            task,
            at=at,
            kind=task.wake.kind if on else "manual",
            reason=task.wake.reason if on else "You chose this time.",
            on=on,
            rule=task.wake.rule,
        )
    return at


def answer(home: Home, owner: str, task_id: str, text: str, *, by_program: bool = False) -> None:
    """Tell the task something. It continues now, and its attempts are counted from zero again.
    Money and token limits stay as they are: use `raise_limits`."""
    text = text.strip()
    if not text:
        raise Refused("The answer is empty.")
    if len(text) > MAX_TEXT:
        raise Refused(f"The answer is longer than {MAX_TEXT} characters. Put details in a file.")
    with home.db.tx() as tx:
        task = _open(tx, owner, task_id)
        if task.repeats:
            raise Refused("This is a schedule. Answer the task it created instead.")
        said = life.say(tx, owner, "person", text, task_id=task_id)
        if by_program:
            records.by_program(tx, said)
        if task.status != "running":  # a running one looks for answers when its run ends
            new_round(tx, task_id)
            life.wake(tx, task, "You answered.")


def need_person() -> None:
    """A run may not say that its own work is done, accept what it changed in the files that judge
    it, or give itself more to spend. Also not through a page that it served itself."""
    if is_a_run():
        raise Refused("A process of a run or a job cannot do this. Only a person can.")


def confirm_done(
    home: Home,
    owner: str,
    task_id: str,
    yes: bool,
    note: str = "",
    *,
    by_program: bool = False,
) -> TaskStatus:
    """The person's own check. Returns the task's new status.

    It is also the answer when files that steer a check have changed (see steering.py), or when a
    command passes on the result of an earlier run (see renewed.py).
    If only the person decides, a yes makes the passing proof at once. If there are other checks,
    they run again first, so the task is due now. A no is a failed proof, and its note goes to the
    next run.
    """
    need_person()
    before = get(home, owner, task_id)
    _confirmable(home.db.read(), before)
    try:
        state = fingerprint(before.workspace.resolve(strict=True))
    except OSError as error:
        raise Refused(f"The folder {before.workspace} cannot be read.") from error
    with home.db.tx() as tx:
        task = _open(tx, owner, task_id)
        _confirmable(tx, task)
        run_id = last_run(tx, task_id)
        emit(
            tx,
            owner,
            contracts.CONFIRMED,
            {"yes": yes, "note": note, "seen": contracts.seen(task, run_id, state)},
            task_id=task_id,
        )
        if note.strip():
            said_ = life.say(tx, owner, "person", note.strip()[:MAX_TEXT], task_id=task_id)
            if by_program:
                records.by_program(tx, said_)
        if yes and not _only_person(home, task):
            life.wake(tx, task, "You confirmed it. The other checks run now.", "manual")
            return "waiting_wake"
        said = "You confirmed it." if yes else f"The person says it is not done. {note}".strip()
        result = CheckResult(kind="person", status="pass" if yes else "fail", detail=said[:1500])
        proof = contracts.make(task, run_id, [result])
        suspended = reward.settle(tx, task, proof)
        if yes:
            life.close(tx, task, "done", said, proof_id=proof.id)
        else:
            new_round(tx, task_id)
            life.wake(tx, task, "You said it is not done.")
        recall_skills(tx, suspended)
        return "done" if yes else "waiting_wake"


def _confirmable(conn: sqlite3.Connection, task: Task) -> None:
    if task.status == "running":
        raise Refused("The task is working right now. Confirm when it stops.")
    if not task.open and schedules.not_judged(conn, task.id):
        raise Refused(
            "A newer run of its schedule replaced this one, so it is not judged any more. Its"
            " result stays: `worker log`. Judge the newest one."
        )
    if not task.open:
        raise Refused(f"This task has already ended: {task.status}.")
    if task.repeats:
        raise Refused("This is a schedule. Confirm the task it created instead.")
    if any(isinstance(c, PersonCheck) for c in task.contract.checks):
        return
    last = conn.execute(
        "SELECT results FROM proofs WHERE task_id = ? ORDER BY rowid DESC LIMIT 1", (task.id,)
    ).fetchone()
    results = json.loads(last["results"]) if last else []
    if not any(r["status"] == "needs_person" for r in results):
        raise Refused("This task is done when its checks pass. Change the contract to decide it.")


def _only_person(home: Home, task: Task) -> bool:
    return (
        all(isinstance(c, PersonCheck) for c in task.contract.checks)
        and not task.contract.protected
        and worktree_root(home, task) is None  # that work must also be merged
    )


def set_contract(home: Home, owner: str, task_id: str, contract: Contract) -> None:
    """Only the person changes what done means. The new checks run before any engine does."""
    with home.db.tx() as tx:
        task = _open(tx, owner, task_id)
        _check_allowed(home, owner, task.access, contract)
        put_contract(tx, owner, task_id, contract)
        if task.status != "running" and not task.repeats:
            new_round(tx, task_id)
            life.wake(tx, task, "You changed what done means.")


def put_contract(tx: sqlite3.Connection, owner: str, task_id: str, contract: Contract) -> None:
    tx.execute(
        "UPDATE tasks SET contract = ?, contract_hash = ? WHERE id = ?",
        (life.contract_dump(contract), life.contract_hash(contract), task_id),
    )
    emit(tx, owner, CONTRACT_SET, {"contract": contract.model_dump()}, task_id=task_id)


def protected_changes(task: Task) -> tuple[Contract, list[tuple[str, str | None, str | None]]]:
    """The contract with the protected files as they are now, and each file that differs from the
    record as (name, recorded hash, hash now)."""
    protected: dict[str, dict[str, str]] = {}
    changed = set()
    for pattern, recorded in task.contract.protected.items():
        try:
            now = contracts._matching(task.workspace.resolve(strict=True), pattern)
        except (ValueError, OSError, NotImplementedError) as error:
            raise Refused(f"Cannot read the files of {pattern!r}: {error}.") from error
        protected[pattern] = now
        for name in recorded.keys() | now.keys():
            if recorded.get(name) != now.get(name):
                changed.add((name, recorded.get(name), now.get(name)))
    return task.contract.model_copy(update={"protected": protected}), sorted(
        changed, key=lambda c: c[0]
    )


def accept_protected(home: Home, owner: str, task_id: str, contract: Contract) -> None:
    """The person takes the protected files of `contract` as the right ones. A schedule that made
    the task takes them too, or each of its next tasks would stop for the same files."""
    need_person()
    task = get(home, owner, task_id)
    set_contract(home, owner, task_id, contract)
    if task.parent_id is None:
        return
    above = get(home, owner, task.parent_id)
    if above.open and above.repeats and above.contract.protected == task.contract.protected:
        updated = above.contract.model_copy(update={"protected": contract.protected})
        set_contract(home, owner, above.id, updated)


def raise_limits(home: Home, owner: str, task_id: str, **changes: object) -> Limits:
    """Change limits by name, for example `max_attempts=30`. None removes a token or money limit."""
    need_person()
    with home.db.tx() as tx:
        task = _open(tx, owner, task_id)
        old = task.limits
        try:
            new = Limits.model_validate({**old.model_dump(), **changes})
        except ValidationError as error:
            problems = "; ".join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
            raise Refused(f"These limits do not work. {problems}") from error
        if new.expires_at is not None and new.expires_at.tzinfo is None:
            raise Refused("A time needs a time zone.")
        tx.execute(
            "UPDATE tasks SET limits = ? WHERE id = ?",
            (canonical(new.model_dump(mode="json")), task_id),
        )
        emit(tx, owner, "limits_set", {"limits": new.model_dump(mode="json")}, task_id=task_id)
        stopped_by_limit = task.waiting_kind == "budget" or (
            task.waiting_kind == "person"
            and (task.attempts >= old.max_attempts or task.no_progress >= old.max_no_progress)
        )
        if stopped_by_limit:
            life.wake(tx, task, "You changed its limits.")
        # Subtasks spend from this budget too, and may be the ones it stopped.
        for below in life.select(
            tx,
            "t.waiting_kind = 'budget' AND t.id IN (WITH RECURSIVE tree(id) AS ("
            " SELECT id FROM tasks WHERE parent_id = ? UNION ALL"
            " SELECT c.id FROM tasks c JOIN tree ON c.parent_id = tree.id) SELECT id FROM tree)",
            (task_id,),
        ):
            life.wake(tx, below, "You changed the limits of the task above it.")
        return new


def _open(tx: sqlite3.Connection, owner: str, task_id: str) -> Task:
    task = life.load(tx, task_id, owner)
    if not task.open:
        raise Refused(f"This task has already ended: {task.status}.")
    return task


# --- What an engine may ask for during its run ----------------------------------------------------


def ask_person(home: Home, task_id: str, question: str, *, run_id: str | None = None) -> None:
    """When this run ends without a proof, the task waits for the person's answer."""
    if not question.strip():
        raise Refused("The question is empty.")
    _note(home, task_id, run_id, QUESTION, {"text": question.strip()[:2000]})


def cannot_do(home: Home, task_id: str, reason: str, *, run_id: str | None = None) -> None:
    """The honest way out. The person hears the reason and decides; the task does not end."""
    if not reason.strip():
        raise Refused("Say why it cannot be done.")
    _note(home, task_id, run_id, CANNOT, {"text": reason.strip()[:2000]})


def request_done(home: Home, task_id: str, note: str = "", *, run_id: str | None = None) -> None:
    """Records the claim. The checks run after every run and decide alone."""
    _note(home, task_id, run_id, CLAIMED, {"text": note[:2000]})


def running(tx: sqlite3.Connection, task_id: str, run_id: str | None) -> tuple[Task, str]:
    """The task and its current run. A run that lost its task finds nothing."""
    task = life.load(tx, task_id)
    row = tx.execute(
        "SELECT id FROM runs WHERE task_id = ? AND fence = ? AND status = 'running'",
        (task_id, task.fence),
    ).fetchone()
    if task.status != "running" or row is None or run_id not in (None, row["id"]):
        raise NotFound("running task")
    return task, row["id"]


def _note(home: Home, task_id: str, run_id: str | None, type_: str, data: dict[str, str]) -> None:
    with home.db.tx() as tx:
        task, current = running(tx, task_id, run_id)
        emit(tx, task.owner, type_, data, task_id=task_id, run_id=current)


# --- For the rest of the core ---------------------------------------------------------------------


def new_round(tx: sqlite3.Connection, task_id: str) -> None:
    tx.execute("UPDATE tasks SET attempts = 0, no_progress = 0 WHERE id = ?", (task_id,))


def last_run(conn: sqlite3.Connection, task_id: str) -> str | None:
    row = conn.execute(
        "SELECT id FROM runs WHERE task_id = ? ORDER BY rowid DESC LIMIT 1", (task_id,)
    ).fetchone()
    return row["id"] if row else None


def worktree_root(home: Home, task: Task) -> Path | None:
    """The git worktree the harness made for this subtask, if it did."""
    root = home.path / "worktrees" / task.id
    return root if task.workspace.is_relative_to(root) else None


def wake_tasks_using(home: Home, digest: str, reason: str) -> list[str]:
    """`wake_using` for a caller without a transaction, such as a person suspending a skill."""
    with home.db.tx() as tx:
        return wake_using(tx, digest, reason)


def wake_using(tx: sqlite3.Connection, digest: str, reason: str) -> list[str]:
    """A skill was suspended: every open task that used it looks at its work again, now (HS03).

    Approvals given for what it was about to do no longer count. A running task gets the message
    too, and continues right after its run unless that run is proven.
    """
    told = []
    for task in life.select(
        tx,
        "t.status IN ('running','waiting_wake','waiting_on')"
        " AND t.id IN (SELECT task_id FROM skill_uses WHERE digest = ?)",
        (digest,),
    ):
        life.say(tx, task.owner, "harness", reason, task_id=task.id)
        tx.execute(
            "UPDATE approvals SET status = 'expired' WHERE task_id = ?"
            " AND status IN ('asked','approved')",
            (task.id,),
        )
        if task.status != "running":
            life.wake(tx, task, reason)
        told.append(task.id)
    return told


def recall_skills(tx: sqlite3.Connection, digests: Sequence[str]) -> None:
    for digest in digests:
        row = tx.execute("SELECT * FROM skills WHERE digest = ?", (digest,)).fetchone()
        wake_using(
            tx,
            digest,
            f"The skill {row['name']} {row['version']}, which this task used, was suspended: "
            f"{row['status_reason']}. Check the work that relied on it.",
        )
