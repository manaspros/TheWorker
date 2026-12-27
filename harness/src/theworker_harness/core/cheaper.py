"""The rule for trying a cheaper model first. Only numbers here: no database and no model.

A cheaper model gets the first try, and the usual one goes on when the checks fail. That saves money
if the cheaper one is proven often enough for its price. Three questions are asked of the numbers:

- What has it lost so far? (`lost`) Each proven try saved what the usual model costs for a task, and
  each try cost its price. What the usual model costs is taken from the tasks that the draw gave
  to it in this trial, and from no older ones, which may have been larger. Until `PRICED` of them
  are known nobody knows what was saved. Then all that failed tries cost is the loss, which is
  never too low. So that this ends soon, the draw is more frequent until then.
- Does it save? (`verdict`) Asked at 20 first tries, of what each task really cost in the end, with
  the rescue by the usual model in it, against tasks that were given to the usual model by a draw.
- Has a model become worse? (`dropped`)

The numbers are chosen by simulation (tests/core/test_cheaper_rule.py). That tests this rule, with
tasks that do not depend on each other. It says nothing about any real model.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass

DRAWN_EVERY = 5  # one task in so many goes to the usual model first, so that its count stays honest
# Until the usual cost is known, every second one. Else a good model was stopped in 20 of 100
# simulated years, by its failed tries alone; so in under 1, and a bad one still in 99.
DRAWN_AT_FIRST = 2
# With 2, a good model at a third of the price was stopped in 1.2 to 2.5 of 100 simulated years.
# With 3 in under 1, and a bad one at half the price in more than 98.
TASKS_AT_RISK = 3
PRICED = 5
# So many older costs are needed to say what TASKS_AT_RISK tasks cost. With 5, that limit was often
# so low that a good model was stopped in 1.3 of 100 simulated years; with 8 in 0.6.
PRICED_BEFORE = 8
ENOUGH = 20
MARGIN = 0.20  # less than this is not worth a change
HALF = 0.5  # a price above this share of the usual one is not suggested

# The last four weeks against the 80 first tries before them, once a week. In simulated years of 10
# tries a week, a fall from 90% to 45% was noticed within four weeks in 97 of 100, to 60% in 64 and
# to 75% in 9. With no fall, about 1 year in 100 had a false alarm. With the 40 before and a chance
# of 0.003, it was 3 to 6 years in 100.
BEFORE = 80
_FEWEST = 10
_CHANCE = 0.0005
_LEVEL = 0.025
_DRAWS = 1_000


@dataclass(frozen=True)
class Tally:
    """All in one unit: micro-dollars, tokens or tries."""

    tries: int
    proven: int
    spent: float
    spent_on_failed: float
    usual_tries: int  # that the draw gave to the usual model, with a known cost
    usual_spent: float

    @property
    def usual(self) -> float | None:
        """What the usual model costs for a task."""
        return self.usual_spent / self.usual_tries if self.usual_tries >= PRICED else None


def lost(tally: Tally) -> float:
    """Below 0 it has saved something."""
    if tally.usual is None:
        return tally.spent_on_failed
    return tally.spent - tally.proven * tally.usual


@dataclass(frozen=True)
class Verdict:
    tasks: int
    share: float  # of the usual cost that was saved, in these tasks
    saves: bool  # at least MARGIN, and not by luck


def level(tasks: int) -> float:
    """Each later look has half the room for luck, so that looking often does not find something."""
    return float(_LEVEL / 2 ** (tasks // ENOUGH - 1))


def verdict(tried: Sequence[float], usual: Sequence[float]) -> Verdict | None:
    """`tried`: what each task cost that the cheaper model had first, with its rescue. `usual`: the
    same for the tasks that a draw gave to the usual model. Oldest first. None: not enough yet."""
    tasks = len(tried) // ENOUGH * ENOUGH
    if not tasks or len(usual) < PRICED or not sum(usual):
        return None
    tried = tried[:tasks]
    draw = random.Random(tasks)  # noqa: S311 (the same numbers give the same answer)
    ratios = sorted(
        _mean(draw.choices(tried, k=tasks)) / (_mean(draw.choices(usual, k=len(usual))) or 1)
        for _ in range(_DRAWS)
    )
    worst = ratios[min(_DRAWS - 1, math.ceil(_DRAWS * (1 - level(tasks))))]
    return Verdict(tasks, 1 - _mean(tried) / _mean(usual), worst <= 1 - MARGIN)


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def dropped(before: Sequence[bool], now: Sequence[bool]) -> bool | None:
    """Whether first tries are proven clearly less often than before. None: too few to tell. Only
    a large drop is seen."""
    if min(len(before), len(now)) < _FEWEST:
        return None
    return _as_few(sum(now), len(now), sum(before) + sum(now), len(before) + len(now)) <= _CHANCE


def _as_few(passed: int, tries: int, all_passed: int, everything: int) -> float:
    """Fisher's exact test: the chance of so few among these `tries`, if nothing had changed."""
    ways = math.comb(everything, tries)
    lowest = max(0, tries - (everything - all_passed))
    return (
        sum(
            math.comb(all_passed, k) * math.comb(everything - all_passed, tries - k)
            for k in range(lowest, passed + 1)
        )
        / ways
    )
