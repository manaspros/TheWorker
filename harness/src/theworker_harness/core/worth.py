"""The rule for saving work: when a job that comes back is worth a script of its own. Only numbers
here: no database and no model.

A saved script does a run for nothing, and making it costs about one run more. A schedule is known
to bring its job back, so it is asked from the first run if it brings it often enough within 30
days. Of a one-off job nobody knows, so it is asked once it has come back. Tries that gave no script
that stayed are counted: the next one waits longer each time, and after `GIVE_UP` there is none.

The numbers are chosen by simulation (bench/RESULTS-SAVED.md). That tests this rule with made-up
jobs. It says nothing about any real model or any real person's jobs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

OFTEN = 1
BACK = 1  # proven runs of a one-off job before it is asked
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


@dataclass(frozen=True)
class Numbers:
    often: int  # times within 30 days from which a schedule's job is worth a script at once
    wait: int
    give_up: int


def judge(seen: Seen, numbers: Numbers | None = None) -> Verdict:
    """A schedule is known to come back, so it is asked at its first run if it comes often enough.
    Of a one-off job nobody knows, so it waits until it has come back once."""
    n = numbers or Numbers(OFTEN, WAIT, GIVE_UP)
    if seen.tries >= n.give_up:
        return Verdict("no", f"{seen.tries} tries gave no script that stayed, so there is no more.")
    if seen.tries:
        wait = n.wait * 2 ** (seen.tries - 1)
        if seen.since_try < wait:
            return Verdict(
                "not yet",
                f"The last try gave no script that stayed. The next one waits for {wait} proven"
                f" runs; there were {seen.since_try}.",
            )
    making = 1.0 if seen.tokens is None else max(1.0, LEAST_TO_MAKE / max(seen.tokens, 1))
    if seen.coming is not None:
        needed = math.ceil(n.often * making)
        brings = f"Its schedule brings it {_times(seen.coming)} within {HORIZON_DAYS} days"
        if seen.coming < needed:
            return Verdict("no", f"{brings}, and a script pays only from {needed}.")
        return Verdict("make", f"{brings}.")
    needed = math.ceil(BACK * making)
    if seen.proven < needed:
        return Verdict(
            "not yet",
            f"It was done and proven {_times(seen.proven)}. A script is worth it once it has come"
            " back.",
        )
    return Verdict(
        "make", f"It was done and proven {_times(seen.proven)}, and it has come back."
    )


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"
