"""Whether the planned work of the next 7 days fits (docs/USAGE.md).

From each schedule's rule and what its last runs used, a range and not a number, with how many runs
it rests on. Fewer than 5 say nothing. It is compared with the person's own caps, and with a limit
of a provider only when an engine has reported one: no amount of a provider is ever made up.
"""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

from ..home import Home
from ..store.db import parse_time
from . import caps, clock, jobs, pauses, schedules, suggest, usage

DAYS = 7
NEEDED = 5  # finished runs before a range is given
_SAMPLE = 20
_RATE_DAYS = 28  # of history for how often a watch finds a change
_MOST_TIMES = 700
# Student's t for a 90% range, by how many more values than one there are.
_T = {4: 2.13, 5: 2.02, 6: 1.94, 7: 1.9, 8: 1.86, 9: 1.83, 10: 1.81, 12: 1.78, 15: 1.75}


@dataclass(frozen=True)
class Span:
    low: float = 0
    mid: float = 0
    high: float = 0
    width: float = 0  # from the middle to an end, without the skew


@dataclass(frozen=True)
class Planned:
    """One schedule for the next 7 days."""

    id: str
    title: str
    kind: str  # job, watch or agent
    engine: str
    starts: int  # times that are due; for a watch, what is expected
    starts_low: int
    starts_high: int
    rests_on: int  # finished runs that the range is from
    unreported: int  # finished runs left out, as they did not say what they used
    tokens: Span | None  # None: not enough yet
    microusd: Span | None  # None: not enough yet, or a cost is not known
    days: dict[date, int] = field(default_factory=dict)  # due times on each day


@dataclass(frozen=True)
class Forecast:
    wont_fit: list[str]  # said first
    uses_most: str  # the schedule and the one thing to do, or ""
    tokens: tuple[int, int] | None  # of all schedules that could be counted, low and high
    microusd: tuple[int, int] | None
    rests_on: int  # finished runs in all
    not_counted: int  # schedules without enough runs
    jobs: int  # starts of jobs, which use no model
    schedules: list[Planned]
    limits: list[str]  # what engines reported of their providers


def span(values: Sequence[float], low: int, mid: int, high: int) -> Span:
    """The range of the sum of between `low` and `high` more runs like these."""
    k = len(values)
    middle, mean = statistics.median(values), statistics.fmean(values)
    # The usual spread, and one that a single odd run does not hide.
    mad = statistics.median(abs(v - middle) for v in values) * 1.4826
    spread = max(statistics.stdev(values), mad)
    t = _T[max(d for d in _T if d <= max(k - 1, 4))] if k < 20 else 1.72

    def width(n: int) -> float:
        # The sum varies, and so does what we know of one run from only k of them.
        return float(t * spread * math.sqrt(n * (1 + n / k)))

    return Span(
        low=max(0.0, low * min(middle, mean) - width(low)),
        mid=mid * middle,
        high=high * max(middle, mean) + width(high),
        width=width(high),
    )


def together(parts: Sequence[Span]) -> tuple[int, int]:
    """Schedules vary on their own, so their widths add as squares."""
    wide = math.sqrt(sum(p.width**2 for p in parts))
    low = sum(p.low + p.width for p in parts) - wide
    high = sum(p.high - p.width for p in parts) + wide
    return max(0, round(low)), round(high)


# --- One schedule ---------------------------------------------------------------------------------


# An occurrence with its subtasks and the questions of and about them, as usage counts them.
_TREE = """WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL
 SELECT t.id FROM tasks t JOIN tree ON t.parent_id = tree.id)
 SELECT r.id, r.status, r.summary, r.usage, r.cost_microusd AS cost
 FROM runs r JOIN tree ON r.task_id = tree.id
 UNION ALL SELECT NULL, NULL, NULL, coalesce(a.usage, '{"known": false}'), a.cost_microusd
 FROM asks a
 JOIN tree ON coalesce(a.task_id, a.about_task) = tree.id
 WHERE a.engine IS NOT NULL AND a.ended_at IS NOT NULL
 UNION ALL SELECT NULL, NULL, NULL, json_object('input_tokens', f.tokens,
 'known', json(iif(f.known, 'true', 'false'))), f.cost_microusd
 FROM forgotten_use f JOIN tree ON f.task_id = tree.id"""


def _past(conn: sqlite3.Connection, task_id: str) -> tuple[list[int], list[int | None], int]:
    """Tokens and money of the last finished occurrences, and how many did not report."""
    rows = conn.execute(
        "SELECT t.id FROM tasks t WHERE t.parent_id = ? AND t.status NOT IN"
        " ('running', 'waiting_wake', 'waiting_on') AND (t.status = 'done' OR EXISTS"
        " (SELECT 1 FROM runs r WHERE r.task_id = t.id)) ORDER BY t.rowid DESC LIMIT ?",
        (task_id, _SAMPLE),
    ).fetchall()
    tokens: list[int] = []
    money: list[int | None] = []
    unreported = 0
    for row in rows:
        used, cost, sure, priced = 0, 0, True, True
        for one in conn.execute(_TREE, (row["id"],)):
            count, _, known = usage._usage(one["usage"])
            used += count
            cost += one["cost"] or 0
            if one["id"]:
                more, paid = usage.beside(conn, one, count)
                used, cost = used + more, cost + paid
            priced = priced and one["cost"] is not None
            sure = sure and known and (count > 0 or one["cost"] is not None)
        if sure:
            tokens.append(used)
            money.append(cost if priced else None)
        else:
            unreported += 1
    return tokens, money, unreported


def _times(found: schedules.Schedule, now: datetime) -> list[datetime]:
    end = now + timedelta(days=DAYS)
    first = [at for at in found.next[:1] if at <= end]
    if not first:
        return []
    later = schedules.upcoming(found.rule, found.tz, _MOST_TIMES, max(first[0], now))
    return first + [at for at in later if at <= end]


def _planned(conn: sqlite3.Connection, found: schedules.Schedule, now: datetime) -> Planned:
    times = _times(found, now)
    days: dict[date, int] = {}
    for at in times:
        day = at.astimezone().date()
        days[day] = days.get(day, 0) + 1
    starts = low = high = len(times)
    if found.kind == "watch":
        starts, low, high = _by_history(conn, found, now, len(times))
        share = starts / len(times) if times else 0
        days = {day: round(count * share) for day, count in days.items()}
    made = Planned(
        found.task.id,
        found.task.title,
        found.kind,
        found.task.engine,
        starts,
        low,
        high,
        0,
        0,
        None,
        None,
        days,
    )
    if found.kind == "job":
        return replace(made, tokens=Span(), microusd=Span())
    tokens, money, unreported = _past(conn, found.task.id)
    made = replace(made, rests_on=len(tokens), unreported=unreported)
    if len(tokens) < NEEDED:
        return made
    priced = [m for m in money if m is not None]
    return replace(
        made,
        tokens=span(tokens, low, starts, high),
        microusd=span(priced, low, starts, high) if len(priced) == len(money) else None,
    )


def _by_history(
    conn: sqlite3.Connection, found: schedules.Schedule, now: datetime, times: int
) -> tuple[int, int, int]:
    """A watch starts an engine only on a change, so how often it did says more than its rule."""
    since = now - timedelta(days=_RATE_DAYS)
    rows = conn.execute(
        "SELECT created_at FROM tasks WHERE parent_id = ?", (found.task.id,)
    ).fetchall()
    born = conn.execute("SELECT created_at FROM tasks WHERE id = ?", (found.task.id,)).fetchone()[0]
    seen = max(1.0, min(_RATE_DAYS, (now - parse_time(born)) / timedelta(days=1)))
    if seen < DAYS:
        return times, 0, times
    rate = sum(parse_time(r["created_at"]) >= since for r in rows) * DAYS / seen
    wide = 1.28 * math.sqrt(rate)
    return (
        min(times, round(rate)),
        max(0, min(times, math.floor(rate - wide))),
        min(times, math.ceil(rate + wide + 1)),
    )


# --- The week -------------------------------------------------------------------------------------


def week(home: Home, owner: str) -> Forecast:
    now = clock.now()
    conn = home.db.read()
    found = [s for s in schedules.list_(home, owner) if s.state == "on"]
    planned = [_planned(conn, s, now) for s in found]
    titles = Counter(p.title for p in planned)
    planned = [
        replace(p, title=f"{p.title} ({schedules.short(p.id)})") if titles[p.title] > 1 else p
        for p in planned
    ]
    counted = [p for p in planned if p.tokens is not None and p.kind != "job"]
    priced = [p.microusd for p in counted if p.microusd is not None]
    not_counted = sum(p.tokens is None for p in planned)
    wont = _caps(home, owner, found, planned, now)
    return Forecast(
        wont_fit=wont,
        uses_most=_uses_most(home, owner, found, counted),
        tokens=together([p.tokens for p in counted if p.tokens]) if counted else None,
        microusd=together(priced) if counted and len(priced) == len(counted) else None,
        rests_on=sum(p.rests_on for p in counted),
        not_counted=not_counted,
        jobs=sum(p.starts for p in planned if p.kind == "job"),
        schedules=sorted(
            planned, key=lambda p: -(p.tokens.mid if p.tokens else -1 if p.kind != "job" else -2)
        ),
        limits=_limits(conn, owner, found, now, computer=owner == home.owner),
    )


def _on_day(planned: Planned, day: date) -> Span:
    if planned.tokens is None or not planned.starts:
        return Span()
    share = planned.days.get(day, 0) / planned.starts
    wide = planned.tokens.width * math.sqrt(share)
    return Span(0, planned.tokens.mid * share, planned.tokens.high * share, wide)


def _money_on_day(planned: Planned, day: date) -> Span | None:
    if planned.microusd is None:
        return None
    return _on_day(replace(planned, tokens=planned.microusd), day)


def _caps(
    home: Home,
    owner: str,
    found: Sequence[schedules.Schedule],
    planned: Sequence[Planned],
    now: datetime,
) -> list[str]:
    """What will not fit, the sure ones first."""
    will: list[str] = []
    may: list[str] = []
    # The caps are of the whole computer: only its owner is told about them.
    own = caps.get(home) if owner == home.owner else caps.Caps()
    today = now.astimezone().date()
    used = caps.today(home)
    part = (100 - own.reserve_percent) / 100
    for i in range(DAYS):
        day = today + timedelta(days=i)
        spans = [_on_day(p, day) for p in planned]
        money = [m for p in planned if (m := _money_on_day(p, day)) is not None]
        named = f"{day:%a} {day.day} {day:%b}"
        for cap, before, parts, show in (
            (own.tokens, used.tokens + used.assumed_tokens, spans, _tokens),
            (own.microusd, used.microusd + used.assumed_microusd, money, _dollars),
        ):
            if cap is None or not any(p.mid for p in parts):
                continue
            left = cap * part - (before if i == 0 else 0)
            expected, most = sum(p.mid for p in parts), together(parts)[1]
            said = (
                f"{named}: about {show(expected)} expected, up to {show(most)}, and your cap of"
                f" {show(cap)} a day leaves {show(max(0, left))} for schedules."
            )
            if expected > left:
                will.append(said)
            elif most > left:
                may.append(said)
    for schedule, one in zip(found, planned, strict=True):
        limit = schedule.task.limits.day_tokens
        if limit is None or one.tokens is None or not one.days:
            continue
        busiest = max(one.days, key=lambda d: one.days[d])
        expected = _on_day(one, busiest).mid
        if expected > limit:
            will.append(
                f"{one.title!r}: about {_tokens(expected)} on a day with"
                f" {one.days[busiest]} starts, and its own cap is {_tokens(limit)}."
            )
    return [f"Will not fit, {said}" for said in _some(will)] + [
        f"May not fit, {said}" for said in _some(may)
    ]


def _some(found: list[str], most: int = 3) -> list[str]:
    more = [f"and {len(found) - most} more like this."] if len(found) > most else []
    return found[:most] + more


def _tokens(count: float) -> str:
    return f"{round(count):,} tokens"


def _dollars(microusd: float) -> str:
    return f"${microusd / 1e6:,.2f}"


def _uses_most(
    home: Home,
    owner: str,
    found: Sequence[schedules.Schedule],
    counted: Sequence[Planned],
) -> str:
    """The schedule that uses most, and the one thing that the person can do about it."""
    used = [p for p in counted if p.tokens and p.tokens.mid > 0]
    if not used:
        return ""
    most = max(used, key=lambda p: p.tokens.mid if p.tokens else 0)
    assert most.tokens is not None  # noqa: S101
    name = schedules.short(most.id)
    schedule = next(s for s in found if s.task.id == most.id)
    if most.kind == "agent":
        jobs_ = [s for s in suggest.find(home, owner) if s.task_id == most.id and s.commands]
        if jobs_:
            do = (
                "Make it a job, which uses no model: its last runs all ran the same commands"
                " (`worker schedule suggest`)."
            )
        else:
            do = (
                "Let code look first, so that an engine starts only on a change:"
                f" `worker schedule edit {name} --if-changed FILES`."
            )
    elif not schedule.task.model:
        do = f"Try a cheaper model for it (`worker models`, `worker show {name}`)."
    else:
        do = f"Pause it while the limit is short: `worker schedule pause {name}`."
    return f"{most.title!r} uses most: about {_tokens(most.tokens.mid)} in 7 days. {do}"


# --- What providers said --------------------------------------------------------------------------


def _limits(
    conn: sqlite3.Connection,
    owner: str,
    found: Sequence[schedules.Schedule],
    now: datetime,
    *,
    computer: bool,
) -> list[str]:
    """Only what an engine reported, with the time it resets. No amount is guessed."""
    rows = conn.execute(
        "SELECT r.engine, json_extract(e.data, '$.data') AS data FROM events e"
        " JOIN runs r ON r.id = e.run_id WHERE e.type = 'note'"
        " AND json_extract(e.data, '$.kind') = 'rate_limit' AND e.at >= ? AND e.owner = ?"
        " ORDER BY e.seq DESC LIMIT 500",
        (f"{now - timedelta(days=DAYS):%Y-%m-%d}", owner),
    ).fetchall()
    newest: dict[tuple[str, str], dict[str, object]] = {}
    for row in rows:
        data = json.loads(row["data"] or "{}")
        if isinstance(data, dict):
            newest.setdefault((row["engine"], str(data.get("rateLimitType", ""))), data)
    said = []
    named: set[str] = set()
    for (engine, kind), data in sorted(newest.items()):
        resets = _at(data.get("resetsAt"))
        share = data.get("utilization")
        status = data.get("status")
        if resets is None or resets <= now or (status == "allowed" and share is None):
            continue
        what = kind.replace("_", " ") + " limit" if kind else "limit"
        if status == "rejected":
            state = "is reached"
            named.add(engine)
        elif isinstance(share, int | float):
            state = f"is {share:.0%} used" if share <= 1 else f"is {share:.0f}% used"
        else:
            state = "is near"
        waits = _starts_before(found, engine, resets, now) if status == "rejected" else 0
        tail = f" {waits} scheduled starts fall before that and wait." if waits else ""
        said.append(f"{engine} reported that its {what} {state}, and resets {_when(resets)}.{tail}")
    for pause in _paused(conn) if computer else []:
        engine = pause.name.partition("/")[0]
        if pause.why != "limited" or pause.probe_by != "provider" or engine in named:
            continue
        waits = _starts_before(found, engine, pause.probe_at, now)
        tail = f" {waits} scheduled starts fall before that and wait." if waits else ""
        said.append(f"{pause.name} reported a limit that ends {_when(pause.probe_at)}.{tail}")
    return said


def _paused(conn: sqlite3.Connection) -> list[pauses.Pause]:
    names = [r[0] for r in conn.execute("SELECT engine FROM engine_pauses")]
    return [p for name in names if (p := pauses.find(conn, name)) is not None]


def _at(value: object) -> datetime | None:
    if not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (ValueError, OverflowError, OSError):
        return None


def _when(at: datetime) -> str:
    local = at.astimezone()
    return f"on {local:%a} {local.day} {local:%b} at {local:%H:%M}"


def _starts_before(
    found: Sequence[schedules.Schedule], engine: str, until: datetime, now: datetime
) -> int:
    return sum(
        sum(at <= until for at in _times(s, now))
        for s in found
        if s.task.engine in (engine, "auto") and s.task.engine != jobs.JOB
    )
