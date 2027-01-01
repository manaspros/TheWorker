"""The rule for saving work: when a job that comes back is worth a script of its own. Only numbers
here: no database and no model.

A saved script does a run for nothing, and making it costs about one run more. It pays when the
job comes back often enough after that, and the script passes. Nobody knows how often a job will
come back. So it is expected to come about as often again as it has been seen, and for a schedule no
more than its rule brings within 30 days. Tries that gave no script that stayed are counted: the
next one waits longer each time, and after `GIVE_UP` there is none.

The numbers are chosen by simulation (bench/RESULTS-SAVED.md). That tests this rule with made-up
jobs. It says nothing about any real model or any real person's jobs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

# A job is worth it when this many times the cost of making, counted in runs, are still expected.
BREAK_EVEN = 1
LEAST_TO_MAKE = 4_000  # tokens: what writing a script costs at the least, however cheap a run is
WAIT = 1  # proven runs before the second try; twice as many before each later one
GIVE_UP = 5
PAID = 2  # runs after which a script has paid for its making, and its try was no failed one
HORIZON_DAYS = 30

Answer = Literal["make", "not yet", "no"]


@dataclass(frozen=True)
class Seen:
    proven: int  # times the job came back and was proven
    coming: int | None  # times its schedule will bring it within 30 days; None: no schedule
    tokens: int | None  # of a run; None: not known, then counted in runs
    tries: int = 0  # to make a script that stayed
    since_try: int = 0  # proven runs since the last of them


@dataclass(frozen=True)
class Verdict:
    answer: Answer
    reason: str


def judge(seen: Seen) -> Verdict:
    if seen.tries >= GIVE_UP:
        return Verdict("no", f"{seen.tries} tries gave no script that stayed, so there is no more.")
    if seen.tries:
        wait = WAIT * 2 ** (seen.tries - 1)
        if seen.since_try < wait:
            return Verdict(
                "not yet",
                f"The last try gave no script that stayed. The next one waits for {wait} proven"
                f" runs; there were {seen.since_try}.",
            )
    making = 1.0 if seen.tokens is None else max(1.0, LEAST_TO_MAKE / max(seen.tokens, 1))
    needed = math.ceil(BREAK_EVEN * making)
    if seen.coming is not None and seen.coming < needed:
        return Verdict(
            "no",
            f"Its schedule brings it {_times(seen.coming)} within {HORIZON_DAYS} days, and a script"
            f" pays only from {needed}.",
        )
    if seen.proven < needed:
        return Verdict(
            "not yet",
            f"It was done and proven {_times(seen.proven)}. A script pays from {needed}.",
        )
    expected = seen.proven if seen.coming is None else min(seen.proven, seen.coming)
    return Verdict(
        "make",
        f"It was done and proven {_times(seen.proven)}, and about {expected} more are expected.",
    )


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"
