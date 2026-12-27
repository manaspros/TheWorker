"""Which ended tasks could be done again by another model, as a test. Nothing is done again yet.

This only counts, so that a person can see whether building it would be worth something. A task
could be done again if its start is known: a git folder without uncommitted changes, so that a
commit id is all there is to keep. No file is copied. It is an upper limit, because nobody has
tried it: a check may need a file that git ignores.
"""

from __future__ import annotations

import logging
import sqlite3
import subprocess
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from ..home import Home
from ..types import CommandCheck, FileCheck
from . import cheaper, choices, clock, git, life
from .errors import Refused
from .life import OPEN, Task
from .model_counts import Try, folder_of, place, tries

_log = logging.getLogger(__name__)

STORE = 10  # such tasks in 30 days at one kind of work in one folder: then keeping them is worth it
REPLAY = 20  # such tasks there in all: then doing them again is
HARD = 10  # tasks in 90 days that the usual model did not prove in two tries
RESCUES = 20  # and under half of them proven: then an undo in the person's folder is worth it


def _by_itself(task: Task) -> str | None:
    """What the task alone says, before anything runs."""
    if task.bot_id is not None:
        return "it belongs to a bot, with that bot's connections"
    if task.access == "full":
        return "it had full access"
    if not task.contract.checks or not all(
        isinstance(c, CommandCheck | FileCheck) for c in task.contract.checks
    ):
        return "a command or a file did not decide alone whether it was done"
    if task.parent_id is not None:
        return "it is a part of another task"
    return None


def note_start(home: Home, task: Task) -> None:
    """Before the first run of a task: the commit it starts from. A fault in here never stops the
    run: then the start is not known, which is what the count says."""
    try:
        _note_start(home, task)
    except Exception:
        _log.exception("could not note where task %s starts", task.id)


def _note_start(home: Home, task: Task) -> None:
    known = home.db.read().execute(
        "SELECT 1 FROM task_starts WHERE task_id = ? UNION ALL SELECT 1 FROM runs"
        " WHERE task_id = ? AND status <> 'running' LIMIT 1",
        (task.id, task.id),
    )
    if known.fetchone() is not None or _by_itself(task) is not None:
        return
    commit, why = _commit(task.workspace)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT OR IGNORE INTO task_starts(task_id, commit_id, why_not) VALUES (?,?,?)",
            (task.id, commit, why),
        )


def _commit(folder: Path) -> tuple[str | None, str | None]:
    try:
        repo = git.find(folder)
        if repo is None:
            return None, "its folder is not in a git repository"
        code, head, _ = git.run(repo.top, "rev-parse", "--verify", "--quiet", "HEAD")
        if code != 0:
            return None, "its git repository had no commit"
        status = ("status", "--porcelain", "--ignore-submodules=dirty")
        code, changes, _ = git.run(repo.top, "--no-optional-locks", *status)
        if code != 0:
            return None, "git could not look at its folder"
        if changes:
            return None, "its folder had changes that were not committed when it began"
        return head, None
    except (Refused, RuntimeError, OSError, subprocess.SubprocessError):
        return None, "git could not look at its folder"


@dataclass(frozen=True)
class Count:
    ended: int
    possible: int
    left_out: dict[str, int]  # by reason, the most frequent first; with `possible` all that ended


@dataclass(frozen=True)
class Later:
    """Something that is not built, and the number at which it would be worth building."""

    what: str
    now: int
    wanted: int


def why_not(conn: sqlite3.Connection, task: Task, mine: Sequence[Try]) -> str | None:
    """One reason why this ended task could not be done again, or None if it could."""
    if reason := _by_itself(task):
        return reason
    if not [t for t in mine if not t.cut_off]:
        return "no model worked on it"
    if not any(t.passed for t in mine):
        return "it was never proven, so nobody knows whether it can be done"
    row = conn.execute(
        "SELECT commit_id, why_not FROM task_starts WHERE task_id = ?", (task.id,)
    ).fetchone()
    if row is None:
        return "how its folder was when it began is not known"
    return row["why_not"]  # type: ignore[no-any-return]


def count(home: Home, owner: str) -> Count:
    return _look(home, owner)[0]


def _look(home: Home, owner: str) -> tuple[Count, list[tuple[Task, Path]], list[Try]]:
    conn = home.db.read()
    all_ = tries(conn, home, owner)
    by_task: dict[str, list[Try]] = defaultdict(list)
    for one in all_:
        by_task[one.task_id].append(one)
    reasons: Counter[str] = Counter()
    possible = []
    ended = life.select(conn, f"t.owner = ? AND t.status NOT IN {OPEN}", (owner,))
    for task in ended:
        reason = why_not(conn, task, by_task[task.id])
        if reason is None:
            folder = folder_of(conn, home, str(task.workspace), task.parent_id)
            possible.append((task, folder))
        else:
            reasons[reason] += 1
    return Count(len(ended), len(possible), dict(reasons.most_common())), possible, all_


def numbers(home: Home, owner: str) -> tuple[Count, list[Later]]:
    """The count, and how far what is not built yet is from being worth it."""
    found, possible, all_ = _look(home, owner)
    now = clock.now()
    at: dict[tuple[str, str], int] = Counter()
    lately: dict[tuple[str, str], int] = Counter()
    for task, folder in possible:
        key = (task.task_class, place(folder))
        at[key] += 1
        lately[key] += now - task.updated_at < timedelta(days=30)
    later = [
        Later(
            "keep how such tasks began and ended (tasks in 30 days, one kind of work, one folder)",
            max(lately.values(), default=0),
            STORE,
        ),
        Later(
            "let another model do them again as a test (tasks in one kind of work and folder)",
            max(at.values(), default=0),
            REPLAY,
        ),
        Later(
            "a dearer model as the last step (tasks in 90 days that two tries did not prove)",
            _hard([t for t in all_ if now - t.at < timedelta(days=90)]),
            HARD,
        ),
        Later(
            "offer to undo a failed first try in your folder (tasks where the usual model had to go"
            " on; worth it if it then proves under half)",
            len({t.task_id for t in all_ if t.pick == "after" and t.passed is not None}),
            RESCUES,
        ),
    ]
    return found, later


def _hard(found: Sequence[Try]) -> int:
    """Tasks that one model tried twice without a proof."""
    failed: Counter[tuple[str, str]] = Counter()
    proven: set[tuple[str, str]] = set()
    for one in found:
        key = (one.task_id, one.label)
        if one.passed and failed[key] < 2:
            proven.add(key)
        elif one.passed is False:
            failed[key] += 1
    return len(
        {task for (task, label), n in failed.items() if n >= 2 and (task, label) not in proven}
    )


def trials(home: Home, owner: str) -> tuple[int, float | None]:
    """How many trials a person began, and what they saved in all, in micro-dollars. None when that
    is not known for one of them."""
    conn = home.db.read()
    began = [c for c in choices.all_(conn, owner) if c.status in ("yes", "stopped")]
    saved = 0.0
    for choice in began:
        found = choices.account(conn, home, choice)
        if found.limit.unit != "money" or found.tally.usual_tries < cheaper.PRICED:
            return len(began), None
        saved -= found.lost
    return len(began), saved
