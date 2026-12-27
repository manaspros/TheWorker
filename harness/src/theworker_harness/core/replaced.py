"""A job that replaced an agent schedule: do its first runs leave what the agent left?

Code compares and calls no model. What the agent left is the files that its checks name and its
last proven runs wrote, as they are when the job is made. A run of the job is the same when it ends
with exit code 0 and writes each of these files with the same content; dates, times and durations
in them do not count. What this finds is said in the history of the job and once as a notice. It
never stops or changes a job.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from ..home import Home
from ..store.events import emit
from . import jobs, life, notices, renewed
from .life import Task
from .workspace import inside

REPLACES, COMPARED = "job.replaces", "job.compared"
RUNS = 3  # of the job that are compared
_PROVEN = 5  # of the agent schedule, as `suggest` looks at them
_LARGEST = 32 * 2**20  # bytes of a file that are compared
_SHOWN = 5  # names of files


def note(home: Home, job_id: str, agent_id: str) -> None:
    """Right after the job is made: what the agent schedule `agent_id` left, or why that cannot
    be told."""
    conn = home.db.read()
    job = life.load(conn, job_id, home.owner)
    agent = life.load(conn, agent_id, home.owner)
    runs = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM tasks WHERE parent_id = ? AND status = 'done' AND engine <> ?"
            " ORDER BY rowid DESC LIMIT ?",
            (agent.id, jobs.JOB, _PROVEN),
        )
    ]
    files: dict[str, str] = {}
    why = ""
    names = sorted({name for run in runs for name in renewed.made(conn, run)})
    if job.workspace.resolve() != agent.workspace.resolve():
        why = "the job works in another folder"
    elif not names:
        why = "no file that the agent's last proven runs wrote is known"
    else:
        seen = renewed._look(job.workspace, names)
        left = _as_left(conn, runs)
        for name in names:
            if name in left and seen.get(name) != left[name]:
                why = f"{name} was changed since the agent's last run that wrote it"
                break
            digest = _digest(job, name)
            if digest is None:
                why = f"{name} is not there any more, or too large to compare"
                break
            files[name] = digest
    data = {"of": agent.id, "files": files, "why": why}
    with home.db.tx() as tx:
        emit(tx, home.owner, REPLACES, data, task_id=job.id)


def _as_left(conn: sqlite3.Connection, runs: list[str]) -> dict[str, str]:
    """Size and time of each file, as the newest of these runs left it."""
    left: dict[str, str] = {}
    for run in runs:  # the newest first
        for row in conn.execute(
            "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq DESC",
            (run, renewed.MADE),
        ):
            for name, seen in json.loads(row["data"]).get("seen", {}).items():
                left.setdefault(name, seen)
    return left


def _digest(task: Task, name: str) -> str | None:
    try:
        path = inside(task.workspace, name)
        if path.stat().st_size > _LARGEST:
            return None
        raw = path.read_bytes()
    except (OSError, ValueError):
        return None
    if b"\0" not in raw:
        raw = jobs._NOISE.sub("", raw.decode("utf-8", "replace").replace("\r\n", "\n")).encode()
    return hashlib.sha256(raw).hexdigest()


def before(home: Home, task: Task) -> dict[str, Any] | None:
    """Before the commands run: what to compare this run with, and how the files are now. None
    when this run is not one that is compared."""
    conn = home.db.read()
    sid = task.parent_id or task.id
    row = conn.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ?", (sid, REPLACES)
    ).fetchone()
    if row is None:
        return None
    done, told = conn.execute(
        "SELECT count(*), coalesce(max(json_extract(data, '$.told')), 0) FROM events WHERE type = ?"
        " AND json_extract(data, '$.job') = ?",
        (COMPARED, sid),
    ).fetchone()
    if done >= RUNS:
        return None
    base: dict[str, Any] = json.loads(row["data"])
    seen = renewed._look(task.workspace, base["files"])
    return base | {"job": sid, "run": done + 1, "told": bool(told), "seen": seen}


def after(
    home: Home, task: Task, base: dict[str, Any], code: int | None, passed: bool
) -> dict[str, Any]:
    """After the commands and checks ran: what is found, to be stored with `store`."""
    files = list(base["files"])
    named = ", ".join(files[:_SHOWN]) + (" and more" if len(files) > _SHOWN else "")
    problems = []
    why = base["why"]
    if not why and code is None:
        why = "the command of the job did not run"
    if not why:
        now = renewed._look(task.workspace, files)
        for name in files:
            if name not in now:
                problems.append(f"{name} is missing")
            elif now[name] == base["seen"].get(name):
                problems.append(f"{name} was not written")
            elif _digest(task, name) != base["files"][name]:
                problems.append(f"{name} has other content")
        if code != 0:
            problems.append(f"it exited with {code}, and the agent's runs were proven")
        elif not passed:
            problems.append("its checks did not pass")
    if why:
        found = f"it cannot be compared, because {why}."
    elif problems:
        found = f"it differs: {'; '.join(problems[:_SHOWN])}."
    else:
        found = f"the same files ({named}) and exit code 0."
    return {
        "job": base["job"],
        "text": f"Run {base['run']} of {RUNS} compared with what the agent left: {found}",
        "found": "cannot" if why else "differs" if problems else "same",
        "run": base["run"],
        "told": base["told"],
        "named": named,
        "detail": found,
    }


def store(tx: sqlite3.Connection, task: Task, run_id: str | None, found: dict[str, Any]) -> None:
    """One notice for the job: at the first run that is not the same, else after the last."""
    tell = not found["told"] and (found["found"] != "same" or found["run"] == RUNS)
    if tell:
        title = f"The job {task.title!r} replaced an agent schedule."
        said = {
            "same": f"Its first {RUNS} runs match what the agent left: {found['named']}.",
            "differs": f"Compared with what the agent left, {found['detail']}",
            "cannot": f"Its runs cannot be compared with what the agent left: {found['detail']}",
        }[found["found"]]
        history = f"`worker schedule history {found['job'][:12]}`"
        text = f"{title} {said} The job goes on as it is. {history}"
        notices.tell(tx, task.owner, "schedule", text, task.id)
    data = {key: found[key] for key in ("job", "text", "found")} | {
        "told": int(tell or found["told"])
    }
    emit(tx, task.owner, COMPARED, data, task_id=task.id, run_id=run_id)
