"""Whether a skill earns its place for a model. Only numbers here: no database and no model.

Each task is done again in pairs, once with and once without the skill. Only the pairs where one
passed and the other did not say anything. If the skill did nothing, each of them would be a coin
toss for the skill or against it, so the rule asks how likely so lopsided a result is by tossing
alone (the sign test). A task that always passes, or never does, adds nothing either way.

The numbers are chosen by simulation (bench/skill_rule.py, docs/SKILLS.md). That tests this rule,
with runs that do not depend on each other. It says nothing about any real model.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

Word = Literal["helps", "hurts", "no difference seen", "too few to say"]

FEWEST = 6  # pairs. With fewer, even a clean sweep is not much more than luck
LEVEL = 0.05  # the chance of so lopsided a result, in one direction, if the skill did nothing


def verdict(pairs: Sequence[tuple[bool, bool]]) -> Word:
    """`pairs`: (passed with the skill, passed without it)."""
    if len(pairs) < FEWEST:
        return "too few to say"
    better = sum(with_ and not without for with_, without in pairs)
    worse = sum(without and not with_ for with_, without in pairs)
    if by_luck(max(better, worse), better + worse) <= LEVEL:
        return "helps" if better > worse else "hurts"
    return "no difference seen"


def by_luck(most: int, of: int) -> float:
    """The chance of at least `most` of `of` fair coin tosses going one way."""
    return sum(math.comb(of, k) for k in range(most, of + 1)) / 2.0**of
