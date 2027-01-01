"""What each model did here, from stored runs and proofs. No model is called.

A count is for one kind of work in one folder. It is taken from the **first try** of a task: whoever
comes second gets the tasks that were too hard for the first. What a model did after another one's
failed try is therefore a count of its own.

These are counts, not promises. Below `ENOUGH` tries nothing is concluded from them.
"""

from __future__ import annotations

import os
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..home import Home
from ..store.db import parse_time
from . import jobs, models

ENOUGH = 20


@dataclass(frozen=True)
class Try:
    """One run of a task that a model did. Runs that were cut off are none, but may have cost."""

    run_id: str
    task_id: str
    task_class: str
    folder: Path
    engine: str
    model: str | None  # as it said, or as it was asked for
    said: bool  # whether the engine told us which model answered
    asked: str | None
    named: bool  # the person chose the engine or the model, so it is no draw
    apart: bool  # it belongs to a bot or has full access, where no cheaper model tries first
    mixed: bool
    pick: models.Pick
    choice_id: str | None
    cut_off: bool
    running: bool
    first: bool
    passed: bool | None  # None: nobody has judged it
    cost: int | None  # micro-dollars; None is unknown
    tokens: tuple[int, int, int]  # input, of these from the cache, output
    at: datetime
    closed: bool  # the task has ended
    judged: datetime | None = None  # when it was, at first

    @property
    def label(self) -> str:
        return models.arm(self.engine, self.model)

    @property
    def counts(self) -> bool:
        return self.first and not self.mixed and self.passed is not None


def tries(
    conn: sqlite3.Connection, home: Home, owner: str, task_class: str | None = None
) -> list[Try]:
    """Oldest first."""
    rows = conn.execute(
        f"SELECT r.id, r.task_id, t.task_class, t.workspace, t.parent_id, r.engine, r.usage,"  # noqa: S608
        f" {models.SAID} AS said, coalesce(m.asked, t.model) AS asked, r.model, r.status,"
        " t.engine <> 'auto' OR t.model IS NOT NULL AS named, coalesce(m.mixed, 0) AS mixed,"
        " t.bot_id IS NOT NULL OR t.access = 'full' AS apart,"
        " coalesce(m.pick, 'usual') AS pick, m.choice_id,"
        f" {models.CUT_OFF.format(r='r')} AS cut, r.cost_microusd AS cost, r.started_at AS at,"
        " t.status IN ('done','failed','cancelled','expired') AS closed,"
        " coalesce(json_extract(r.usage, '$.input_tokens'), 0) AS tokens_in,"
        " coalesce(json_extract(r.usage, '$.cached_tokens'), 0) AS tokens_cached,"
        " coalesce(json_extract(r.usage, '$.output_tokens'), 0) AS tokens_out,"
        " (SELECT max(w.passed) FROM proofs p JOIN rewards w ON w.proof_id = p.id"
        "   WHERE p.run_id = r.id AND p.task_id = t.id AND w.arm_kind = 'engine') AS passed,"
        " (SELECT min(created_at) FROM proofs WHERE run_id = r.id AND task_id = t.id) AS judged"
        " FROM runs r JOIN tasks t ON t.id = r.task_id LEFT JOIN run_models m ON m.run_id = r.id"
        " WHERE t.owner = ? AND r.engine <> ? AND (? IS NULL OR t.task_class = ?) ORDER BY r.rowid",
        (owner, jobs.JOB, task_class, task_class),
    ).fetchall()
    folders: dict[str, Path] = {}
    begun: set[str] = set()
    found = []
    for r in rows:
        task_id = r["task_id"]
        if task_id not in folders:
            folders[task_id] = folder_of(conn, home, r["workspace"], r["parent_id"])
        first = task_id not in begun
        if not r["cut"]:
            begun.add(task_id)
        if r["engine"] == "saved":  # a try, so the next is no first one, and of no model
            continue
        found.append(
            Try(
                run_id=r["id"],
                task_id=task_id,
                task_class=r["task_class"],
                folder=folders[task_id],
                engine=r["engine"],
                model=r["said"] or r["asked"] or r["model"],
                said=r["said"] is not None and models.kind(r["engine"]) != "codex",
                asked=r["asked"],
                named=bool(r["named"]),
                apart=bool(r["apart"]),
                mixed=bool(r["mixed"]),
                pick=r["pick"],
                choice_id=r["choice_id"],
                cut_off=bool(r["cut"]),
                running=r["status"] == "running",
                first=first and not r["cut"],
                passed=None if r["passed"] is None else bool(r["passed"]),
                cost=r["cost"],
                tokens=(r["tokens_in"], r["tokens_cached"], r["tokens_out"]),
                at=parse_time(r["at"]),
                closed=bool(r["closed"]),
                judged=parse_time(r["judged"]) if r["judged"] else None,
            )
        )
    return found


def folder_of(conn: sqlite3.Connection, home: Home, workspace: str, parent: str | None) -> Path:
    """The person's folder that this work is for. A subtask may work in a copy we made of it."""
    ours = home.path / "worktrees"
    folder = Path(workspace)
    while parent is not None and folder.is_relative_to(ours):
        row = conn.execute(
            "SELECT workspace, parent_id FROM tasks WHERE id = ?", (parent,)
        ).fetchone()
        folder, parent = Path(row["workspace"]), row["parent_id"]
    return folder


def place(folder: Path) -> str:
    """The same text for the same folder, however it was typed."""
    return os.path.normcase(folder)


@dataclass(frozen=True)
class Line:
    """One model on one kind of work in one folder."""

    task_class: str
    folder: Path
    engine: str
    model: str | None
    said: bool
    proven: int  # first tries
    tried: int
    named: int  # of these, how many the person gave to this model by name
    after_proven: int  # after another model's failed try
    after_tried: int
    spent: int  # known cost of the first tries
    spent_on_failed: int
    unknown: int  # first tries of unknown cost

    @property
    def label(self) -> str:
        return models.arm(self.engine, self.model)

    @property
    def enough(self) -> bool:
        return self.tried >= ENOUGH

    @property
    def per_proven(self) -> int | None:
        """What one proven task cost, failed first tries included. None: unknown, or none proven."""
        return None if self.unknown or not self.proven else round(self.spent / self.proven)


def lines(home: Home, owner: str) -> list[Line]:
    return count(tries(home.db.read(), home, owner))


def count(found: Sequence[Try]) -> list[Line]:
    first: dict[tuple[str, str, str], list[Try]] = defaultdict(list)
    after: dict[tuple[str, str, str], dict[str, bool]] = defaultdict(dict)
    seen: dict[tuple[str, str, str], Try] = {}
    failed: dict[str, set[str]] = defaultdict(set)  # by task, the models that tried in vain
    for one in found:
        if one.passed is None or one.mixed:
            continue
        key = (one.task_class, place(one.folder), one.label)
        seen.setdefault(key, one)
        if one.first:
            first[key].append(one)
        elif failed[one.task_id] - {one.label}:
            after[key][one.task_id] = after[key].get(one.task_id, False) or one.passed
        if not one.passed:
            failed[one.task_id].add(one.label)
    made = []
    for key, one in seen.items():
        mine, later = first[key], after[key]
        if not mine and not later:
            continue
        made.append(
            Line(
                task_class=one.task_class,
                folder=one.folder,
                engine=one.engine,
                model=one.model,
                said=one.said,
                proven=sum(t.passed is True for t in mine),
                tried=len(mine),
                named=sum(t.named for t in mine),
                after_proven=sum(later.values()),
                after_tried=len(later),
                spent=sum(t.cost or 0 for t in mine),
                spent_on_failed=sum(t.cost or 0 for t in mine if not t.passed),
                unknown=sum(t.cost is None for t in mine),
            )
        )
    return sorted(made, key=lambda x: (x.task_class, place(x.folder), -x.tried, x.label))
