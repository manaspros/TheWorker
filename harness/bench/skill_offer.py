"""How often the skill that fits a goal is among those a run is told of (bench/PROTOCOL-SKILLS.md).

`python -m bench.skill_offer choose` tries variants on the goals that may be used for choosing.
`python -m bench.skill_offer held` measures the chosen numbers on the goals kept back.
"""

from __future__ import annotations

import random
import sys

from theworker_harness.skills import offer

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
    draw = random.Random(1)  # noqa: S311
    at_random = sum(
        right in draw.sample(names, offer.OFFERED) for _ in range(200) for _, right in goals
    )
    return {"today's first 20": first, f"{offer.OFFERED} at random": at_random / 200 / len(goals)}


def main(which: str) -> None:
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
