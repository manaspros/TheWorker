"""Do other names help the search find what was said under another word? PROTOCOL-MEMORY-2.md.

`uv run python -m bench.memory_names --seeds 4 5 6 7 8 9 10 11 12 13 --store FILE`. No model, no
network, no cost. The names that an asker gives and the pairs that a person stores are drawn here:
nobody has measured what real ones do.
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
from .memory_world import MONTHS, NAMES, Question, World, make, month_end

GUESSED = (0, 30, 60, 90)  # percent of the questions with the right name among those given
STORED = (20, 50, 80)  # percent of the names whose pair is stored
GIVEN = 3
FALSE = "stored 50, a tenth false"
SAME, OTHER, IMPLIED = "same name", "other name", "implied"
WORSE = -1.0  # points: the lower end on the same name must be above this
BETTER = 25.0  # points on other names, for the arm that decides
DECIDES = {"asker": "asker 60", "stored": "stored 50"}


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


def guesses(world: World, seed: int) -> dict[int, tuple[list[str], int]]:
    """For each question: wrong names, the place for the right one, and from which share on it is
    there. The shares are exact, for each kind of question by itself."""
    rng = random.Random(f"guess {seed}")
    said = sorted(NAMES)
    found = {}
    for kind in (SAME, OTHER, IMPLIED):
        numbers = [n for n, q in enumerate(world.questions) if _asked(q) and kind_of(q) == kind]
        rng.shuffle(numbers)
        for at, number in enumerate(numbers):
            wrong = rng.sample([n for n in said if n != world.questions[number].name], GIVEN)
            found[number] = (wrong, 100 * at // len(numbers))
    return found


def given(question: Question, wrong: Sequence[str], luck: int, share: int, seed: int) -> list[str]:
    if luck >= share:
        return list(wrong)
    right = question.name if question.other_words else NAMES[question.name]
    place = random.Random(f"place {seed} {question.fact}").randrange(GIVEN)
    return [right if at == place else name for at, name in enumerate(wrong)]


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


def arms(home: Home, folder: Path, world: World, seed: int) -> Iterator[tuple[str, Any]]:
    """Each arm, and what it gives with a question. The home is as the arm needs it meanwhile."""
    yield "alone", lambda number: []
    drawn = guesses(world, seed)
    for share in GUESSED:
        yield (
            f"asker {share}",
            lambda number, share=share: given(world.questions[number], *drawn[number], share, seed),
        )
    for name, stored in [
        *((f"stored {share}", pairs(seed, share)) for share in STORED),
        (FALSE, pairs(seed, 50, false=True)),
    ]:
        for one, other in stored:
            names.add(home, home.owner, folder, one, other)
        yield name, lambda number: []
        for pair in Names(home.db).all(home.owner):
            names.undo(home, home.owner, pair.id)


def run(seed: int, folder: Path, month: int = MONTHS) -> list[Answer]:
    world = make(seed)
    home = fill(folder / f"{seed}", world, month_end(month))
    found = []
    try:
        for arm, others in arms(home, folder / f"{seed}", world, seed):
            for number, question in enumerate(world.questions):
                if not _asked(question):
                    continue
                fact = world.facts[question.fact]
                present = fact.present(month_end(month))
                asked = Records(home.db).search(
                    home.owner, question.text, Reach(), others=others(number)
                )
                text = render(asked)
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


def holds(rows: dict[str, Any]) -> dict[str, bool]:
    """The rule of the protocol, for each of the two parts."""
    found = {}
    for part, decides in DECIDES.items():
        voting = [arm for arm in rows if arm.startswith(f"{part} ") and arm != FALSE]
        same = all(rows[arm][SAME]["points"][1] > WORSE for arm in voting)
        points, low, _ = rows[decides][OTHER]["points"]
        found[part] = bool(same and points >= BETTER and low > 0)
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
