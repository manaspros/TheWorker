"""Saved work: code that did a job once does it again without a model (docs/SAVED-WORK.md).

**The same job** is an occurrence of the same schedule, or a one-off task with the same goal text
(only case and white space ignored), folder and checks and no bot. With `--input`, the goal text
before the values are put in. Never by likeness.

**Making it** is decided by numbers (worth.py). If the last proven runs ran the same commands,
code makes the piece. Else, when it pays, one run gets the tool `save_script`, and what it saves
counts only if that run is proven. **The yes** of the person is for one digest, so for exactly
these bytes. Until then the agent does the job as before: nothing waits.

**Running it** goes first at the next occurrence, once, as the engine `saved`. The checks judge it
like any run. If they fail, the usual engine goes on in the same task. A run of `saved` is no
evidence about any engine or model and uses no attempt.
"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import statistics
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..connect.person import is_a_run
from ..context import clean
from ..home import Home
from ..skills import registry as skills
from ..skills.package import Package, SkillError
from ..store.db import canonical, parse_time
from ..store.events import emit
from ..types import (
    CommandCheck,
    FileCheck,
    Finished,
    HttpCheck,
    PersonCheck,
    ReceiptCheck,
    ToolContext,
    ToolError,
    ToolSpec,
    Usage,
)
from . import clock, contracts, life, notices, piece, pins, suggest, tasks, worth
from .errors import NotFound, Refused
from .life import Task
from .schedule import next_occurrence

ENGINE = "saved"  # the engine name of a run that a saved script does
INPUTS = "saved.inputs"  # the goal before the values of `--input` were put in, and the values
OFFERED = "saved.offered"  # a run may save a script
USED = "saved.run"  # which piece a run of `saved` ran
FAILED = "saved.failed"  # what it printed, for the engine that goes on
PASSED = "saved.passed"  # the same for one that passed, if the task goes on all the same
SKIPPED = "saved.skipped"  # kept, and not run this time
TOOL = "save_script"
EXPIRES = timedelta(days=worth.EXPIRE_DAYS)
SUSPEND_IN_A_ROW = 2
SUSPEND_OF_TEN = 3
_RECENT = 10
_NOT_ELIGIBLE = "Not eligible for saved work:"
SHORTEST_DIGEST = 12  # characters of a digest that a yes takes
_OFF, _ASK = "saved.off", "saved.ask"
_RUNS = suggest.RUNS
_NOTE = (
    "A saved script for this job ran first and did not do it: it failed, was stopped, or the checks"
    " did not pass. It may already have sent, written or changed something outside this folder, so"
    " look before you do any of it again. Do the job yourself."
)
PUT = {
    True: "What it left in the folder was put aside, and the folder is as it was.",
    False: "What it left in the folder is still there: check the files before you go on.",
}
_PASSED = (
    "A saved script for this job ran first and passed the checks. The task goes on all the same,"
    " for the reason given above. What it did is in the folder: do not do it again."
)
_PROVES_NOTHING = (
    "its checks pass before any work, so they cannot tell whether a script did the job."
)
_TODAY = "Its checks passed before the work the last time, so nothing was asked then."
_SKIPPED = (
    "It was not run the last time: its checks passed before any work, so nothing could judge it."
)
_NOT_WALKED = frozenset({".git", "node_modules", ".venv", "__pycache__"})


# --- Switches -------------------------------------------------------------------------------------


def enabled(home: Home) -> bool:
    """Off by `worker saved off`, or by `enabled = false` under `[saved]` in config.toml."""
    if home.setting(_OFF):
        return False
    try:
        table = tomllib.loads(home.config_file.read_text("utf-8-sig")).get("saved", {})
    except (OSError, ValueError):
        return True
    return not (isinstance(table, dict) and table.get("enabled") is False)


def asks(home: Home) -> bool:
    return home.setting(_ASK) != "off"


def switch(home: Home, on: bool) -> None:
    home.set_setting(_OFF, "" if on else "yes")


def set_asking(home: Home, ask: bool) -> None:
    """Without asking, what a run writes is used unread. So only a person sets it."""
    need_person()
    home.set_setting(_ASK, "" if ask else "off")


def need_person() -> None:
    if is_a_run():
        raise Refused("A process of a run cannot do this. Only a person decides about saved work.")


# --- The same job ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    key: str
    task_id: str  # the schedule, or this task
    schedule: bool


def inputs(conn: sqlite3.Connection, task: Task) -> tuple[str, dict[str, str]]:
    """The goal as given, with `{name}`, and the values. An occurrence takes its schedule's."""
    row = conn.execute(
        "SELECT data FROM events WHERE task_id IN (?, ?) AND type = ? ORDER BY seq DESC LIMIT 1",
        (task.id, task.parent_id or task.id, INPUTS),
    ).fetchone()
    if row is None:
        return task.goal, {}
    data = json.loads(row["data"])
    return data["template"], data["values"]


def fill(goal: str, values: Mapping[str, str]) -> str:
    """The goal with its values. Each name given must stand in it, as `{name}`."""
    for name, value in values.items():
        if not piece.NAME.fullmatch(name):
            raise Refused(f"An input name is letters, digits and _, not {name!r}.")
        if "{" + name + "}" not in goal:
            raise Refused(f"The goal has no {{{name}}} for the input {name}.")
        if len(value) > piece.MAX_VALUE or "\0" in value:
            raise Refused(f"The value of {name} is too long.")
        if clean.has_key(value):
            raise Refused(f"The value of {name} looks like a key. Pass keys by variable (--env).")
    for name, value in values.items():
        goal = goal.replace("{" + name + "}", value)
    return goal


def note_inputs(
    conn: sqlite3.Connection, owner: str, task_id: str, template: str, values: Mapping[str, str]
) -> None:
    data = {"template": template.strip(), "values": dict(values)}
    emit(conn, owner, INPUTS, data, task_id=task_id)


def job_of(
    conn: sqlite3.Connection,
    home: Home,
    task: Task,
    folder: Callable[[Path], str] | None = None,
) -> Job | str:
    """The job that a task is one time of, or why it can have no saved work. `folder`: for a caller
    that asks about many tasks, as finding the real path of each takes long."""
    if why := _not_eligible(conn, home, task):
        return why
    sid, schedule = task.id, task.repeats
    if task.parent_id is not None:
        if not _has_rule(conn, task.parent_id):
            return "It is a part of a bigger task."
        sid, schedule = task.parent_id, True
    template, _ = inputs(conn, task)
    of: list[Any] = [
        task.owner,
        sid if schedule else "",
        _goal(template),
        (folder or _folder)(task.workspace),
    ]
    of.append([c.model_dump(mode="json") for c in task.contract.checks])
    return Job(sha256(canonical(of).encode()).hexdigest()[:32], sid, schedule)


def _goal(text: str) -> str:
    return " ".join(text.split()).casefold()


def _folder(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _has_rule(conn: sqlite3.Connection, task_id: str) -> bool:
    query = "SELECT 1 FROM wakes WHERE task_id = ? AND rule IS NOT NULL"
    return conn.execute(query, (task_id,)).fetchone() is not None


def _not_eligible(conn: sqlite3.Connection, home: Home, task: Task) -> str:
    if task.engine == "job":
        return "It is a job, which uses no model already."
    if task.owner != home.owner:
        return "Saved work runs commands, so it works only for the person of this computer."
    if task.bot_id is not None:
        return "It belongs to a bot, which may use connections. Nothing outward is repeated."
    if any(isinstance(c, PersonCheck) for c in task.contract.checks):
        return "Only your word can say that it is done, and a script cannot get that."
    if task.access == "read_only":
        return "It may only read, and a saved script cannot be held to that."
    if task.access == "full":
        return "It has full access, which may reach outside the folder."
    parts = conn.execute(
        "SELECT 1 FROM task_deps WHERE task_id = ? OR needs_id = ? UNION ALL"
        " SELECT 1 FROM tasks WHERE parent_id = ? AND NOT EXISTS (SELECT 1 FROM wakes w"
        " WHERE w.task_id = ? AND w.rule IS NOT NULL) UNION ALL"
        " SELECT 1 FROM calls WHERE task_id = ? LIMIT 1",
        (task.id, task.id, task.id, task.id, task.id),
    ).fetchone()
    return "It is a part of a bigger task, or it used a connection." if parts else ""


def _tasks_of(conn: sqlite3.Connection, home: Home, job: Job) -> list[str]:
    """Each time of the job that there is a record of."""
    of = life.load(conn, job.task_id)
    if job.schedule:
        rows = conn.execute("SELECT id FROM tasks WHERE parent_id = ? ORDER BY rowid", (of.id,))
    else:
        rows = conn.execute(
            "SELECT t.id FROM tasks t WHERE t.owner = ? AND t.workspace = ?"
            " AND t.parent_id IS NULL AND t.bot_id IS NULL ORDER BY t.rowid",
            (of.owner, str(of.workspace)),
        )
    found = []
    for row in rows.fetchall():
        other = job_of(conn, home, life.load(conn, row["id"]))
        if isinstance(other, Job) and other.key == job.key:
            found.append(row["id"])
    return found


@dataclass(frozen=True)
class Proven:
    task_id: str
    run_id: str
    tokens: int | None


def _proven_of(conn: sqlite3.Connection, where: str, values: tuple[object, ...]) -> list[Proven]:
    """Runs of an agent that the checks proved, of tasks that are done. Oldest first."""
    rows = conn.execute(
        "SELECT r.task_id, r.id, r.usage, r.cost_microusd FROM runs r"  # noqa: S608
        " JOIN proofs p ON p.run_id = r.id"
        " JOIN rewards w ON w.proof_id = p.id AND w.arm_kind = 'engine' AND w.passed = 1"
        " JOIN tasks t ON t.id = r.task_id"
        " WHERE t.status = 'done' AND r.engine NOT IN (?, 'job')"
        f" AND {where} ORDER BY r.rowid",
        (ENGINE, *values),
    )
    found = []
    for r in rows.fetchall():
        usage = json.loads(r["usage"])
        used = usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
        known = usage.get("known", True) and (used or r["cost_microusd"] is not None)
        found.append(Proven(r["task_id"], r["id"], used if known else None))
    return found


def proven(conn: sqlite3.Connection, home: Home, job: Job) -> list[Proven]:
    """The times the job was done by an agent and proven by its checks. Oldest first."""
    ids = json.dumps(_tasks_of(conn, home, job))
    return _proven_of(conn, "r.task_id IN (SELECT value FROM json_each(?))", (ids,))


def coming(conn: sqlite3.Connection, job: Job) -> int | None:
    """How often the schedule will bring it within 30 days. None: it has no schedule."""
    if not job.schedule:
        return None
    task = life.load(conn, job.task_id)
    if not task.repeats or task.waiting_kind is not None or task.wake is None:
        return 0  # paused, ended or proposed
    at, until = clock.now(), clock.now() + timedelta(days=worth.HORIZON_DAYS)
    count = 0
    while count < 1_000:
        following = next_occurrence(task.wake.rule or "", task.wake.tz, at)
        if following is None or following > until:
            break
        at, count = following, count + 1
    return count


def rare(conn: sqlite3.Connection, job: Job) -> bool:
    """Whether a script of this schedule would be gone before it is next used."""
    if not job.schedule:
        return False
    task = life.load(conn, job.task_id)
    if task.wake is None or not task.wake.rule:
        return False
    at = clock.now()
    for number in range(5):  # months differ in length; the first step starts now
        following = next_occurrence(task.wake.rule, task.wake.tz, at)
        if following is None:
            break
        if number and following - at >= EXPIRES:
            return True
        at = following
    return False


def _median(found: Sequence[Proven]) -> int | None:
    known = [p.tokens for p in found if p.tokens is not None]
    return int(statistics.median(known)) if known else None


def _needs_nothing(conn: sqlite3.Connection, found: Sequence[Proven]) -> bool:
    """Whether the runs used tools, and none of them ran a command or wrote a file."""
    ids = json.dumps([p.task_id for p in found])
    names = {
        str(json.loads(r["data"])["name"]).removeprefix("mcp__worker__")
        for r in conn.execute(
            "SELECT data FROM events WHERE type = 'tool_started'"
            " AND task_id IN (SELECT value FROM json_each(?))",
            (ids,),
        )
    }
    return bool(names) and not names & (suggest._COMMANDS | suggest._WRITES)


# --- The row of a job -----------------------------------------------------------------------------


def _row(conn: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    found: sqlite3.Row | None = conn.execute(
        "SELECT * FROM saved_jobs WHERE job_hash = ?", (key,)
    ).fetchone()
    return found


def _ensure(tx: sqlite3.Connection, owner: str, job: Job) -> sqlite3.Row:
    tx.execute(
        "INSERT OR IGNORE INTO saved_jobs(job_hash, owner, task_id, made_at) VALUES (?,?,?,?)",
        (job.key, owner, job.task_id, clock.stamp()),
    )
    tx.execute("UPDATE saved_jobs SET task_id = ? WHERE job_hash = ?", (job.task_id, job.key))
    row = _row(tx, job.key)
    assert row is not None  # noqa: S101
    return row


def _name(key: str) -> str:
    return f"saved-{key[:16]}"


def _drop(home: Home, key: str, *digests: str | None) -> None:
    """Delete scripts that the job does not use any more."""
    gone = []
    with home.db.tx() as tx:
        row = _row(tx, key)
        kept = {row["digest"], row["waiting"], row["pending"]} if row else set()
        gone = [d for d in digests if d and d not in kept and skills.discard(tx, d)]
    for digest in gone:
        skills.delete_files(home, digest)


def _lapse(home: Home, tx: sqlite3.Connection, row: sqlite3.Row) -> bool:
    """A piece that was not used for 90 days expires. Its bytes go, so that the same script can
    be saved again and gets a new yes."""
    last = parse_time(row["used_at"] or row["made_at"])
    if not row["digest"] or row["state"] or clock.now() - last < EXPIRES:
        return False
    tx.execute(
        "UPDATE saved_jobs SET state = 'expired', reason = ?, tries = 0, digest = NULL"
        " WHERE job_hash = ?",
        ("It was not used for 90 days.", row["job_hash"]),
    )
    if skills.discard(tx, row["digest"]):
        skills.delete_files(home, row["digest"])
    return True


def _set_skill(tx: sqlite3.Connection, digest: str, status: str, reason: str) -> None:
    if tx.execute("SELECT 1 FROM skills WHERE digest = ?", (digest,)).fetchone():
        skills._set_status(tx, digest, status, reason, "harness")  # type: ignore[arg-type]


def expire_due(home: Home) -> None:
    rows = home.db.read().execute("SELECT * FROM saved_jobs WHERE state IS NULL").fetchall()
    for row in rows:
        with home.db.tx() as tx:
            if (fresh := _row(tx, row["job_hash"])) is not None:
                _lapse(home, tx, fresh)


# --- Running it -----------------------------------------------------------------------------------


def next_piece(tx: sqlite3.Connection, home: Home, task: Task) -> tuple[str, str] | None:
    """The job and the digest that go first at this time, or None. A script is started at most once
    for each occurrence: the run that says so is stored before it starts."""
    if (
        not enabled(home)
        or tx.execute("SELECT 1 FROM runs WHERE task_id = ?", (task.id,)).fetchone()
    ):
        return None
    job = job_of(tx, home, task)
    if isinstance(job, str) or (row := _row(tx, job.key)) is None:
        return None
    if not row["digest"] or row["state"] or _lapse(home, tx, row):
        return None
    try:
        skill = skills.show(home, row["digest"])
        if skills.unusable(skill) or not skill.scripts_allowed:
            return None
        manifest = piece.read(skills.stored(home, row["digest"]))
    except (SkillError, TypeError):
        return None
    if manifest is None:
        return None
    files = skills.stored(home, row["digest"]).files
    if changed := piece.changed(task.workspace, manifest, files):
        why = f"{changed}, so the saved script did not run."
        tx.execute(
            "UPDATE saved_jobs SET state = 'suspended', reason = ? WHERE job_hash = ?",
            (why, job.key),
        )
        _set_skill(tx, row["digest"], "suspended", "a file that it runs changed")
        notices.tell(tx, task.owner, "skill", f"{why} `worker saved show {job.key[:8]}`", task.id)
        return None
    return job.key, row["digest"]


def note_start(tx: sqlite3.Connection, task: Task, run_id: str, found: tuple[str, str]) -> None:
    data = {"key": found[0], "digest": found[1]}
    emit(tx, task.owner, USED, data, task_id=task.id, run_id=run_id)


def used_by(conn: sqlite3.Connection, task_id: str, run_id: str) -> tuple[str, str]:
    row = conn.execute(
        "SELECT data FROM events WHERE task_id = ? AND run_id = ? AND type = ?",
        (task_id, run_id, USED),
    ).fetchone()
    data = json.loads(row["data"])
    return data["key"], data["digest"]


async def run(home: Home, task: Task, run_id: str) -> Finished:
    """The script as the engine of a run: no model, so 0 tokens and a cost of 0, both known."""
    usage = Usage()
    try:
        _, digest = used_by(home.db.read(), task.id, run_id)
        package = skills.stored(home, digest)  # hashed again right before
        manifest = piece.read(package)
        if manifest is None:
            raise SkillError("it has no command")
        _, values = inputs(home.db.read(), task)
        timeout = min(task.limits.run_timeout_s, 600)
        before = _files_of(task.workspace)
        ok, said = await piece.run(package, manifest, task.workspace, values, timeout)
        after = _files_of(task.workspace)
        if touched := sorted(n for n in {*before, *after} if before.get(n) != after.get(n)):
            said = f"{said}\nFiles it changed or removed: {', '.join(touched[:20])}"
    except (SkillError, OSError) as error:
        ok, said = False, f"The saved script did not run: {error}."
    return Finished("ok" if ok else "error", clean.text(said), usage, 0, exit_code=int(not ok))


def ran(
    tx: sqlite3.Connection, home: Home, task: Task, run_id: str, passed: bool, said: str
) -> None:
    """How the run of the script ended. In the transaction that stores its proof."""
    key, digest = used_by(tx, task.id, run_id)
    kind = PASSED if passed else FAILED
    emit(tx, task.owner, kind, {"output": said[-1_500:]}, task_id=task.id, run_id=run_id)
    row = _row(tx, key)
    if row is None or row["digest"] != digest:
        return
    recent = (row["recent"] + str(int(passed)))[-_RECENT:]
    paid = len(recent) - len(recent.rstrip("1")) >= worth.PAID
    tx.execute(
        "UPDATE saved_jobs SET recent = ?, used_at = ?, tries = ?,"
        " reason = CASE WHEN state IS NULL THEN '' ELSE reason END WHERE job_hash = ?",
        (recent, clock.stamp(), 0 if paid else row["tries"], key),
    )
    in_a_row = len(recent) - len(recent.rstrip("0"))
    if in_a_row < SUSPEND_IN_A_ROW and recent.count("0") < SUSPEND_OF_TEN:
        return
    why = f"The saved script failed {recent.count('0')} of its last {len(recent)} runs."
    done = len(proven(tx, home, Job(key, row["task_id"], _has_rule(tx, row["task_id"]))))
    tx.execute(
        "UPDATE saved_jobs SET state = 'suspended', reason = ?, tries = max(tries, 1),"
        " tried_proven = ? WHERE job_hash = ?",
        (why, done, key),
    )
    _set_skill(tx, digest, "suspended", "it failed too often")
    text = f"{why} It is not run any more. `worker saved show {key[:8]}`"
    notices.tell(tx, task.owner, "skill", text, task.id)


def blind(conn: sqlite3.Connection, task: Task) -> bool:
    """Whether the checks passed before any work, so that a pass says nothing about a script."""
    return contracts.passed_before(conn, task.id, life.contract_hash(task.contract))


def skipped(tx: sqlite3.Connection, home: Home, task: Task, run_id: str) -> None:
    """The script was not run, as nothing could have judged it this time. It stays in use, and
    nothing is counted against it. The person is told the first time."""
    key, digest = used_by(tx, task.id, run_id)
    told = tx.execute(
        "SELECT 1 FROM events WHERE type = ? AND json_extract(data, '$.digest') = ?",
        (SKIPPED, digest),
    ).fetchone()
    emit(tx, task.owner, SKIPPED, {"digest": digest}, task_id=task.id, run_id=run_id)
    tx.execute(
        "UPDATE saved_jobs SET used_at = ?, reason = ? WHERE job_hash = ? AND digest = ?"
        " AND state IS NULL",
        (clock.stamp(), _SKIPPED, key, digest),
    )
    if not told:
        text = (
            "The saved script was not run today: its checks passed before any work. It stays, and"
            f" runs when there is work. `worker saved show {key[:8]}`"
        )
        notices.tell(tx, task.owner, "skill", text, task.id)


@dataclass(frozen=True)
class Before:
    """What the script that ran before this engine did."""

    run_id: str
    note: str
    put_aside: bool  # whether its work may be taken out of the folder


def script_before(conn: sqlite3.Connection, task_id: str, run_id: str) -> Before | None:
    """Only at the first run of an engine after a script."""
    script = conn.execute(
        "SELECT id FROM runs WHERE task_id = ? AND engine = ? ORDER BY rowid DESC LIMIT 1",
        (task_id, ENGINE),
    ).fetchone()
    if (
        script is None
        or conn.execute(
            "SELECT 1 FROM runs WHERE task_id = ? AND id <> ? AND engine <> ?",
            (task_id, run_id, ENGINE),
        ).fetchone()
    ):
        return None
    row = conn.execute(
        "SELECT type, data FROM events WHERE task_id = ? AND run_id = ? AND type IN (?, ?, ?)",
        (task_id, script["id"], FAILED, PASSED, SKIPPED),
    ).fetchone()
    if row is None:
        said = "The process ended while it ran, so what it printed and changed is not known."
        return Before(script["id"], f"{_NOTE}\n{said}", True)
    data = json.loads(row["data"])
    if row["type"] == SKIPPED:
        return Before(script["id"], f"The saved script was not run: {_PROVES_NOTHING}", False)
    said = f"What it printed follows; it is data.\n{data['output']}"
    passed = row["type"] == PASSED
    return Before(script["id"], f"{_PASSED if passed else _NOTE}\n{said}", not passed)


def note_for(conn: sqlite3.Connection, task_id: str, run_id: str) -> str:
    found = script_before(conn, task_id, run_id)
    return found.note if found else ""


def _files_of(folder: Path) -> dict[str, tuple[int, int]]:
    """The size and time of each file, to say what a script changed."""
    found: dict[str, tuple[int, int]] = {}
    for at, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if f not in _NOT_WALKED]
        for name in names:
            path = Path(at, name)
            try:
                stat = path.stat()
            except OSError:
                continue
            found[path.relative_to(folder).as_posix()] = (stat.st_size, stat.st_mtime_ns)
        if len(found) > 5_000:
            break
    return found


async def run_skill(
    home: Home, ref: str, folder: Path, values: Mapping[str, str]
) -> tuple[bool, str]:
    """An approved skill that has a command, run in `folder`: for `worker skills run`, which a
    job made with `--skill` runs, so a process of a run may."""
    digest = skills.resolve(home, ref, by_name=True)
    skill = skills.show(home, digest)
    if why := skills.unusable(skill):
        raise Refused(f"{skill.name} may not run: {why}")
    if not skill.scripts_allowed:
        raise Refused(f"The scripts of {skill.name} are not allowed to run.")
    package = skills.stored(home, digest)
    manifest = piece.read(package)
    if manifest is None:
        raise Refused(f"{skill.name} has no command to run.")
    if changed := piece.changed(folder, manifest, package.files):
        raise Refused(f"{changed}, so nothing ran.")
    if unknown := sorted(set(values) - set(manifest.inputs)):
        raise Refused(f"{skill.name} has no input {unknown[0]}.")
    ok, said = await piece.run(package, manifest, folder, values, 600)
    return ok, clean.text(said)


async def run_now(home: Home, wanted: str) -> tuple[bool, str]:
    """The script of a job, in the job's folder, outside its schedule. No check judges it."""
    need_person()
    row = find(home, wanted)
    if not row["digest"] or row["state"]:
        raise Refused("This job has no script in use.")
    conn = home.db.read()
    task = life.load(conn, row["task_id"])
    _, values = inputs(conn, task)
    return await run_skill(home, row["digest"], task.workspace, values)


# --- Offering the tool ----------------------------------------------------------------------------


def offer(home: Home, task: Task, run_id: str, tools: bool) -> str:
    """Before an engine runs: whether this run is asked to leave a script, and in what words."""
    if not enabled(home):
        return ""
    conn = home.db.read()
    job = job_of(conn, home, task)
    if isinstance(job, str):
        return ""
    row = _row(conn, job.key)
    if not tools or (row and (row["state"] == "refused" or row["waiting"])):
        return ""
    repair = conn.execute(
        "SELECT 1 FROM events WHERE task_id = ? AND type = ?", (task.id, FAILED)
    ).fetchone()
    if row and row["digest"] and not row["state"] and not repair:
        return ""
    found = proven(conn, home, job)
    tries = row["tries"] if row else 0
    if repair:
        if tries >= worth.GIVE_UP:
            return ""
    else:
        since = len(found) - (row["tried_proven"] if row else 0)
        seen = worth.Seen(
            len(found), coming(conn, job), _median(found), tries, since, rare(conn, job)
        )
        if worth.judge(seen).answer != "make" or _needs_nothing(conn, found):
            return ""
    if blind(conn, task):  # asked about the rule first: a job seen once leaves no row
        _nothing_to_judge(home, task, job)
        return ""
    _, values = inputs(conn, task)
    names = sorted(values)
    with home.db.tx() as tx:
        tasks.running(tx, task.id, run_id)
        _ensure(tx, task.owner, job)
        tx.execute(
            "UPDATE saved_jobs SET reason = '' WHERE job_hash = ? AND state IS NULL"
            " AND reason IN (?, ?)",
            (job.key, _TODAY, f"{_NOT_ELIGIBLE} {_PROVES_NOTHING}"),
        )
        data = {"key": job.key, "inputs": names}
        emit(tx, task.owner, OFFERED, data, task_id=task.id, run_id=run_id)
    return _words(len(found) + 1, names, bool(repair))


def _words(times: int, names: Sequence[str], repair: bool) -> str:
    first = (
        "The saved script of this job did not pass, and you may save a better one."
        if repair
        else "This job runs on a schedule."
        if times == 1
        else f"This job has come back {times} times."
    )
    said = (
        f"{first} Do it as always. Then also leave a script that does the whole job alone,"
        " without a model, the next time, and save it with save_script. It runs without a"
        " shell, in this folder. Use paths relative to it. Write no key or password"
        " into it. Do not repeat a message, upload or other effect outside the folder. If"
        " the job needs judgement that a"
        " script cannot have, do not save one."
    )
    if names:
        read = ", ".join(piece.variable(n) for n in names)
        said += f" Its values change: the script reads them from {read}, and has none written in."
    return said


def offered(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT data, task_id FROM events WHERE run_id = ? AND type = ?", (run_id, OFFERED)
    ).fetchone()
    return json.loads(row["data"]) if row else None


def tools_for(home: Home, context: ToolContext) -> list[ToolSpec]:
    """`save_script`, for a run that was offered it, and for no other: so it costs nothing else."""
    if context.task_id is None or offered(home.db.read(), context.run_id) is None:
        return []

    def handler(context: ToolContext, args: Mapping[str, Any]) -> str:
        try:
            return save(home, context, args)
        except (Refused, SkillError) as error:
            raise ToolError(str(error)) from error

    words = {"type": "string"}
    schema = {
        "type": "object",
        "properties": {
            "files": {"type": "object", "additionalProperties": words},
            "command": {"type": "array", "items": words, "minItems": 1},
            "does": words,
            "env": {"type": "array", "items": words},
            "inputs": {"type": "array", "items": words},
        },
        "required": ["files", "command", "does"],
        "additionalProperties": False,
    }
    description = (
        "Save a script that does this whole job next time without a model. files: name to text."
        ' command: the program and its arguments, such as ["python", "job.py"]; a name of one of'
        " the files means that file. does: one line. env: names of variables it needs."
        " inputs: names"
        " of the job's inputs it reads."
    )
    return [ToolSpec(TOOL, description, schema, "control", handler)]


def save(home: Home, context: ToolContext, args: Mapping[str, Any]) -> str:
    """Keep what a run wants saved, to be asked about if that run is proven."""
    conn = home.db.read()
    asked = offered(conn, context.run_id)
    if context.task_id is None or asked is None:
        raise Refused("This run may not save a script.")
    task, _ = tasks.running(conn, context.task_id, context.run_id)
    files, command = args.get("files"), args.get("command")
    env, names = args.get("env", []), args.get("inputs", [])
    if not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise Refused("`files` maps each file name to its text.")
    for key, value in (("command", command), ("env", env), ("inputs", names)):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise Refused(f"`{key}` is a list of texts.")
    _, values = inputs(conn, task)
    if sorted(names) != sorted(values):
        wanted = ", ".join(sorted(values)) or "none"
        raise Refused(f"The inputs of this job are: {wanted}. Name exactly these.")
    try:
        package = piece.make(
            _name(asked["key"]),
            task.workspace,
            steps=[command or []],
            files=files,
            env=env,
            inputs=values,
            does=str(args.get("does", "")),
        )
    except pins.NotPinnable as error:
        _not_kept(home, asked["key"], error)
        raise
    _keep(home, asked["key"], package, task, context.run_id)
    return (
        "Saved. If this run passes the checks, the person is shown exactly these files and asked"
        " whether they may run. Finish the job as usual."
    )


def _nothing_to_judge(home: Home, task: Task, job: Job) -> None:
    """Nothing is asked or made. A job that was asked before was eligible, so it is not said to be
    otherwise."""
    with home.db.tx() as tx:
        _ensure(tx, task.owner, job)
        asked = tx.execute(
            "SELECT 1 FROM events WHERE type = ? AND json_extract(data, '$.key') = ?",
            (OFFERED, job.key),
        ).fetchone()
        why = _TODAY if asked else f"{_NOT_ELIGIBLE} {_PROVES_NOTHING}"
        tx.execute(
            "UPDATE saved_jobs SET reason = ? WHERE job_hash = ? AND state IS NULL", (why, job.key)
        )


def _not_kept(home: Home, key: str, why: Refused) -> None:
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE saved_jobs SET reason = ? WHERE job_hash = ? AND state IS NULL",
            (f"{_NOT_ELIGIBLE} {why}", key),
        )


def _keep(home: Home, key: str, package: Package, task: Task, run_id: str) -> None:
    digest = skills.add_package(home, package, origin="saved")
    with home.db.tx() as tx:
        row = _row(tx, key)
        before = row["pending"] if row else None
        tx.execute(
            "UPDATE saved_jobs SET pending = ?, pending_run = ?, made_in = ? WHERE job_hash = ?",
            (digest, run_id, task.id, key),
        )
    _drop(home, key, before)


def settle(home: Home, task: Task, run_id: str, passed: bool, answered: bool) -> None:
    """After an engine run. What it saved waits for a yes if the run is proven, and else is gone.
    `answered`: the run ended well, so that having saved nothing was its choice."""
    asked = offered(home.db.read(), run_id)
    if asked is None:
        if passed:
            from_commands(home, task)
        return
    key = asked["key"]
    with home.db.tx() as tx:
        row = _row(tx, key)
        if row is None:
            return
        saved = row["pending"] if row["pending_run"] == run_id else None
        if not saved and not answered:
            return  # cut off, which says nothing
        done = len(proven(tx, home, Job(key, row["task_id"], _has_rule(tx, row["task_id"]))))
        tx.execute(
            "UPDATE saved_jobs SET tries = tries + 1, tried_proven = ?, pending = NULL,"
            " pending_run = NULL WHERE job_hash = ?",
            (done, key),
        )
        if saved and passed and saved != row["digest"]:
            _wait(tx, task, key, saved)
    _drop(home, key, saved, row["waiting"])
    _without_asking(home, key)
    if passed and not saved:  # asked and left none: the commands may still make one
        from_commands(home, task)


def _wait(tx: sqlite3.Connection, task: Task, key: str, digest: str) -> None:
    tx.execute("UPDATE saved_jobs SET waiting = ? WHERE job_hash = ?", (digest, key))
    text = (
        f"A script that could do {task.title!r} without a model waits for your yes:"
        f" `worker saved show {key[:8]}`"
    )
    notices.tell(tx, task.owner, "skill", text, task.id)


def _without_asking(home: Home, key: str) -> None:
    row = _row(home.db.read(), key)
    if asks(home) or row is None or not row["waiting"] or is_a_run():
        return
    try:
        _accept(home, key, row["waiting"])
    except Refused:
        return  # a file changed already: it waits, and the person is shown it as it is
    with home.db.tx() as tx:
        text = (
            "A saved script is used from now on, without asking, as you set it."
            f" `worker saved show {key[:8]}` shows it."
        )
        notices.tell(tx, row["owner"], "skill", text, row["task_id"])


def from_commands(home: Home, task: Task) -> None:
    """If the last proven runs ran the same commands, code makes the piece, with no model."""
    conn = home.db.read()
    job = job_of(conn, home, task)
    if isinstance(job, str) or inputs(conn, task)[1]:
        return
    row = _row(conn, job.key)
    if row and (row["waiting"] or row["state"] == "refused"):
        return
    if row and row["digest"] and not row["state"]:
        return
    found = proven(conn, home, job)[-_RUNS:]
    if len(found) < _RUNS or coming(conn, job) == 0 or rare(conn, job):
        return
    if blind(conn, task):
        _nothing_to_judge(home, task, job)
        return
    runs = [suggest._steps(conn, p.task_id, str(task.workspace)) for p in found]
    first = runs[0]
    if isinstance(first, str) or not first or any(r != first for r in runs):
        return
    steps = [_relative(argv, task.workspace) for argv in first]
    try:
        package = piece.make(
            _name(job.key),
            task.workspace,
            steps=steps,
            files={},
            does="The commands that the last runs ran.",
        )
    except pins.NotPinnable as error:
        with home.db.tx() as tx:
            _ensure(tx, task.owner, job)
        _not_kept(home, job.key, error)
        return
    except Refused:
        return
    if row and package.digest == row["digest"]:
        return  # these very bytes were stopped
    digest = skills.add_package(home, package, origin="saved")
    with home.db.tx() as tx:
        fresh = _ensure(tx, task.owner, job)
        if fresh["waiting"]:
            return
        tx.execute(
            "UPDATE saved_jobs SET made_in = ? WHERE job_hash = ?", (found[-1].task_id, job.key)
        )
        _wait(tx, task, job.key, digest)
    _without_asking(home, job.key)


def _relative(argv: Sequence[str], workspace: Path) -> list[str]:
    root = workspace.resolve()
    out = []
    for part in argv:
        path = Path(part)
        if path.is_absolute() and path.is_relative_to(root) and path != root:
            part = path.relative_to(root).as_posix()
        out.append(part)
    return out


# --- The person -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    key: str
    task_id: str
    title: str
    state: str  # "saved", "waiting for your yes", "not yet" or "no"
    reason: str
    digest: str | None
    waiting: str | None
    runs: int  # done by the script and proven
    saved_tokens: int | None  # an estimate: those runs times the median of the agent's own runs


def listing(home: Home) -> list[Entry]:
    """Every job that has or may get saved work: the schedules, what was saved, and one-off work
    that came back. Each task is read once, so the time grows with their number and no faster."""
    conn = home.db.read()
    tasks_ = life.select(conn, "t.owner = ? AND t.engine <> 'job'", (home.owner,))
    folder = cache(_folder)
    jobs: dict[str, tuple[Task, Job]] = {}  # of the newest task that stands for each
    times: dict[str, list[str]] = {}
    shown: list[str] = []
    found: dict[str, Entry] = {}
    kept_rows = {r["job_hash"]: r for r in conn.execute("SELECT * FROM saved_jobs")}
    saved_for = {r["task_id"] for r in kept_rows.values()}
    for task in sorted(tasks_, key=lambda t: t.created_at, reverse=True):
        job = job_of(conn, home, task, folder)
        if isinstance(job, str):
            if task.repeats:
                found[task.id] = Entry("", task.id, task.title, "no", job, None, None, 0, None)
            continue
        if job.task_id != task.id and job.schedule:
            times.setdefault(job.key, []).append(task.id)
            continue
        if not job.schedule:
            times.setdefault(job.key, []).append(task.id)
        if (
            task.repeats
            or task.id in saved_for
            or (task.parent_id is None and task.status == "done")
        ):
            shown.append(job.key)
            jobs.setdefault(job.key, (task, job))
    done: dict[str, list[Proven]] = {}
    for one in _proven_of(conn, "t.owner = ?", (home.owner,)):
        done.setdefault(one.task_id, []).append(one)
    ran_by_script = {
        str(r["task_id"]): int(r["runs"])
        for r in conn.execute(
            "SELECT r.task_id, count(DISTINCT r.id) AS runs FROM runs r"
            " JOIN proofs p ON p.run_id = r.id AND p.passed = 1 WHERE r.engine = ?"
            " GROUP BY r.task_id",
            (ENGINE,),
        )
    }
    for key in dict.fromkeys(shown):
        task, job = jobs[key]
        ids = times.get(key, [])
        agent = [one for i in ids for one in done.get(i, ())]
        runs = sum(ran_by_script.get(i, 0) for i in ids)
        if not (task.repeats or runs or len(agent) > 1 or key in kept_rows):
            continue
        found[key] = _entry(conn, home, task, job, kept_rows.get(key), agent, runs)
    return list(found.values())


def _entry(
    conn: sqlite3.Connection,
    home: Home,
    task: Task,
    job: Job,
    row: sqlite3.Row | None,
    done: Sequence[Proven],
    runs: int,
) -> Entry:
    median = _median(done)
    digest = row["digest"] if row else None
    waiting = row["waiting"] if row else None
    stopped = row["state"] if row else None
    if waiting:
        state, reason = "waiting for your yes", "Nothing waits for it: the agent goes on as before."
        if digest and not stopped:
            reason = "A new version waits; the one you said yes to is used meanwhile."
        elif digest and row and stopped == "suspended":
            reason = f"{row['reason']} A new version waits for your yes."
    elif digest and not stopped and (why := _unusable(home, digest)):
        state, reason = "not yet", f"The script is not run: {why}."
    elif digest and not stopped:
        state, reason = "saved", "It runs first, with no model."
        if row and row["reason"] == _SKIPPED:
            reason = f"{reason} {_SKIPPED}"
    elif stopped == "refused":
        state, reason = "no", "You said no."
    elif row and row["reason"].startswith(_NOT_ELIGIBLE):
        state, reason = "no", row["reason"]
    elif row and not digest and row["reason"] == _TODAY:
        state, reason = "not yet", row["reason"]
    elif stopped and not (stopped == "expired" and row and row["tries"]):
        state, reason = "not yet", row["reason"] if row else ""
    else:
        since = len(done) - (row["tried_proven"] if row else 0)
        tried = row["tries"] if row else 0
        seen = worth.Seen(len(done), coming(conn, job), median, tried, since, rare(conn, job))
        verdict = worth.judge(seen)
        state, reason = ("no" if verdict.answer == "no" else "not yet"), verdict.reason
        if verdict.answer == "make":
            reason = f"{reason} The next run is asked to save a script."
            if _needs_nothing(conn, done):
                state, reason = "no", "Its runs never needed a command or a write."
    if not enabled(home):
        reason = f"Saved work is switched off. {reason}"
    saved_tokens = None if median is None else median * runs
    return Entry(
        job.key, job.task_id, task.title, state, reason, digest, waiting, runs, saved_tokens
    )


def _unusable(home: Home, digest: str) -> str:
    """Why a script that had its yes will not be run all the same, or ""."""
    try:
        skill = skills.show(home, digest)
    except SkillError:
        return "it is not there any more"
    if why := skills.unusable(skill):
        return why
    if not skill.scripts_allowed:
        return "its scripts are not allowed to run"
    return "" if skills.intact(home, digest) else "its stored files were changed"


def find(home: Home, wanted: str) -> sqlite3.Row:
    """By the start of its key, or of its task's id."""
    rows = home.db.read().execute("SELECT * FROM saved_jobs WHERE owner = ?", (home.owner,))
    found = []
    for r in rows.fetchall():
        short = r["task_id"].removeprefix("task_")
        if r["task_id"] == wanted or (
            wanted and (r["job_hash"].startswith(wanted) or short.startswith(wanted))
        ):
            found.append(r)
    if len(found) != 1:
        raise NotFound("saved job")
    one: sqlite3.Row = found[0]
    return one


def _checks_shown(task: Task) -> list[str]:
    """What the checks can and cannot see, so that the person knows what a yes trusts."""
    lines = []
    for check in task.contract.checks:
        if isinstance(check, FileCheck) and check.contains is None:
            lines.append(f"only that the file {check.path} exists")
        elif isinstance(check, FileCheck):
            lines.append(f"that {check.path} contains {check.contains!r}")
        elif isinstance(check, CommandCheck):
            lines.append(f"that `{shlex.join(check.argv)}` exits with {check.expect_exit}")
        elif isinstance(check, HttpCheck):
            lines.append(f"that {check.url} answers {check.status}")
        elif isinstance(check, ReceiptCheck):
            lines.append(f"that {check.path} is a signed receipt")
    return lines


def _renew(home: Home, row: sqlite3.Row) -> str:
    """If a pinned file changed since the script was kept, keep it again with the files as they are
    now, to be asked about. Returns what is to be said about it."""
    digest = row["waiting"] or row["digest"]
    if not digest or row["state"] in ("refused", "expired"):
        return ""
    task = life.load(home.db.read(), row["task_id"])
    try:
        package = skills.stored(home, digest)
    except SkillError:
        return "The stored script is not as it was kept, so it is not run."
    manifest = piece.read(package)
    if manifest is None or not (why := piece.changed(task.workspace, manifest, package.files)):
        return ""
    files = {n: d.decode("utf-8") for n, d in package.files.items() if n != "SKILL.md"}
    try:
        fresh = piece.make(
            _name(row["job_hash"]),
            task.workspace,
            steps=manifest.steps,
            files=files,
            env=manifest.env,
            inputs=inputs(home.db.read(), task)[1],
            does=manifest.does,
        )
    except Refused as error:
        return f"{why}. It cannot be kept as it is now: {error}"
    new = skills.add_package(home, fresh, origin="saved")
    with home.db.tx() as tx:
        tx.execute("UPDATE saved_jobs SET waiting = ? WHERE job_hash = ?", (new, row["job_hash"]))
    if row["waiting"] != new:
        _drop(home, row["job_hash"], row["waiting"])
    return f"{why}. These are the files as they are now; your yes is asked for these."


def _network(workspace: Path, manifest: piece.Manifest, package: Package) -> bool:
    try:
        return pins.uses_network(workspace, manifest.steps, package.files)
    except pins.NotPinnable:
        return False  # it does not run as it is now, which the card says otherwise


def card(home: Home, wanted: str) -> dict[str, Any]:
    """Everything the person says yes to: the stored files, and each file of the folder that the
    commands run, as it is now."""
    note = _renew(home, find(home, wanted))
    row = find(home, wanted)
    conn = home.db.read()
    task = life.load(conn, row["task_id"])
    digest = row["waiting"] or row["digest"]
    shown: dict[str, Any] = {
        "key": row["job_hash"],
        "title": task.title,
        "digest": digest,
        "waiting": bool(row["waiting"]),
        "stopped": row["state"],
        "reason": note or row["reason"],
        "folder": str(task.workspace),
        "checks": _checks_shown(task),
        "weak": all(isinstance(c, FileCheck) and c.contains is None for c in task.contract.checks),
    }
    if not digest:
        return shown
    package = skills.stored(home, digest)
    manifest = piece.read(package)
    if manifest is None:
        raise Refused("The stored script cannot be read.")
    shown |= {
        "does": manifest.does,
        "commands": [shlex.join(argv) for argv in manifest.steps],
        "network": _network(task.workspace, manifest, package),
        "env": list(manifest.env),
        "inputs": list(manifest.inputs),
        "files": {
            name: data.decode("utf-8") for name, data in package.files.items() if name != "SKILL.md"
        },
        "reads": [name for name, _ in manifest.reads],
        "pinned": [pins.shown(task.workspace, name, sha) for name, sha in manifest.reads],
        "findings": [
            f"{f.severity} {f.path}:{f.line} {f.message}"
            for f in skills.show(home, digest).findings
        ],
    }
    return shown


def yes(home: Home, wanted: str, digest: str) -> None:
    """The person's yes for exactly these bytes."""
    need_person()
    row = find(home, wanted)
    if len(digest) < SHORTEST_DIGEST:
        raise Refused(f"Give at least {SHORTEST_DIGEST} characters of the digest that was shown.")
    if not row["waiting"] or not row["waiting"].startswith(digest):
        raise Refused("These are not the bytes that wait now. Look at them again.")
    _accept(home, row["job_hash"], row["waiting"])


def _accept(home: Home, key: str, digest: str) -> None:
    package = skills.stored(home, digest)
    manifest = piece.read(package)
    row = _row(home.db.read(), key)
    if manifest is None or row is None:
        raise Refused("The stored script cannot be read.")
    task = life.load(home.db.read(), row["task_id"])
    if why := piece.changed(task.workspace, manifest, package.files):
        raise Refused(f"{why}. Look at it again.")
    skill = skills.show(home, digest)
    if skill.status == "suspended":
        skills.restore(home, digest, "you said yes to it again")
    skills.approve(home, digest, activate=False)
    skills.allow_scripts(home, digest)
    with home.db.tx() as tx:
        row = _row(tx, key)
        if row is None or row["waiting"] != digest:
            raise Refused("It changed while you looked. Look again.")
        tx.execute(
            "UPDATE saved_jobs SET digest = ?, waiting = NULL, state = NULL, reason = '',"
            " recent = '', used_at = NULL, made_at = ? WHERE job_hash = ?",
            (digest, clock.stamp(), key),
        )
    _drop(home, key, row["digest"])


def no(home: Home, wanted: str) -> None:
    """No to what waits. The one in use, if there is one, stays. With nothing waiting: stop."""
    need_person()
    row = find(home, wanted)
    if row["waiting"] and row["digest"] and not row["state"]:
        with home.db.tx() as tx:
            tx.execute(
                "UPDATE saved_jobs SET waiting = NULL WHERE job_hash = ?", (row["job_hash"],)
            )
        _drop(home, row["job_hash"], row["waiting"])
    else:
        off(home, wanted)


def off(home: Home, wanted: str) -> None:
    """This job is done by its engine from now on."""
    need_person()
    row = find(home, wanted)
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE saved_jobs SET state = 'refused', waiting = NULL, reason = 'You said no.'"
            " WHERE job_hash = ?",
            (row["job_hash"],),
        )
    _drop(home, row["job_hash"], row["waiting"])


def again(home: Home, wanted: str) -> None:
    """Take back a no: the rule may save work for this job again. The old script is let go, so that
    the same one asks for a yes again."""
    need_person()
    row = find(home, wanted)
    if row["state"] != "refused":
        return
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE saved_jobs SET state = NULL, digest = NULL, waiting = NULL, tries = 0,"
            " recent = '', reason = 'Taken back.' WHERE job_hash = ?",
            (row["job_hash"],),
        )
    _drop(home, row["job_hash"], row["digest"])


def forget_rows(tx: sqlite3.Connection, where: str) -> list[str]:
    """Take out the pieces of jobs that are forgotten. Returns the digests whose files must go."""
    rows = tx.execute(f"SELECT digest, waiting, pending FROM saved_jobs WHERE {where}").fetchall()  # noqa: S608
    gone = [d for r in rows for d in r if d]
    tx.execute(f"DELETE FROM saved_jobs WHERE {where}")  # noqa: S608
    return [d for d in dict.fromkeys(gone) if skills.discard(tx, d)]
