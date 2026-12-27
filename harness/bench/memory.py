"""How often the search finds the value that holds now, after a year of changes: HF07.

`uv run python -m bench.memory --seeds 1 2 3`, about ten minutes. No model, no network, no cost.

The gate of PROTOCOL-MEMORY.md also had a notebook of facts. It did not pass and was taken out. To
run it again, take the code of commit 1ee0fb4. Its numbers are in results/memory.json.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach
from theworker_harness.context.records import TOLD_TOKENS, Records, render
from theworker_harness.core import chat
from theworker_harness.home import Home
from theworker_harness.store.db import stamp

from .memory_world import CHAT, MONTHS, Message, Question, World, make, month_end

SHARE = 0.20  # of the decisions are also written down with `worker remember`
DRAWS = 10_000
ENOUGH = 0.95  # right in month 1
WORSE = -3.0  # points: the lower end of month 12 against month 1 must be above this


@dataclass(frozen=True)
class Answer:
    seed: int
    month: int
    question: Question
    right: bool
    first: bool  # the first value named for it is the present one
    tokens: int


def fill(folder: Path, world: World, until: datetime) -> Home:
    """A home with what was said until that day, and with the notes of the person."""
    home = Home.open(folder)
    said = [m for m in world.messages if m.at <= until]
    said += [
        Message(s.at, "person", f"{fact.name} {fact.attribute}: {s.value}")
        for fact in world.facts
        for s in fact.statements
        if s.luck < SHARE and s.at <= until
    ]
    for start in range(0, len(said), CHAT):
        talk = chat.create_chat(home, home.owner, folder, title="Talk")
        with home.db.tx() as tx:
            tx.executemany(
                "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,?,?,?)",
                (
                    (f"m{talk}{at}", talk, m.role, m.text, stamp(m.at))
                    for at, m in enumerate(said[start : start + CHAT])
                ),
            )
    while Records(home.db).catch_up(home.owner):
        pass
    return home


def ask(home: Home, world: World, seed: int, month: int) -> list[Answer]:
    found = []
    for question in world.questions:
        if question.kind == "unanswerable":
            continue
        fact = world.facts[question.fact]
        present = fact.present(month_end(month))
        text = render(Records(home.db).search(home.owner, question.text, Reach()))
        places = {s.value: text.find(s.value) for s in fact.statements}
        named = {value: at for value, at in places.items() if at >= 0}
        first = bool(named) and min(named, key=lambda v: named[v]) == present
        found.append(Answer(seed, month, question, present in named, first, tokens(text)))
    return found


def run(seed: int, folder: Path, months: Sequence[int] = (1, MONTHS)) -> list[Answer]:
    world = make(seed)
    found = []
    for month in months:
        home = fill(folder / f"{seed}-{month}", world, month_end(month))
        found += ask(home, world, seed, month)
        home.db.close()
    return found


# --- Counting -------------------------------------------------------------------------------------


def interval(pairs: Sequence[tuple[tuple[int, int], int]]) -> tuple[float, float, float]:
    """The mean difference in points and its 95% interval, by draws of whole facts. `pairs`: which
    fact, and how much better one question did."""
    of: dict[tuple[int, int], list[int]] = {}
    for fact, better in pairs:
        of.setdefault(fact, []).append(better)
    groups = [(sum(g), len(g)) for g in of.values()]
    rng = random.Random(0)
    drawn = []
    for _ in range(DRAWS):
        picked = rng.choices(groups, k=len(groups))
        drawn.append(100 * sum(s for s, _ in picked) / sum(n for _, n in picked))
    drawn.sort()
    mean = 100 * sum(s for s, _ in groups) / sum(n for _, n in groups)
    low, high = drawn[int(DRAWS * 0.025)], drawn[int(DRAWS * 0.975)]
    return round(mean, 1), round(low, 1), round(high, 1)


def own_words(answers: Sequence[Answer], month: int) -> list[Answer]:
    """The questions that use the name in the messages, about changed and unchanged values."""
    return [
        a
        for a in answers
        if a.month == month
        and a.question.kind in ("changed", "unchanged")
        and not a.question.other_words
    ]


def right(answers: Sequence[Answer]) -> list[int]:
    return [sum(a.right for a in answers), len(answers)]


def holds(found: dict[str, Any]) -> bool:
    good, asked = found["month_1"]
    return bool(good >= ENOUGH * asked and found["month_12_minus_1"][1] > WORSE)


def summary(answers: Sequence[Answer]) -> dict[str, Any]:
    early, late = own_words(answers, 1), own_words(answers, MONTHS)
    rows = {}
    for month in (1, MONTHS):
        for kind in ("changed", "unchanged", "implied"):
            for other in (False, True):
                some = [
                    a
                    for a in answers
                    if (a.month, a.question.kind, a.question.other_words) == (month, kind, other)
                ]
                if some:
                    name = f"month {month}, {kind}" + (", other words" if other else "")
                    rows[name] = [*right(some), sum(a.first for a in some)]
    pairs = [
        ((a.seed, a.question.fact), int(a.right) - int(b.right))
        for a, b in zip(late, early, strict=True)
    ]
    found = {
        "rows": rows,
        "month_1": right(early),
        "month_12": right(late),
        "month_12_minus_1": interval(pairs),
        "most_tokens": max(a.tokens for a in answers),
        "room": TOLD_TOKENS,
    }
    return found | {"holds": holds(found)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    args = parser.parse_args()
    answers = []
    with tempfile.TemporaryDirectory(prefix="worker-memory-") as folder:
        for seed in args.seeds:
            answers += run(seed, Path(folder))
    print(json.dumps({"seeds": args.seeds, **summary(answers)}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
