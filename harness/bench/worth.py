"""The simulation of bench/PROTOCOL-SAVED.md and -2.md: never, at once, and the rule.

uv run python -m bench.worth     chooses on the tuning seeds, then the test seeds once
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

from theworker_harness.core import worth

TUNING = range(1, 6)
TEST = range(201, 221)
CHOICES = tuple(product((1, 2, 3, 4), (1, 3, 6), (2, 3, 5)))  # K, wait, give up
PAID = worth.PAID
JOBS = 2_000
MEDIAN_TOKENS = 30_000
STORED = Path(__file__).parent / "results" / "saved.json"


@dataclass(frozen=True)
class Population:
    share: float
    mean: int  # occurrences
    coming: tuple[int | None, ...]  # due within 30 days; one is drawn
    works: float
    stale: float


POPULATIONS = {
    "ends soon": Population(0.50, 3, (None,), 0.75, 0.01),
    "rare": Population(0.20, 12, (4, 1), 0.75, 0.01),
    "judgement": Population(0.15, 30, (30,), 0.05, 0.30),
    "stable": Population(0.10, 60, (30,), 0.85, 0.01),
    "drifting": Population(0.05, 60, (30,), 0.75, 0.15),
}


@dataclass(frozen=True)
class Job:
    tokens: int
    coming: int | None
    # For each occurrence: the factor of a try to make, whether it works, whether one goes stale.
    draws: tuple[tuple[float, bool, bool], ...]


def job(population: Population, draw: random.Random) -> Job:
    times = 1 + int(math.log(1 - draw.random()) / math.log(1 - 1 / population.mean))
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


Policy = Callable[[worth.Seen], bool]


def spend(one: Job, policy: Policy) -> float:
    spent = 0.0
    working: bool | None = None  # None: no script; False: one that is stale
    proven = tries = since = failures = uses = 0
    for factor, works, stale in one.draws:
        if working is not None:
            working = working and not stale
            if working:
                proven, uses, failures = proven + 1, uses + 1, 0
                tries = 0 if uses >= PAID else tries
                continue
            failures += 1
        spent += one.tokens
        # The agent run after a failed script may repair it, as the rule or the policy says.
        seen = worth.Seen(proven, one.coming, one.tokens, tries, since)
        if policy(seen):
            spent += factor * max(one.tokens, worth.LEAST_TO_MAKE)
            tries, since = tries + 1, 0
            if works:
                working, failures, uses = True, 0, 0
        if failures >= 2:
            working, failures = None, 0
        proven, since = proven + 1, since + 1
    return spent


def rule(numbers: tuple[int, int, int]) -> Policy:
    def make(seen: worth.Seen) -> bool:
        before = worth.BREAK_EVEN, worth.WAIT, worth.GIVE_UP
        worth.BREAK_EVEN, worth.WAIT, worth.GIVE_UP = numbers
        try:
            return worth.judge(seen).answer == "make"
        finally:
            worth.BREAK_EVEN, worth.WAIT, worth.GIVE_UP = before

    return make


def run(
    seed: int, jobs: int = JOBS, numbers: tuple[int, int, int] | None = None
) -> dict[str, dict[str, int]]:
    policies: dict[str, Policy] = {
        "never": lambda seen: False,
        "at once": lambda seen: True,
        "rule": rule(numbers or (worth.BREAK_EVEN, worth.WAIT, worth.GIVE_UP)),
    }
    found: dict[str, dict[str, int]] = {}
    mix = dict.fromkeys(policies, 0.0)
    for name, population in POPULATIONS.items():
        draw = random.Random(f"{seed}:{name}")
        made = [job(population, draw) for _ in range(jobs)]
        spent = {p: sum(spend(j, policy) for j in made) / jobs for p, policy in policies.items()}
        found[name] = {p: round(value) for p, value in spent.items()}
        for p, value in spent.items():
            mix[p] += population.share * value
    found["mix"] = {p: round(value) for p, value in mix.items()}
    return found


def main() -> None:
    tuning = {n: sum(run(s, numbers=n)["mix"]["rule"] for s in TUNING) for n in CHOICES}
    chosen = min(tuning, key=tuning.__getitem__)
    print("best on the tuning seeds:", sorted(tuning.items(), key=lambda i: i[1])[:5])
    test: list[dict[str, Any]] = [
        {"seed": seed, "spent": run(seed, numbers=chosen)} for seed in TEST
    ]
    stored = {
        "jobs": JOBS,
        "numbers": {"break_even": chosen[0], "wait": chosen[1], "give_up": chosen[2]},
        "tuning": {",".join(map(str, n)): v for n, v in tuning.items()},
        "test": test,
    }
    STORED.write_text(json.dumps(stored, indent=1) + "\n", "utf-8")
    for name in (*POPULATIONS, "mix"):
        means = {
            p: round(sum(t["spent"][name][p] for t in test) / len(test))
            for p in ("never", "at once", "rule")
        }
        won = {
            p: sum(t["spent"][name]["rule"] < t["spent"][name][p] for t in test)
            for p in ("never", "at once")
        }
        print(name, means, "rule less than, of 20 seeds:", won)


if __name__ == "__main__":
    main()
