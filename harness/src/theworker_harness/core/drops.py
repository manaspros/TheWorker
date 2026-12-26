"""Notice when a model is proven clearly less often than before. No model is called.

Once a week, the first tries of the last four weeks are compared with those before. The weeks are
fixed, so looking more often within one changes nothing. It sees a large drop only, and it cannot
say why: the work may have become harder. Under 10 first tries in four weeks it cannot tell.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..home import Home
from . import cheaper, clock, notices
from .model_counts import Try, tries

_WEEK = timedelta(days=7)
_START = datetime(2024, 1, 1, tzinfo=UTC)  # a Monday
_NOW = 4  # weeks
_QUIET = 12  # weeks until the same may be told again: the old good time still counts for a while


@dataclass(frozen=True)
class Seen:
    task_class: str
    label: str
    proven: int
    tried: int
    proven_before: int
    tried_before: int
    dropped: bool | None  # None: too few to tell


def look(home: Home, owner: str) -> list[Seen]:
    """As of the beginning of this week."""
    until = _START + _week() * _WEEK
    since = until - _NOW * _WEEK
    found: dict[tuple[str, str], list[Try]] = defaultdict(list)
    for one in tries(home.db.read(), home, owner):
        if one.counts and one.at < until:
            found[one.task_class, one.label].append(one)
    seen = []
    for (task_class, label), all_ in sorted(found.items()):
        now = [t.passed is True for t in all_ if t.at >= since]
        before = [t.passed is True for t in all_ if t.at < since][-cheaper.BEFORE :]
        seen.append(
            Seen(
                task_class,
                label,
                sum(now),
                len(now),
                sum(before),
                len(before),
                cheaper.dropped(before, now),
            )
        )
    return seen


def _week() -> int:
    return (clock.now() - _START) // _WEEK


def in_words(seen: Seen) -> str:
    return (
        f"{seen.label} was proven at {seen.proven} of {seen.tried} first tries in the last four"
        f" weeks, and at {seen.proven_before} of {seen.tried_before} before, at work of the kind"
        f" {seen.task_class!r}. That is more than luck explains. The model or the work changed;"
        " which of the two cannot be seen from this."
    )


def tell(home: Home, owner: str) -> None:
    week = _week()
    for seen in look(home, owner):
        if not seen.dropped:
            continue
        key = f"told.model.drop.{owner}.{seen.task_class}.{seen.label}"
        with home.db.tx() as tx:
            row = tx.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row is not None and 0 <= week - int(row["value"]) < _QUIET:
                continue
            tx.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, str(week)))
            notices.tell(tx, owner, "model", in_words(seen))
