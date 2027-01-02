"""How often the skill that fits a goal is among those a run is told of (bench/PROTOCOL-SKILLS.md).

`python -m bench.skill_offer choose` tries variants on the goals that may be used for choosing.
`python -m bench.skill_offer held` measures the chosen numbers on the goals kept back.
"""

from __future__ import annotations

import random
import sys

from theworker_harness.skills import offer

from . import skill_offer_set_2 as more
from .skill_offer_set import CHOOSE, HELD, OTHER_CHOOSE, OTHER_HELD, SKILLS

TODAY = 20  # the list that a run was told before: the first 20


def measure(
    goals: list[tuple[str, str]], *, offered: int = offer.OFFERED, enough: float = offer.ENOUGH
) -> dict[str, float]:
    names = [name for name, _ in SKILLS]
    found = listed = fell_back = 0
    for goal, right in goals:
        chosen = offer.choose(goal, SKILLS, offered=offered, enough=enough)
        if chosen is None:
            fell_back += 1
            chosen = list(range(TODAY))
        found += names.index(right) in chosen
        listed += len(chosen)
    return {
        "right one listed": found / len(goals),
        "listed on average": listed / len(goals),
        "old list used": fell_back / len(goals),
    }


def baselines(goals: list[tuple[str, str]]) -> dict[str, float]:
    names = [name for name, _ in SKILLS]
    first = sum(names.index(right) < TODAY for _, right in goals) / len(goals)
    draw = random.Random(1)
    at_random = sum(
        right in draw.sample(names, offer.OFFERED) for _ in range(200) for _, right in goals
    )
    return {"today's first 20": first, f"{offer.OFFERED} at random": at_random / 200 / len(goals)}


SIZES = (21, 30, 50, 80, 120)
DRAWS = 200
VARIANTS = [(k, fill) for k in (5, 10, 15, 20) for fill in (False, True)]


def of_many(
    goals: list[tuple[str, str]], n: int, seed: int, k: int, fill: bool
) -> tuple[float, float, float]:
    """Part C: (right one listed, listed on average, right one among the first 20)."""
    pool = [*SKILLS, *more.MORE]
    draw = random.Random(seed)
    found = listed = first = 0
    for goal, right in goals:
        wanted = next(s for s in pool if s[0] == right)
        others = [s for s in pool if s[0] != right]
        for _ in range(DRAWS):
            skills = [wanted, *draw.sample(others, n - 1)]
            draw.shuffle(skills)
            names = [name for name, _ in skills]
            chosen = offer.listing(goal, skills, most=k, fill=fill)
            found += right in [names[at] for at in chosen]
            listed += len(chosen)
            first += names.index(right) < TODAY
    total = len(goals) * DRAWS
    return found / total, listed / total, first / total


def many(which: str) -> None:
    if which == "many-choose":
        for k, fill in VARIANTS:
            rows = [of_many([*CHOOSE, *HELD], n, 1, k, fill) for n in SIZES]
            better = all(found > first for found, _, first in rows)
            mean = sum(listed for _, listed, _ in rows) / len(rows)
            said = "  ".join(
                f"{n}: {r[0]:.3f}/{r[2]:.3f}" for n, r in zip(SIZES, rows, strict=True)
            )
            print(f"k={k:2} fill={fill!s:5} better={better!s:5} listed={mean:.1f}  {said}")
        return
    for label, goals in (("English", more.HELD), ("other languages", more.OTHER_HELD)):
        print(label, len(goals), "goals")
        for n in SIZES:
            found, listed, first = of_many(goals, n, 2, offer.OF_MANY, offer.FILL)
            print(f"  {n:3} skills: listed {found:.3f} (first 20: {first:.3f}), {listed:.1f} shown")


def main(which: str) -> None:
    if which.startswith("many-"):
        return many(which)
    if which == "choose":
        for offered in (3, 5, 8):
            for enough in (0.0, 1.0, 2.0, 3.0):
                english = measure(CHOOSE, offered=offered, enough=max(enough, 1e-9))
                other = measure(OTHER_CHOOSE, offered=offered, enough=max(enough, 1e-9))
                print(offered, enough, english, "| other languages:", other)
        return
    for label, goals in (("English", HELD), ("other languages", OTHER_HELD)):
        print(label, len(goals), "goals:", measure(goals))
        print("  baselines:", baselines(goals))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "choose")
