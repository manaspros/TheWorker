"""When to continue: calendar rules, the back-off table, and what an engine proposes.

A calendar rule is an RFC 5545 RRULE over local wall-clock time, kept with its zone. A local time
that a clock change skips runs once, moved forward by the size of the gap. A local time that
happens twice means the first one. An hourly rule therefore skips the repeated hour once a year.
"""

from __future__ import annotations

import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as time_of_day
from typing import Any
from zoneinfo import ZoneInfo

from dateutil.rrule import DAILY, HOURLY, rrule, rrulestr

from ..home import Home
from ..store.db import parse_time, stamp
from ..store.events import emit
from ..types import Limits, WakeKind
from . import clock
from .errors import NotFound, Refused

MORNING = time_of_day(9, 0)
_STEPS = (timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
_UNTIL = re.compile(r"UNTIL=(\d{8}T\d{6})Z", re.IGNORECASE)
_DTSTART = re.compile(r"DTSTART[^:\s]*:(\d{8}(?:T\d{6})?)", re.IGNORECASE)
_UNITS = {
    "MINUTELY": timedelta(minutes=1),
    "HOURLY": timedelta(hours=1),
    "DAILY": timedelta(days=1),
    "WEEKLY": timedelta(weeks=1),
}
_MAX_TRIED = 100_000
_MAX_INTERVAL = 1_000
_MAX_COUNT = 1_000
_MAX_TIMES_A_DAY = 96
_MAX_RULE = 500  # characters
# Seconds of processor time, not of waiting, so that a busy computer does not end a schedule.
_CPU_S = 0.5
_CPU_NEW_S = 0.2  # less for a new rule: it comes from a request, and many can come at once


@dataclass(frozen=True)
class Planned:
    at: datetime
    kind: WakeKind
    reason: str


@dataclass(frozen=True)
class Proposal:
    at: datetime
    reason: str


def zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (KeyError, ValueError, OSError) as error:
        raise Refused(
            f"{tz!r} is not a time zone. Use a name such as Europe/London or Asia/Kolkata."
        ) from error


def clamp(at: datetime, limits: Limits, now: datetime) -> datetime:
    """Not sooner than the shortest wait, not later than the longest or the task's expiry."""
    latest = now + timedelta(seconds=limits.max_wait_s)
    if limits.expires_at is not None:
        latest = min(latest, limits.expires_at)
    return min(max(at, now + timedelta(seconds=limits.min_wait_s)), latest)


def next_morning(tz: str, now: datetime) -> datetime:
    """The first 09:00 that is at least two hours away."""
    earliest = now + _STEPS[-1]
    day = earliest.astimezone(zone(tz)).date()
    while (at := _instant(datetime.combine(day, MORNING), zone(tz))) < earliest:
        day += timedelta(days=1)
    return at


def back_off(attempts: int, tz: str, now: datetime) -> datetime:
    """After the nth attempt: 5 min, 30 min, 2 h, then every morning."""
    if attempts <= len(_STEPS):
        return now + _STEPS[max(attempts, 1) - 1]
    return next_morning(tz, now)


def next_time(
    proposal: Proposal | None, attempts: int, limits: Limits, tz: str, now: datetime
) -> Planned:
    """What the engine proposed, else the back-off table. Both are clamped."""
    if proposal is not None:
        return Planned(clamp(proposal.at, limits, now), "proposed", proposal.reason)
    return Planned(
        clamp(back_off(attempts, tz, now), limits, now),
        "retry",
        "The checks did not pass yet. Trying again.",
    )


def anchored(rule: str, tz: str, start: datetime) -> str:
    """The rule with its first moment fixed, so that INTERVAL and COUNT keep their meaning.

    A rule without a time of day starts at the next full minute, and that counts as the first.
    Refuses a rule that has no occurrence within reach (see `next_occurrence`). This is work: call
    it before a transaction, not in one.
    """
    text = rule.strip()
    if len(text) > _MAX_RULE:
        raise Refused(f"A schedule can have at most {_MAX_RULE} characters.")
    if "DTSTART" not in text.upper():
        local = (start + timedelta(seconds=59, microseconds=999_999)).astimezone(zone(tz))
        if "BYHOUR" in text.upper() and "BYMINUTE" not in text.upper():
            text += ";BYMINUTE=0"  # "at 9" means 9:00, not the minute of asking
        body = text if text.upper().startswith("RRULE:") else f"RRULE:{text}"
        text = f"DTSTART:{local:%Y%m%dT%H%M}00\n{body}"
    parts = _parts(text)
    count = parts.get("COUNT", "1")
    if not count.isdecimal() or int(count) > _MAX_COUNT:
        raise Refused(f"COUNT can be at most {_MAX_COUNT}. Leave it out, or use UNTIL.")
    a_day = len(parts.get("BYHOUR", "").split(",")) * len(parts.get("BYMINUTE", "").split(","))
    if parts.get("FREQ") in ("YEARLY", "MONTHLY") and a_day > _MAX_TIMES_A_DAY:
        raise Refused("That is too many times a day for this kind of schedule. Use FREQ=HOURLY.")
    if next_occurrence(text, tz, start - timedelta(microseconds=1), _CPU_NEW_S) is None:
        raise Refused("This schedule never comes, or not for a very long time. Check its dates.")
    return text


def next_occurrence(rule: str, tz: str, after: datetime, cpu_s: float = _CPU_S) -> datetime | None:
    """The first occurrence later than `after`, in UTC, or None when the rule has ended.

    The search takes a bounded number of steps, because a rule can describe a day that never
    comes, such as 30 February. What lies beyond them, which is at least fifty years for a common
    rule, counts as ended. So does what is not found within `cpu_s` seconds of work: some rules
    are slow at each step. An old rule costs no more than a new one.
    """
    where = zone(tz)
    parts = _parts(rule)
    if parts.get("FREQ") == "SECONDLY" or "," in parts.get("BYSECOND", ""):
        raise Refused("A schedule cannot repeat every few seconds. Use minutes or longer.")
    local = after.astimezone(where).replace(tzinfo=None)
    # The rule works in wall-clock time, so its end must too.
    text = _UNTIL.sub(
        lambda found: (
            "UNTIL="
            + datetime.strptime(found[1], "%Y%m%dT%H%M%S")
            .replace(tzinfo=UTC)
            .astimezone(where)
            .strftime("%Y%m%dT%H%M%S")
        ),
        rule,
    )
    # A clock change can move an occurrence by an hour or two, so start looking a little early.
    early = local - timedelta(hours=3)
    try:
        parsed = rrulestr(text, dtstart=local.replace(microsecond=0))
        if not isinstance(parsed, rrule):
            raise Refused("A schedule is one RRULE, without RDATE, EXDATE or a second rule.")
        interval = int(parts.get("INTERVAL", 1))
        if not 1 <= interval <= _MAX_INTERVAL:
            raise Refused(f"INTERVAL must be between 1 and {_MAX_INTERVAL}.")
        counted = _Counted(interval)
        counted.left, counted.until = _reach(parts, interval), time.thread_time() + cpu_s
        changes: dict[str, Any] = {"interval": counted, **_coarser(parts, interval)}
        if (first := _DTSTART.search(rule)) and "COUNT" not in parts:
            start = datetime.fromisoformat(first[1])
            changes["dtstart"] = _nearer(start, parts["FREQ"], interval, early)
        for tried, moment in enumerate(parsed.replace(**changes)):
            if tried > _MAX_TRIED or time.thread_time() > counted.until:
                return None
            if moment >= early and (at := _instant(moment, where)) > after:
                return at
    except _TooFar:
        return None
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        raise Refused(
            f"{rule!r} is not a schedule we can read. Example: FREQ=WEEKLY;BYDAY=MO;BYHOUR=9"
        ) from error
    return None


class _TooFar(Exception):
    pass


class _Counted(int):
    """An interval that counts how often it is used. `dateutil` adds it once for each period it
    looks at, or for weeks multiplies it by 7, and has no other way to stop a search that finds
    nothing."""

    left = 0
    until = 0.0

    def __radd__(self, other: int) -> int:
        self._step()
        return other + int(self)

    def __mul__(self, other: int) -> int:
        self._step()
        return int(self) * other

    def _step(self) -> None:
        self.left -= 1
        if self.left < 0 or time.thread_time() > self.until:
            raise _TooFar


def _parts(rule: str) -> dict[str, str]:
    line = next((x for x in rule.upper().split() if "FREQ=" in x), "").removeprefix("RRULE:")
    return dict(p.partition("=")[::2] for p in line.split(";") if p)


def _reach(parts: dict[str, str], interval: int) -> int:
    """How many periods to look at: about a hundred years of days, or more of longer periods."""
    freq = parts["FREQ"]
    if freq in ("YEARLY", "MONTHLY", "WEEKLY"):
        return {"YEARLY": 400, "MONTHLY": 2_400, "WEEKLY": 2_600}[freq]
    a_day = 2  # a day that does not match is left in one or two steps, unless hours are named too
    if "BYHOUR" in parts or (freq == "MINUTELY" and "BYMINUTE" in parts):
        a_day = max(a_day, {"MINUTELY": 1440, "HOURLY": 24}.get(freq, 1) // interval)
    return min(36_500 * a_day, 1_000_000)


def _coarser(parts: dict[str, str], interval: int) -> dict[str, Any]:
    """Every minute of the hours 9 and 10 is also: daily, at each of these minutes. The second form
    is found without trying each minute."""
    named = "BYHOUR" in parts or "BYMINUTE" in parts
    if interval != 1 or "BYSETPOS" in parts or not named:
        return {}
    if parts["FREQ"] not in ("MINUTELY", "HOURLY"):
        return {}
    changes: dict[str, Any] = {"freq": DAILY if "BYHOUR" in parts else HOURLY}
    if parts["FREQ"] == "MINUTELY" and "BYMINUTE" not in parts:
        changes["byminute"] = range(60)
    return changes


def _nearer(start: datetime, freq: str, interval: int, target: datetime) -> datetime:
    """A later start with the same occurrences from `target` on: whole intervals are left out."""
    if interval < 1 or start >= target:
        return start
    if freq in _UNITS:
        step = _UNITS[freq] * interval
        return start + step * max((target - start) // step - 1, 0)
    months = interval * (12 if freq == "YEARLY" else 1)
    apart = (target.year - start.year) * 12 + target.month - start.month
    for skipped in range(apart // months - 1, 0, -1):
        year, month = divmod(start.year * 12 + start.month - 1 + skipped * months, 12)
        try:
            return start.replace(year=year, month=month + 1)
        except ValueError:
            continue  # that month has no such day
    return start


def _instant(local: datetime, where: ZoneInfo) -> datetime:
    """With fold=0 a skipped time uses the offset before the gap, which moves it forward."""
    return local.replace(tzinfo=where, fold=0).astimezone(UTC)


def propose(
    home: Home,
    task_id: str,
    at: datetime,
    reason: str,
    *,
    run_id: str | None = None,
    watch: Mapping[str, Any] | None = None,
) -> datetime:
    """Called for an engine during its run. Returns the time after clamping; the last one counts.

    The proposal is an event of the run. It takes effect only when that run is stored. `watch` is
    kept with it (see `watches.for_wait`).
    """
    if at.tzinfo is None:
        raise Refused("The time needs a time zone, for example 2027-01-05T14:00:00+05:30.")
    with home.db.tx() as tx:
        row = tx.execute(
            "SELECT t.owner, t.limits, r.id AS run FROM tasks t"
            " JOIN runs r ON r.task_id = t.id AND r.fence = t.fence AND r.status = 'running'"
            " WHERE t.id = ? AND t.status = 'running'",
            (task_id,),
        ).fetchone()
        if row is None or run_id not in (None, row["run"]):
            raise NotFound("running task")
        chosen = clamp(at, Limits.model_validate_json(row["limits"]), clock.now())
        emit(
            tx,
            row["owner"],
            "proposal",
            {
                "at": stamp(chosen),
                "asked_for": stamp(at),
                "reason": reason[:500],
                **({"watch": dict(watch)} if watch else {}),
            },
            task_id=task_id,
            run_id=row["run"],
        )
    return chosen


def parse_proposal(data: Mapping[str, Any]) -> Proposal:
    return Proposal(parse_time(data["at"]), data["reason"])
