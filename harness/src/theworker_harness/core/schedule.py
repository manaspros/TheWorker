"""When to continue: calendar rules, the back-off table, and what an engine proposes.

A calendar rule is an RFC 5545 RRULE over local wall-clock time, kept with its zone. A local time
that a clock change skips runs once, moved forward by the size of the gap. A local time that
happens twice means the first one. An hourly rule therefore skips the repeated hour once a year.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from dateutil.rrule import rrulestr

from ..home import Home
from ..store.db import parse_time, stamp
from ..store.events import emit
from ..types import Limits, WakeKind
from . import clock
from .errors import NotFound, Refused

MORNING = time(9, 0)
_STEPS = (timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
_UNTIL = re.compile(r"UNTIL=(\d{8}T\d{6})Z", re.IGNORECASE)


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
    """
    text = rule.strip()
    if "DTSTART" not in text.upper():
        local = (start + timedelta(seconds=59, microseconds=999_999)).astimezone(zone(tz))
        if "BYHOUR" in text.upper() and "BYMINUTE" not in text.upper():
            text += ";BYMINUTE=0"  # "at 9" means 9:00, not the minute of asking
        body = text if text.upper().startswith("RRULE:") else f"RRULE:{text}"
        text = f"DTSTART:{local:%Y%m%dT%H%M}00\n{body}"
    if next_occurrence(text, tz, start - timedelta(microseconds=1)) is None:
        raise Refused("This schedule never happens again. Check its dates.")
    return text


def next_occurrence(rule: str, tz: str, after: datetime) -> datetime | None:
    """The first occurrence later than `after`, in UTC, or None when the rule has ended."""
    where = zone(tz)
    if "FREQ=SECONDLY" in rule.upper():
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
    try:
        parsed = rrulestr(text, dtstart=local.replace(microsecond=0))
        # A clock change can move an occurrence by an hour or two, so start looking a little early.
        moments: Iterator[datetime] = iter(parsed.xafter(local - timedelta(hours=3), inc=True))
        return next((at for m in moments if (at := _instant(m, where)) > after), None)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise Refused(
            f"{rule!r} is not a schedule we can read. Example: FREQ=WEEKLY;BYDAY=MO;BYHOUR=9"
        ) from error


def _instant(local: datetime, where: ZoneInfo) -> datetime:
    """With fold=0 a skipped time uses the offset before the gap, which moves it forward."""
    return local.replace(tzinfo=where, fold=0).astimezone(UTC)


def propose(
    home: Home, task_id: str, at: datetime, reason: str, *, run_id: str | None = None
) -> datetime:
    """Called for an engine during its run. Returns the time after clamping; the last one counts.

    The proposal is an event of the run. It takes effect only when that run is stored.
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
            {"at": stamp(chosen), "asked_for": stamp(at), "reason": reason[:500]},
            task_id=task_id,
            run_id=row["run"],
        )
    return chosen


def parse_proposal(data: dict[str, str]) -> Proposal:
    return Proposal(parse_time(data["at"]), data["reason"])
