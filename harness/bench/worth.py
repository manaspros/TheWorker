"""The simulation of bench/PROTOCOL-SAVED.md: never saving, saving at once, and the rule.

uv run python -m bench.worth          chooses K on the tuning seeds, then the test seeds once
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from theworker_harness.core import worth

TUNING = range(1, 6)
TEST = range(101, 121)
CHOICES = (2, 3, 4, 6, 8)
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
    proven = tries = since = failures = 0
    for factor, works, stale in one.draws:
        if working is not None:
            working = working and not stale
            if working:
                proven += 1
                failures = 0
                continue
            failures += 1
        spent += one.tokens
        # The agent run after a failed script may repair it, as the rule or the policy says.
        seen = worth.Seen(proven, one.coming, one.tokens, tries, since)
        if policy(seen):
            spent += factor * max(one.tokens, worth.LEAST_TO_MAKE)
            tries, since = tries + 1, 0
            if works:
                working, failures = True, 0
        if failures >= 2:
            working, failures = None, 0
        proven, since = proven + 1, since + 1
    return spent


def rule(break_even: int) -> Policy:
    def make(seen: worth.Seen) -> bool:
        before, worth.BREAK_EVEN = worth.BREAK_EVEN, break_even
        try:
            return worth.judge(seen).answer == "make"
        finally:
            worth.BREAK_EVEN = before

    return make


def run(seed: int, jobs: int = JOBS, break_even: int | None = None) -> dict[str, dict[str, int]]:
    policies: dict[str, Policy] = {
        "never": lambda seen: False,
        "at once": lambda seen: True,
        "rule": rule(break_even or worth.BREAK_EVEN),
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
    tuning = {k: sum(run(s, break_even=k)["mix"]["rule"] for s in TUNING) for k in CHOICES}
    chosen = min(tuning, key=tuning.__getitem__)
    print("tuning, tokens per job summed over the seeds:", tuning, "chosen:", chosen)
    test = [{"seed": seed, "spent": run(seed, break_even=chosen)} for seed in TEST]
    stored = {"jobs": JOBS, "break_even": chosen, "tuning": tuning, "test": test}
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
