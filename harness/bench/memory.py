"""The gate for the notebook of decisions: PROTOCOL-MEMORY.md. No model, no network, no cost.

`uv run python -m bench.memory --seeds 101 102 103` for tuning. The seeds 1, 2 and 3 are run once:
`uv run python -m bench.memory --seeds 1 2 3 --store bench/results/memory.json`.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from theworker_harness.context.facts import Facts
from theworker_harness.context.facts import render as render_facts
from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach
from theworker_harness.context.records import TOLD_TOKENS, Records, render
from theworker_harness.core import chat
from theworker_harness.home import Home
from theworker_harness.store.db import stamp

from .memory_world import CHAT, MONTHS, Message, Question, World, make, month_end

SHARES = (0.05, 0.10, 0.20, 0.40)
AT = 0.20  # the share that decides
SMALL = 400  # tokens in all, reported beside it
DRAWS = 10_000


@dataclass(frozen=True)
class Answer:
    seed: int
    arm: str
    share: float
    month: int
    room: int
    question: Question
    right: bool
    first: bool | None  # the first value named for it is the present one. None: none is named
    tokens: int


class Store:
    """A home with what was said until one day, and what passed the door until then."""

    def __init__(self, folder: Path, world: World, until: datetime, *, talk: bool = True) -> None:
        self.home = Home.open(folder)
        self.world, self.until = world, until
        self.workspace = folder
        if talk:
            self._say([m for m in world.messages if m.at <= until])

    def _say(self, messages: Sequence[Message]) -> None:
        for start in range(0, len(messages), CHAT):
            talk = chat.create_chat(self.home, self.home.owner, self.workspace, title="Talk")
            with self.home.db.tx() as tx:
                tx.executemany(
                    "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,?,?,?)",
                    (
                        (f"m{talk}{at}", talk, m.role, m.text, stamp(m.at))
                        for at, m in enumerate(messages[start : start + CHAT])
                    ),
                )

    def _through(self, share: float) -> Iterable[tuple[str, str, datetime]]:
        """(name, value, when) of the statements that passed the door."""
        found = [
            (f"{fact.name} {fact.attribute}", s.value, s.at)
            for fact in self.world.facts
            for s in fact.statements
            if s.luck < share and s.at <= self.until
        ]
        return sorted(found, key=lambda one: one[2])

    def notes(self, share: float) -> None:
        self._say(
            [Message(at, "person", f"{name}: {value}") for name, value, at in self._through(share)]
        )

    def facts(self, share: float, *, false_every: int = 0) -> None:
        book = Facts(self.home.db)
        for number, (name, value, at) in enumerate(self._through(share)):
            planted = false_every and number % false_every == 0
            book.remember(
                self.home.owner, name, f"wrong-{number}" if planted else value, at=stamp(at)
            )

    def close(self) -> None:
        self.home.db.close()


def record_text(store: Store, question: str, room: int) -> str:
    records = Records(store.home.db)
    while records.catch_up(store.home.owner):
        pass
    return render(records.search(store.home.owner, question, Reach(), limit=room))


def facts_text(store: Store, question: str) -> str:
    return render_facts(Facts(store.home.db).search(store.home.owner, question, Reach()))


def judge(world: World, question: Question, text: str, book: str, until: datetime) -> Any:
    """(right, first)"""
    if question.kind == "unanswerable":
        return f"- {question.name} {question.attribute}" not in book, None
    fact = world.facts[question.fact]
    present = fact.present(until)
    places = {s.value: text.find(s.value) for s in fact.statements}
    named = {value: at for value, at in places.items() if at >= 0}
    first = min(named, key=lambda v: named[v]) == present if named else None
    return present in named, first


def run(seed: int, folder: Path) -> list[Answer]:
    world = make(seed)
    found: list[Answer] = []

    def ask(arm: str, share: float, month: int, texts: Any, rooms: Sequence[int]) -> None:
        until = month_end(month)
        for room in rooms:
            for question in world.questions:
                book, rest = texts(question.text, room)
                text = "\n".join(part for part in (book, rest) if part)
                right, first = judge(world, question, text, book, until)
                size = tokens(text)
                found.append(Answer(seed, arm, share, month, room, question, right, first, size))

    for month, shares in ((MONTHS, SHARES), (1, (AT,))):
        until = month_end(month)
        plain = Store(folder / f"{seed}-{month}", world, until)
        both = (TOLD_TOKENS, SMALL) if month == MONTHS else (TOLD_TOKENS,)
        books: list[tuple[str, float, float, int]] = [("facts", s, s, 0) for s in shares]
        if month == MONTHS:
            books += [("perfect", 1.0, 1.1, 0), ("false", AT, AT, 10)]
            ask("nothing", 0, month, lambda _q, _room: ("", ""), both)
        for arm, share, door, false_every in books:
            book = Store(folder / f"{seed}-{month}-{arm}-{share}", world, until, talk=False)
            book.facts(door, false_every=false_every)

            def with_facts(
                question: str, room: int, book: Store = book, plain: Store = plain
            ) -> tuple[str, str]:
                told = facts_text(book, question)
                left = room - tokens(told) - 1
                return told, record_text(plain, question, left) if left > 0 else ""

            ask(arm, share, month, with_facts, both)
            book.close()
        plain.close()
        for share in shares:
            noted = Store(folder / f"{seed}-{month}-notes-{share}", world, until)
            noted.notes(share)
            ask(
                "record",
                share,
                month,
                lambda q, room, noted=noted: ("", record_text(noted, q, room)),
                both,
            )
            noted.close()
    return found


# --- Counting -------------------------------------------------------------------------------------


def interval(pairs: Sequence[tuple[tuple[int, int], int]]) -> tuple[float, float, float]:
    """The mean difference in points and its 95% interval, by draws of whole facts. `pairs`: which
    fact, and how much better the first arm did on one question."""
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


def summary(answers: Sequence[Answer]) -> dict[str, Any]:
    def pick(**wanted: Any) -> list[Answer]:
        return [a for a in answers if all(getattr(a, k) == v for k, v in wanted.items())]

    rows = []
    arms = dict.fromkeys((a.arm, a.share, a.month, a.room) for a in answers)
    for arm, share, month, room in arms:
        mine = pick(arm=arm, share=share, month=month, room=room)
        row: dict[str, Any] = {"arm": arm, "share": share, "month": month, "room": room}
        for kind in ("changed", "unchanged", "implied", "unanswerable"):
            for other in (False, True):
                some = [
                    a for a in mine if (a.question.kind, a.question.other_words) == (kind, other)
                ]
                if some:
                    name = kind + (", other words" if other else "")
                    row[name] = [sum(a.right for a in some), len(some)]
                    if kind != "unanswerable":
                        row[name].append(sum(a.first is True for a in some))
        row["tokens"] = round(sum(a.tokens for a in mine) / len(mine))
        rows.append(row)

    def paired(one: list[Answer], two: list[Answer]) -> tuple[float, float, float]:
        return interval(
            [
                ((a.seed, a.question.fact), int(a.right) - int(b.right))
                for a, b in zip(one, two, strict=True)
            ]
        )

    def of(kinds: Sequence[str], own: bool, **wanted: Any) -> list[Answer]:
        return [
            a
            for a in pick(room=TOLD_TOKENS, **wanted)
            if a.question.kind in kinds and not (own and a.question.other_words)
        ]

    differences = {
        f"{share:.0%}": {
            kind: paired(
                of([kind], False, arm="facts", share=share, month=MONTHS),
                of([kind], False, arm="record", share=share, month=MONTHS),
            )
            for kind in ("changed", "unchanged", "implied")
        }
        for share in SHARES
    }
    changed, unchanged = differences[f"{AT:.0%}"]["changed"], differences[f"{AT:.0%}"]["unchanged"]
    passed = changed[0] >= 5 and changed[1] > 0 and unchanged[1] > -3
    arm = "facts" if passed else "record"
    kinds = ("changed", "unchanged")
    early = of(kinds, True, arm=arm, share=AT, month=1)
    late = of(kinds, True, arm=arm, share=AT, month=MONTHS)
    return {
        "questions": len(answers) // len(arms),
        "rows": rows,
        "facts_minus_record": differences,
        "facts_pass": passed,
        "kept": arm,
        "month_1": [sum(a.right for a in early), len(early)],
        "month_12": [sum(a.right for a in late), len(late)],
        "month_12_minus_1": paired(late, early),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--store", type=Path, help="write what was found to this file")
    args = parser.parse_args()
    answers = []
    with tempfile.TemporaryDirectory(prefix="worker-memory-") as folder:
        for seed in args.seeds:
            answers += run(seed, Path(folder))
            print(f"seed {seed} done", flush=True)
    found = {"seeds": args.seeds, **summary(answers)}
    text = json.dumps(found, indent=1)
    print(text)
    if args.store:
        args.store.write_text(text + "\n", "utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
