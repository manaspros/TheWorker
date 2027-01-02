"""Which of many skills a run is told of. Words only: no database and no model.

A run is told the name and description of each skill, and that costs tokens in every request. With
more than a few, only those whose words fit the goal are listed, and the run is told how to find the
others. Words fail for a goal in another language, or one that says it all differently: when
nothing fits well enough, the run is told the list it was told before.

The numbers are chosen on a set of invented goals (bench/skill_offer.py, docs/SKILLS.md).
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence

ALL = 20  # up to so many usable skills, all are listed
OFFERED = 3  # part B of the protocol, which compared with listing all: no longer used by a run
OF_MANY = 5  # at most so many of more than `ALL` (part C)
FILL = False  # not filled up with others that do not fit
ENOUGH = 1.0  # the best skill must fit this well, or the words say nothing

_WORD = re.compile(r"[^\W_]+")
_LITTLE = """
a an and any are as at be been but by can could do does done for from get has have how i in
into is it its make me my need not of on one or our out over please so some than that the their
them then there these they this to up us use used using want was we what when where which who
will with would you your skill skills help file files write work
"""  # words that tell no skill from another
_COMMON = frozenset(_LITTLE.split())


def words(text: str) -> set[str]:
    """The words that can tell one thing from another, in one form for "test", "tests"."""
    found = set()
    for word in _WORD.findall(text.casefold()):
        if word in _COMMON or len(word) < 2:
            continue
        for end in ("ing", "ed", "es", "s"):
            if len(word) - len(end) >= 3 and word.endswith(end) and not word.endswith("ss"):
                word = word.removesuffix(end)
                break
        found.add(word.removesuffix("e") if len(word) > 3 else word)
    return found


def choose(
    goal: str, skills: Sequence[tuple[str, str]], *, offered: int = OFFERED, enough: float = ENOUGH
) -> list[int] | None:
    """The places in `skills` (name, description) to list, best first. None: words say nothing, so
    list as before. A word counts more the fewer skills have it, and twice in a name."""
    asked = words(goal)
    names = [words(name) for name, _ in skills]
    every = [names[at] | words(description) for at, (_, description) in enumerate(skills)]
    weight = {
        word: math.log(1 + len(skills) / sum(word in one for one in every))
        for word in asked
        if any(word in one for one in every)
    }
    scores = [
        sum(w * (2 if word in names[at] else 1) for word, w in weight.items() if word in every[at])
        for at in range(len(skills))
    ]
    if not scores or max(scores) < enough:
        return None
    ranked = sorted(range(len(skills)), key=lambda at: (-scores[at], at))
    return [at for at in ranked if scores[at] > 0][:offered]


def listing(
    goal: str, skills: Sequence[tuple[str, str]], *, most: int = OF_MANY, fill: bool = FILL
) -> list[int]:
    """The places in `skills` that a run is told of. Up to `ALL`, every one of them, in order. Of
    more, those that fit best; then, if `fill`, the others in order, up to `most`. Where the words
    say nothing, the first `ALL`, as before."""
    if len(skills) <= ALL:
        return list(range(len(skills)))
    found = choose(goal, skills, offered=most)
    if found is None:
        return list(range(ALL))
    if fill:
        found = [*found, *(at for at in range(len(skills)) if at not in found)][:most]
    return found
