"""The simulation of bench/PROTOCOL-SAVED-4.md. It counts as core/saved.py does.

uv run python -m bench.worth     the test seeds, once
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from theworker_harness.core import worth

TEST = range(401, 421)
NUMBERS = (worth.WAIT, worth.GIVE_UP)  # those of round 3: nothing is chosen in round 4
JOBS = 2_000
MEDIAN_TOKENS = 30_000
SEEDS_WON = 15
POLICIES = ("never", "at once", "at once, limited", "rule")
STORED = Path(__file__).parent / "results" / "saved.json"


@dataclass(frozen=True)
class Population:
    mean: int  # times it is wanted; 1: exactly once
    coming: tuple[int | None, ...]  # due within 30 days; one is drawn
    works: float
    stale: float


POPULATIONS = {
    "once": Population(1, (None,), 0.75, 0.01),
    "again": Population(4, (None,), 0.75, 0.01),
    "ends soon": Population(3, (30, 4), 0.75, 0.01),
    "rare": Population(12, (4, 1), 0.75, 0.01),
    "judgement": Population(30, (30,), 0.05, 0.30),
    "stable": Population(60, (30,), 0.85, 0.01),
    "drifting": Population(60, (30,), 0.75, 0.15),
}
MIXES = {
    "A": (0.60, 0.15, 0.08, 0.07, 0.04, 0.04, 0.02),  # chooses the numbers
    "B": (0.20, 0.05, 0.25, 0.20, 0.10, 0.15, 0.05),
    "C": (0.50, 0.20, 0.00, 0.05, 0.20, 0.00, 0.05),
}


@dataclass(frozen=True)
class Job:
    tokens: int
    coming: int | None
    # For each time: the factor of a try to make, whether it works, whether one goes stale.
    draws: tuple[tuple[float, bool, bool], ...]


def job(population: Population, draw: random.Random) -> Job:
    times = 1
    if population.mean > 1:
        times += int(math.log(1 - draw.random()) / math.log(1 - 1 / population.mean))
    tokens = max(100, int(draw.lognormvariate(math.log(MEDIAN_TOKENS), 1.0)))
    coming = draw.choice(population.coming)
    draws = tuple(
        (
            draw.uniform(0.5, 1.5),
            draw.random() < population.works,
            draw.random() < population.stale,
        )
        for _ in range(times)
    )
    return Job(tokens, coming, draws)


def asks(policy: str, seen: worth.Seen, numbers: tuple[int, int]) -> bool:
    """Whether a run that has no script to repair is asked to save one."""
    wait, give_up = numbers
    if policy == "at once":
        return True
    if policy == "at once, limited":
        return seen.tries < give_up
    if policy == "never":
        return False
    return worth.judge(seen, worth.Numbers(wait, give_up)).answer == "make"


def spend(one: Job, policy: str, numbers: tuple[int, int]) -> float:
    give_up = numbers[1]
    spent = 0.0
    working: bool | None = None  # None: no script; False: one that is stale
    proven = tries = tried_proven = failures = passes = 0
    for factor, works, stale in one.draws:
        repair = False
        if working is not None:
            working = working and not stale
            if working:
                passes, failures = passes + 1, 0
                tries = 0 if passes >= worth.PAID else tries
                continue
            passes, failures, repair = 0, failures + 1, True
            if failures >= 2:  # suspended
                working, failures = None, 0
                tries, tried_proven = max(tries, 1), proven
        spent += one.tokens
        if repair:
            asked = policy == "at once" or (policy != "never" and tries < give_up)
        else:
            tokens = one.tokens if proven else None
            seen = worth.Seen(proven, one.coming, tokens, tries, proven - tried_proven)
            asked = asks(policy, seen, numbers)
        proven += 1
        if asked:
            spent += factor * max(one.tokens, worth.LEAST_TO_MAKE)
            tries, tried_proven = tries + 1, proven
            if works:
                working, failures, passes = True, 0, 0
    return spent


def run(seed: int, numbers: tuple[int, int] = NUMBERS, jobs: int = JOBS) -> dict[str, Any]:
    """Tokens a job, for each policy: of each kind alone and of each mix."""
    of: dict[str, dict[str, float]] = {}
    for name, population in POPULATIONS.items():
        draw = random.Random(f"{seed}:{name}")
        made = [job(population, draw) for _ in range(jobs)]
        of[name] = {p: sum(spend(j, p, numbers) for j in made) / jobs for p in POLICIES}
    return {
        "kinds": {n: {p: round(v) for p, v in spent.items()} for n, spent in of.items()},
        "mixes": {
            mix: {
                p: round(
                    sum(share * of[n][p] for share, n in zip(shares, POPULATIONS, strict=True))
                )
                for p in POLICIES
            }
            for mix, shares in MIXES.items()
        },
    }


def table(test: list[dict[str, Any]], of: str) -> dict[str, dict[str, Any]]:
    """The means over the seeds, of each kind or mix, and on how many the rule spent less than
    "at once, limited", and more."""
    found = {}
    for name in test[0]["spent"][of]:
        spent = [t["spent"][of][name] for t in test]
        found[name] = {
            "means": {p: round(sum(x[p] for x in spent) / len(spent)) for p in POLICIES},
            "less": sum(x["rule"] < x["at once, limited"] for x in spent),
            "more": sum(x["rule"] > x["at once, limited"] for x in spent),
        }
    return found


def verdict(test: list[dict[str, Any]]) -> bool:
    """Whether the one-off part of the rule is used, by what the protocol says."""
    return all(
        m["means"]["rule"] < m["means"]["at once, limited"] and m["less"] >= SEEDS_WON
        for m in table(test, "mixes").values()
    )


def main() -> None:
    test = [{"seed": seed, "spent": run(seed)} for seed in TEST]
    stored = {
        "jobs": JOBS,
        "numbers": {"wait": NUMBERS[0], "give_up": NUMBERS[1]},
        "test": test,
        "use_rule": verdict(test),
    }
    STORED.write_text(json.dumps(stored, indent=1) + "\n", "utf-8")
    print(json.dumps({of: table(test, of) for of in ("kinds", "mixes")}, indent=1))
    print("use_rule", stored["use_rule"])


if __name__ == "__main__":
    main()
