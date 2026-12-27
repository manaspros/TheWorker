"""Do other names help the search find what was said under another word? PROTOCOL-MEMORY-2.md.

`uv run python -m bench.memory_names --seeds 4 5 6 7 8 9 10 11 12 13 --store FILE`. No model, no
network, no cost. The pairs that a person stores are drawn here: nobody has measured what real ones
do. The part in which the asker gives the names did not pass. Its code is that of commit b60e2da.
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
from .memory_world import MONTHS, NAMES, Question, make, month_end

STORED = (20, 50, 80)  # percent of the names whose pair is stored
FALSE = "stored 50, a tenth false"
SAME, OTHER, IMPLIED = "same name", "other name", "implied"
WORSE = -1.0  # points: the lower end on the same name must be above this
BETTER = 25.0  # points on other names, for the arm that decides
DECIDES = "stored 50"


@dataclass(frozen=True)
class Answer:
    seed: int
    arm: str
    number: int  # of the question
    fact: int
    kind: str
    right: bool
    first: bool  # the first value named for it is the present one
    tokens: int


def kind_of(question: Question) -> str:
    if question.kind == "implied":
        return IMPLIED
    return OTHER if question.other_words else SAME


def pairs(seed: int, share: int, *, false: bool = False) -> list[tuple[str, str]]:
    """(the name in the messages, the other one) for this share of all names."""
    rng = random.Random(f"stored {seed}")
    order = sorted(NAMES)
    rng.shuffle(order)
    chosen = order[: round(len(order) * share / 100)]
    found = [(name, NAMES[name]) for name in chosen]
    if false:
        for at in range(0, len(found), 10):
            wrong = rng.choice([n for n in order if n != found[at][0]])
            found[at] = (wrong, found[at][1])
    return found


def _asked(question: Question) -> bool:
    return question.kind != "unanswerable"


def arms(home: Home, folder: Path, seed: int) -> Iterator[str]:
    """Each arm. The pairs are stored as it needs them meanwhile."""
    yield "alone"
    for name, stored in [
        *((f"stored {share}", pairs(seed, share)) for share in STORED),
        (FALSE, pairs(seed, 50, false=True)),
    ]:
        for one, other in stored:
            names.add(home, home.owner, folder, one, other)
        yield name
        for pair in Names(home.db).all(home.owner):
            names.undo(home, home.owner, pair.id)


def run(seed: int, folder: Path, month: int = MONTHS) -> list[Answer]:
    world = make(seed)
    home = fill(folder / f"{seed}", world, month_end(month))
    found = []
    try:
        for arm in arms(home, folder / f"{seed}", seed):
            for number, question in enumerate(world.questions):
                if not _asked(question):
                    continue
                fact = world.facts[question.fact]
                present = fact.present(month_end(month))
                text = render(Records(home.db).search(home.owner, question.text, Reach()))
                at = {s.value: text.find(s.value) for s in fact.statements}
                named = {value: place for value, place in at.items() if place >= 0}
                first = bool(named) and min(named, key=lambda v: named[v]) == present
                found.append(
                    Answer(
                        seed,
                        arm,
                        number,
                        question.fact,
                        kind_of(question),
                        present in named,
                        first,
                        tokens(text),
                    )
                )
    finally:
        home.db.close()
    return found


# --- Counting -------------------------------------------------------------------------------------


def summary(answers: Sequence[Answer]) -> dict[str, Any]:
    names_of = list(dict.fromkeys(a.arm for a in answers))
    alone = {(a.seed, a.number): a for a in answers if a.arm == "alone"}
    rows: dict[str, Any] = {}
    for arm in names_of:
        mine = [a for a in answers if a.arm == arm]
        rows[arm] = {
            "mean_tokens": round(sum(a.tokens for a in mine) / len(mine)),
            "most_tokens": max(a.tokens for a in mine),
        }
        for kind in (SAME, OTHER, IMPLIED):
            some = [a for a in mine if a.kind == kind]
            better = [
                ((a.seed, a.fact), int(a.right) - int(alone[a.seed, a.number].right)) for a in some
            ]
            rows[arm][kind] = {
                "right": sum(a.right for a in some),
                "asked": len(some),
                "first": sum(a.first for a in some),
                "points": list(interval(better)),
                "won": sum(b > 0 for _, b in better),
                "lost": sum(b < 0 for _, b in better),
            }
    return {"rows": rows, "room": TOLD_TOKENS, "holds": holds(rows)}


def holds(rows: dict[str, Any]) -> bool:
    """The rule of the protocol for stored names."""
    voting = [arm for arm in rows if arm.startswith("stored ") and arm != FALSE]
    same = all(rows[arm][SAME]["points"][1] > WORSE for arm in voting)
    points, low, _ = rows[DECIDES][OTHER]["points"]
    return bool(same and points >= BETTER and low > 0)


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
