"""Where the tokens went (docs/USAGE.md).

Everything here is read from what is stored already: runs, the searches inside them, questions
between agents, and the amounts that forgotten work leaves. Each token is in exactly one record, so
any grouping adds up to the same total. What an engine did not report is counted as such and is
never a zero. Money is summed only where it is known.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..home import Home
from ..store.db import parse_time, stamp
from . import claim_log, clock, jobs
from .draft_log import drafts
from .errors import Refused

BY = ("task", "schedule", "purpose", "engine", "model", "folder")
UNREPORTED = "not reported"
FIRST = "first try"
REPEAT = "repeat after failed checks"
GOES_ON = "continued"
NEEDLESS = "needless run"
JOB = "job (no model)"
CHAT = "chat"
SEARCH = "searching"
ASKS = "questions between agents"
FORGOTTEN = "forgotten work"
MEASURING = "measuring skills"
DRAFTING = "drafting checks"
_MOST_DAYS = 400
_UNWRITTEN = "schedule.unwritten"


@dataclass(frozen=True)
class Record:
    at: datetime
    purpose: str
    tokens: int  # input and output
    cached: int
    reported: bool  # False: the tokens are not a measurement
    microusd: int | None  # None: unknown
    runs: int  # 1 for a run or a question; 0 for a part of one
    engine: str
    model: str
    task: str
    schedule: str
    folder: str
    running: bool = False  # at work, so it has not said yet


@dataclass(frozen=True)
class Row:
    name: str
    runs: int = 0
    tokens: int = 0  # what was reported
    cached: int = 0
    unreported: int = 0  # ended runs that did not report
    running: int = 0  # runs at work that have not reported yet
    microusd: int = 0  # what is known
    unpriced: int = 0  # runs of unknown cost


def zone(name: str | None) -> tzinfo | None:
    """None: this computer's own zone."""
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise Refused(f"{name!r} is not a time zone. Use a name such as Europe/London.") from error


def day_of(at: datetime, where: tzinfo | None) -> date:
    return at.astimezone(where).date()


def midnight(day: date, where: tzinfo | None) -> datetime:
    local = datetime(day.year, day.month, day.day)
    return local.astimezone() if where is None else local.replace(tzinfo=where)


def _sum(rows: Iterable[Record], name: str) -> Row:
    found = list(rows)
    return Row(
        name,
        runs=sum(r.runs for r in found),
        tokens=sum(r.tokens for r in found),
        cached=sum(r.cached for r in found),
        unreported=sum(r.runs for r in found if not r.reported and not r.running),
        running=sum(r.runs for r in found if not r.reported and r.running),
        microusd=sum(r.microusd or 0 for r in found),
        unpriced=sum(r.runs for r in found if r.microusd is None),
    )


def grouped(records: Sequence[Record], key: Callable[[Record], str]) -> list[Row]:
    """The most tokens first; then the most runs, so that jobs are listed with their count."""
    found: dict[str, list[Record]] = {}
    for record in records:
        found.setdefault(key(record), []).append(record)
    rows = [_sum(rs, name) for name, rs in found.items()]
    return sorted(rows, key=lambda r: (-r.tokens, -r.unreported, -r.runs, r.name))


def report(
    home: Home, owner: str | None, *, days: int = 7, by: str = "purpose", tz: str | None = None
) -> dict[str, object]:
    """The last `days` days, today included, as the page and `--json` show them."""
    if by not in BY:
        raise Refused(f"Group by one of: {', '.join(BY)}.")
    if not 1 <= days <= _MOST_DAYS:
        raise Refused(f"Days must be from 1 to {_MOST_DAYS}.")
    where = zone(tz)
    today = day_of(clock.now(), where)
    first = today - timedelta(days=days - 1)
    records = load(home, owner, midnight(first, where))
    per_day: dict[date, list[Record]] = {first + timedelta(days=i): [] for i in range(days)}
    for record in records:
        per_day.setdefault(min(max(day_of(record.at, where), first), today), []).append(record)
    return {
        "days": [
            {"date": d.isoformat()} | asdict(_sum(rs, "")) for d, rs in sorted(per_day.items())
        ],
        "by": by,
        "rows": [asdict(r) for r in grouped(records, lambda r: str(getattr(r, by)))],
        "total": asdict(_sum(records, "total")),
        "jobs": sum(r.runs for r in records if r.purpose == JOB),
    }


# --- Reading --------------------------------------------------------------------------------------


def load(home: Home, owner: str | None, since: datetime) -> list[Record]:
    """Everything stored that used a model, or ran a job, from `since` on. `owner` None: all."""
    conn = home.db.read()
    start = stamp(since.astimezone(UTC))
    schedules = _Schedules(conn)
    return [
        *_runs(conn, owner, start, schedules),
        *_asks(conn, owner, start, schedules),
        *_measures(conn, owner, start, schedules),
        *_drafts(conn, owner, start),
        *_forgotten(conn, owner, start),
    ]


class _Schedules:
    """The schedule above a task, if there is one, and the titles."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.tasks = {
            r["id"]: r
            for r in conn.execute(
                "SELECT id, parent_id, title, workspace, owner, contract_hash, status FROM tasks"
            )
        }
        self.repeating = {
            r[0] for r in conn.execute("SELECT DISTINCT task_id FROM wakes WHERE rule IS NOT NULL")
        }
        titles = Counter(self.tasks[t]["title"] for t in self.repeating if t in self.tasks)
        self.twice = {title for title, count in titles.items() if count > 1}

    def above(self, task_id: str | None) -> str | None:
        seen = set()
        while task_id in self.tasks and task_id not in seen:
            if task_id in self.repeating:
                return task_id
            seen.add(task_id)
            task_id = self.tasks[task_id]["parent_id"]
        return None

    def names(self, task_id: str | None) -> tuple[str, str]:
        """(task, schedule). An occurrence is named as its schedule, which is what comes back."""
        schedule = self.above(task_id)
        named = self.tasks[schedule]["title"] if schedule else "no schedule"
        if schedule and named in self.twice:
            named = f"{named} ({schedule[:13]})"
        if task_id is None or task_id not in self.tasks:
            return "no task", named
        shown = schedule if self.tasks[task_id]["parent_id"] == schedule and schedule else task_id
        return f"{self.tasks[shown]['title']} ({shown[:13]})", named


def _usage(raw: str | None) -> tuple[int, int, bool]:
    found = json.loads(raw or "{}")
    tokens = int(found.get("input_tokens", 0)) + int(found.get("output_tokens", 0))
    return tokens, int(found.get("cached_tokens", 0)), bool(found.get("known", True))


def _runs(
    conn: sqlite3.Connection, owner: str | None, start: str, schedules: _Schedules
) -> list[Record]:
    rows = conn.execute(
        "SELECT r.*, coalesce(t.owner, c.owner) AS owner, c.title AS chat_title,"
        " coalesce(t.workspace, c.workspace) AS folder FROM runs r"
        " LEFT JOIN tasks t ON t.id = r.task_id LEFT JOIN chats c ON c.id = r.chat_id"
        " WHERE r.started_at >= ? AND (? IS NULL OR coalesce(t.owner, c.owner) = ?)"
        " ORDER BY r.rowid",
        (start, owner, owner),
    ).fetchall()
    searches = _searches(conn, "r.started_at >= ?", start)
    purposes = _Purposes(conn, schedules)
    found = []
    for r in rows:
        tokens, cached, known = _usage(r["usage"])
        cost = r["cost_microusd"]
        # No count at all: zeros of a run at work, or of an engine that says nothing.
        reported = known and (tokens > 0 or cost is not None)
        if r["chat_id"]:
            task, schedule = f"chat: {r['chat_title']} ({r['chat_id'][:13]})", "no schedule"
            purpose = CHAT
        else:
            task, schedule = schedules.names(r["task_id"])
            purpose = purposes.of(r)
        base = Record(
            at=parse_time(r["started_at"]),
            purpose=purpose,
            tokens=tokens,
            cached=cached,
            reported=reported,
            microusd=cost,
            runs=1,
            engine=r["engine"],
            model=r["model"] or ("no model" if r["engine"] == jobs.JOB else UNREPORTED),
            task=task,
            schedule=schedule,
            folder=r["folder"] or UNREPORTED,
            running=r["status"] == "running",
        )
        # The searches of a run are inside its totals. They are taken out, not added.
        (used, kept, spent), more = _within(r, tokens, searches.get(r["id"], {}))
        if any(more):
            extra = replace(base, purpose=SEARCH, tokens=more[0], cached=more[1], runs=0)
            cost_of = None if cost is None and not more[2] else more[2]
            found.append(replace(extra, model=UNREPORTED, reported=True, microusd=cost_of))
        if reported:  # a run that ended without a count cannot hold what its search said
            used, kept = min(used, tokens), min(kept, cached)
            spent = spent if cost is None else min(spent, cost)
        if used or spent:
            rest = None if cost is None else max(0, cost - spent)
            left, cold = max(0, tokens - used), max(0, cached - kept)
            found.append(replace(base, tokens=left, cached=cold, microusd=rest))
            part = replace(base, purpose=SEARCH, tokens=used, cached=kept, runs=0, model=UNREPORTED)
            found.append(replace(part, microusd=None if cost is None and not spent else spent))
        else:
            found.append(base)
    return found


_Spent = tuple[int, int, int]  # tokens, cached tokens, money


def _searches(conn: sqlite3.Connection, where: str, value: str) -> dict[str, dict[bool, _Spent]]:
    """Run to what a second model used to search for it, by whether the run added that to its own
    total."""
    rows = conn.execute(
        "SELECT e.run_id, coalesce(json_extract(e.data, '$.counted'), 0) AS counted,"  # noqa: S608
        " sum(coalesce(json_extract(e.data, '$.input_tokens'), 0)"
        "   + coalesce(json_extract(e.data, '$.output_tokens'), 0)) AS tokens,"
        " sum(coalesce(json_extract(e.data, '$.cached_tokens'), 0)) AS cached,"
        " sum(coalesce(json_extract(e.data, '$.cost_microusd'), 0)) AS cost"
        " FROM events e JOIN runs r ON r.id = e.run_id"
        f" WHERE e.type = 'finding' AND {where} GROUP BY e.run_id, counted",
        (value,),
    )
    found: dict[str, dict[bool, _Spent]] = {}
    for r in rows:
        spent = (r["tokens"], r["cached"], r["cost"])
        found.setdefault(r["run_id"], {})[bool(r["counted"])] = spent
    return found


def _ended_by_itself(run: sqlite3.Row) -> bool:
    """Whether the run stored its own end, which adds the searches it could not count
    (`with_searches`). One closed from outside, lost or cancelled, never got there."""
    if run["status"] == "cancelled":
        return run["summary"] not in (None, "TheWorker was stopped.")
    return run["status"] not in ("lost", "running")


def _within(run: sqlite3.Row, tokens: int, found: dict[bool, _Spent]) -> tuple[_Spent, _Spent]:
    """What of a run's searches is inside its total, and what is beside it."""
    counted, other = found.get(True, (0, 0, 0)), found.get(False, (0, 0, 0))
    none = (0, 0, 0)
    ended = _ended_by_itself(run)
    inside, beside = (_plus(counted, other), none) if ended else (counted, other)
    # A run that was stopped has the count of before: a search larger than that is not in it.
    own = tokens - (other[0] if ended else 0)
    if run["status"] in ("lost", "cancelled") and counted[0] > own:
        inside, beside = (other if ended else none), _plus(counted, none if ended else other)
    return inside, beside


def _plus(a: _Spent, b: _Spent) -> _Spent:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def beside(conn: sqlite3.Connection, run: sqlite3.Row, tokens: int) -> tuple[int, int]:
    """Tokens and money of a run's searches that its own total does not hold. `run` has its id,
    status and summary."""
    found = _searches(conn, "r.id = ?", run["id"]).get(run["id"], {})
    more = _within(run, tokens, found)[1]
    return more[0], more[2]


class _Purposes:
    """Why a run of a task was started, from what is stored about the task."""

    def __init__(self, conn: sqlite3.Connection, schedules: _Schedules) -> None:
        self._conn, self._schedules = conn, schedules
        self._known: dict[str, dict[str, str]] = {}

    def of(self, run: sqlite3.Row) -> str:
        if run["engine"] == jobs.JOB:
            return JOB
        task_id = run["task_id"]
        if task_id not in self._known:
            self._known[task_id] = self._task(task_id)
        return self._known[task_id].get(run["id"], GOES_ON)

    def _task(self, task_id: str) -> dict[str, str]:
        conn = self._conn
        runs = conn.execute(
            "SELECT id, status, usage, cost_microusd, started_at FROM runs WHERE task_id = ?"
            " ORDER BY rowid",
            (task_id,),
        ).fetchall()
        failed = [
            r[0]
            for r in conn.execute(
                "SELECT created_at FROM proofs WHERE task_id = ? AND passed = 0", (task_id,)
            )
        ]
        quiet = self._passed_before(task_id)
        nothing_to_write = self._had_nothing_to_write(task_id)
        found: dict[str, str] = {}
        worked = False
        for run in runs:
            if nothing_to_write or (quiet and self._changed_nothing(task_id, run["id"])):
                found[run["id"]] = NEEDLESS
            elif not worked:
                found[run["id"]] = FIRST
            elif any(at <= run["started_at"] for at in failed):
                found[run["id"]] = REPEAT
            # A run that its provider refused did no work: the next one is still the first.
            tokens = _usage(run["usage"])[0]
            worked = worked or not (
                run["status"] == "error" and run["cost_microusd"] == 0 and tokens == 0
            )
        return found

    def _passed_before(self, task_id: str) -> bool:
        from . import contracts

        task = self._schedules.tasks.get(task_id)
        return task is not None and contracts.passed_before(
            self._conn, task_id, task["contract_hash"]
        )

    def _had_nothing_to_write(self, task_id: str) -> bool:
        """A watched run that was told once to write and still did not: nothing was new."""
        task = self._schedules.tasks.get(task_id)
        query = "SELECT 1 FROM events WHERE task_id = ? AND type = ?"
        return bool(
            task
            and task["status"] == "cancelled"
            and self._conn.execute(query, (task_id, _UNWRITTEN)).fetchone()
        )

    def _changed_nothing(self, task_id: str, run_id: str) -> bool:
        """Only an engine that says what it did can be shown to have done nothing."""
        rows = self._conn.execute(
            "SELECT run_id, type, data FROM events WHERE run_id = ? AND task_id = ?"
            " AND type IN ('tool_started', 'tool_finished') ORDER BY seq",
            (run_id, task_id),
        ).fetchall()
        steps = claim_log.from_events((r["run_id"], r["type"], json.loads(r["data"])) for r in rows)
        return bool(steps) and all(s.kind == "other" for s in steps)


def _asks(
    conn: sqlite3.Connection, owner: str | None, start: str, schedules: _Schedules
) -> list[Record]:
    """Questions that started a model. One that needed none used nothing."""
    rows = conn.execute(
        "SELECT * FROM asks WHERE engine IS NOT NULL AND created_at >= ?"
        " AND (? IS NULL OR owner = ?) ORDER BY rowid",
        (start, owner, owner),
    ).fetchall()
    found = []
    for a in rows:
        tokens, cached, known = _usage(a["usage"])
        about = a["task_id"] or a["about_task"]
        task, schedule = schedules.names(about)
        folder = schedules.tasks[about]["workspace"] if about in schedules.tasks else UNREPORTED
        found.append(
            Record(
                at=parse_time(a["created_at"]),
                purpose=ASKS,
                tokens=tokens,
                cached=cached,
                reported=known and a["usage"] not in (None, "", "{}"),
                running=a["ended_at"] is None,
                microusd=a["cost_microusd"],
                runs=1,
                engine=a["engine"],
                model=a["model"] or UNREPORTED,
                task=task,
                schedule=schedule,
                folder=folder,
            )
        )
    return found


def _measures(
    conn: sqlite3.Connection, owner: str | None, start: str, schedules: _Schedules
) -> list[Record]:
    """Runs that did a task again in a copy, to see whether a skill helps."""
    rows = conn.execute(
        "SELECT t.* FROM skill_trials t JOIN skill_measures m ON m.id = t.measure_id"
        " WHERE t.at >= ? AND (? IS NULL OR m.owner = ?) ORDER BY t.rowid",
        (start, owner, owner),
    )
    found = []
    for r in rows:
        engine, _, model = r["model"].partition(":")
        task, schedule = schedules.names(r["task_id"])
        known = schedules.tasks.get(r["task_id"])
        found.append(
            Record(
                at=parse_time(r["at"]),
                purpose=MEASURING,
                tokens=r["tokens"],
                cached=r["cached"],
                reported=bool(r["reported"]),
                microusd=r["microusd"],
                runs=1,
                engine=engine,
                model=model or UNREPORTED,
                task=task,
                schedule=schedule,
                folder=known["workspace"] if known else UNREPORTED,
            )
        )
    return found


def _drafts(conn: sqlite3.Connection, owner: str | None, start: str) -> list[Record]:
    """The run that drafts the checks of a goal card. It belongs to no task."""
    found = []
    for r in drafts(conn, start, None, owner):
        tokens, cached, known = _usage(r["usage"])
        cost = r["cost"]
        found.append(
            Record(
                at=parse_time(r["at"]),
                purpose=DRAFTING,
                tokens=tokens,
                cached=cached,
                reported=known and (tokens > 0 or cost is not None),
                running=bool(r["working"]),
                microusd=cost,
                runs=1,
                engine=r["engine"],
                model=r["model"] or UNREPORTED,
                task="no task",
                schedule="no schedule",
                folder=UNREPORTED,
            )
        )
    return found


def _forgotten(conn: sqlite3.Connection, owner: str | None, start: str) -> list[Record]:
    """What was forgotten keeps its amounts, as the caps count them too."""
    rows = conn.execute(
        "SELECT * FROM forgotten_use WHERE at >= ? AND (? IS NULL OR owner = ?)",
        (start, owner, owner),
    )
    return [
        Record(
            at=parse_time(r["at"]),
            purpose=FORGOTTEN,
            tokens=r["tokens"],
            cached=0,
            reported=bool(r["known"]) and (r["tokens"] > 0 or r["cost_microusd"] is not None),
            microusd=r["cost_microusd"],
            runs=1,
            engine=r["engine"],
            model=FORGOTTEN,
            task=FORGOTTEN,
            schedule=FORGOTTEN,
            folder=FORGOTTEN,
        )
        for r in rows
    ]
