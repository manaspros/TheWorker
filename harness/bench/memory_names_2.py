"""Do stored names make the search worse for the name that was asked? PROTOCOL-MEMORY-3.md.

`uv run python -m bench.memory_names_2 --seeds 24 25 26 27 28 29 30 31 32 33 --store FILE`. No
model, no network, no cost. The pairs are drawn here: nobody has measured what people store.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from theworker_harness.context.messages import tokens
from theworker_harness.context.names import Names
from theworker_harness.context.place import Reach
from theworker_harness.context.records import TOLD_TOKENS, Records, render
from theworker_harness.core import names
from theworker_harness.home import Home

from .memory import fill, interval
from .memory_names import BETTER, OTHER, SAME, WORSE, kind_of
from .memory_world import MONTHS, NAMES, Question, make, month_end

SHORT, SENTENCE = "short", "sentence"
DECIDES = "right 50"
# At least one word of each stands in no message (tests/bench_day/test_memory_names_2.py).
SENTENCES = (
    "Could you remind me which {attribute} {name} is using nowadays?",
    "Which {attribute} did we finally agree on for {name}, do you remember?",
    "I am setting up {name} on another machine and need its current {attribute}.",
    "Hey, what was the {attribute} for {name} again, the latest one?",
    "Before I continue with {name}, tell me the {attribute} that applies at present.",
    "A colleague wants to know the correct {attribute} of {name}.",
    "Does anyone recall what {attribute} {name} ended up with?",
    "Which {attribute} does {name} currently rely on, according to our conversations?",
)


@dataclass(frozen=True)
class Answer:
    seed: int
    arm: str
    form: str
    number: int  # of the question
    fact: int
    kind: str
    right: bool
    tokens: int


def pairs(seed: int, arm: str) -> list[tuple[str, str]]:
    """What the person stored, in this arm."""
    rng = random.Random(f"pairs {seed}")
    order = sorted(NAMES)
    rng.shuffle(order)
    if arm == "alone":
        return []
    if arm == "only false":
        return list(zip(order[::2], order[1::2], strict=True))
    if arm == "right 50":
        order = order[: len(order) // 2]
    found = [(name, NAMES[name]) for name in order]
    if arm == "a tenth false":
        for at in range(0, len(found), 10):
            wrong = rng.choice([n for n in order if n != order[at]])
            found[at] = (order[at], wrong)
    return found


ARMS = ("alone", "right 50", "right 100", "a tenth false", "only false")


def forms(question: Question, seed: int) -> Iterator[tuple[str, str]]:
    """The question as it is, and as a sentence. Two names for one fact get the same sentence."""
    yield SHORT, question.text
    name = NAMES[question.name] if question.other_words else question.name
    said = random.Random(f"sentence {seed} {question.fact}").choice(SENTENCES)
    yield SENTENCE, said.format(name=name, attribute=question.attribute)


def run(seed: int, folder: Path, month: int = MONTHS) -> list[Answer]:
    world, at = make(seed), folder / f"{seed}"
    home = fill(at, world, month_end(month))
    found = []
    try:
        for arm in ARMS:
            for one, other in pairs(seed, arm):
                names.add(home, home.owner, at, one, other)
            for number, question in enumerate(world.questions):
                if question.kind not in ("changed", "unchanged"):
                    continue
                present = world.facts[question.fact].present(month_end(month)) or ""
                for form, asked in forms(question, seed):
                    text = render(Records(home.db).search(home.owner, asked, Reach()))
                    kind, right = kind_of(question), present in text
                    found.append(
                        Answer(seed, arm, form, number, question.fact, kind, right, tokens(text))
                    )
            _none(home)
    finally:
        home.db.close()
    return found


def _none(home: Home) -> None:
    for pair in Names(home.db).all(home.owner):
        names.undo(home, home.owner, pair.id)


def summary(answers: Sequence[Answer]) -> dict[str, Any]:
    alone = {(a.seed, a.form, a.number): a.right for a in answers if a.arm == "alone"}
    rows: dict[str, Any] = {}
    for form in (SHORT, SENTENCE):
        rows[form] = {}
        for arm in ARMS:
            mine = [a for a in answers if (a.arm, a.form) == (arm, form)]
            row: dict[str, Any] = {"most_tokens": max(a.tokens for a in mine)}
            for kind in (SAME, OTHER):
                some = [a for a in mine if a.kind == kind]
                better = [
                    ((a.seed, a.fact), int(a.right) - int(alone[a.seed, form, a.number]))
                    for a in some
                ]
                row[kind] = {
                    "right": sum(a.right for a in some),
                    "asked": len(some),
                    "points": list(interval(better)),
                    "won": sum(b > 0 for _, b in better),
                    "lost": sum(b < 0 for _, b in better),
                }
            rows[form][arm] = row
    return {"rows": rows, "room": TOLD_TOKENS, "holds": holds(rows)}


def holds(rows: dict[str, Any]) -> dict[str, bool]:
    """The rule of the protocol, for each form."""
    found = {}
    for form, arms in rows.items():
        same = all(row[SAME]["points"][1] > WORSE for arm, row in arms.items() if arm != "alone")
        points, low, _ = arms[DECIDES][OTHER]["points"]
        found[form] = bool(same and points >= BETTER and low > 0)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--store", type=Path, help="write what was found to this file")
    args = parser.parse_args()
    answers = []
    with tempfile.TemporaryDirectory(prefix="worker-names-") as folder:
        for seed in args.seeds:
            answers += run(seed, Path(folder))
    text = json.dumps({"seeds": args.seeds, **summary(answers)}, indent=1)
    print(text)
    if args.store:
        args.store.write_text(text + "\n", "utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
