"""Does the record of what was said stay quick and useful when it is large?

The same 200 facts are hidden in 1,000 texts and in 1,000,000, and each is asked for with a question
in our own words around the same names. Every name also stands in other texts, more of them the
larger the record is. A fact counts as found when its whole sentence is in the returned text, which
has the same limit of 2,000 tokens in both. Every second question is asked as a run asks it: only
for its own folder, one of ten. No model is called and nothing leaves this computer.

`uv run python -m bench.record --store bench/results/record.json` takes about half an hour and 1 GB.
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
import time
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach, project_of
from theworker_harness.context.records import TOLD_TOKENS, Records, render
from theworker_harness.core import chat
from theworker_harness.home import Home

SMALL, LARGE = 1_000, 1_000_000
ASKED = 200
MAX_MS = 250
ALLOWED = 0.02
_CHATS, _FOLDERS = 100, 10
_FACTS = (
    ("The {thing} of {a} {b} is {value}.", "What is the {thing} of {a} {b}?"),
    ("For {a} {b} we settled on {value} as its {thing}.", "Which {thing} does {a} {b} have?"),
)
_THINGS = ("port", "region", "owner", "budget", "branch", "colour", "deadline", "limit")


@dataclass(frozen=True)
class Size:
    texts: int
    asked: int
    found: int
    median_ms: float
    p95_ms: float
    most_tokens: int
    indexed_s: float
    file_mb: int


def _word(rng: random.Random) -> str:
    return "".join(rng.choice("bdfgklmnprstvz") + rng.choice("aeiou") for _ in range(3))


class World:
    def __init__(self, seed: int) -> None:
        rng = random.Random(seed)
        self.names = sorted({_word(rng) for _ in range(2_000)})
        self.common = sorted({_word(rng) + "s" for _ in range(6_000)})
        rng.shuffle(self.common)
        self.weights = [1 / (at + 3) for at in range(len(self.common))]
        self.facts: list[tuple[str, str]] = []
        self.chat_of: dict[str, int] = {}
        for _ in range(ASKED):
            a, b = rng.sample(self.names, 2)
            said, asked = rng.choice(_FACTS)
            parts = {"a": a, "b": b, "thing": rng.choice(_THINGS)}
            value = f"{_word(rng)}{rng.randrange(1000)}"
            self.facts.append((said.format(**parts, value=value), asked.format(**parts)))

    def texts(self, count: int, seed: int) -> Iterator[str]:
        rng = random.Random(seed)
        places = dict(zip(rng.sample(range(min(count, SMALL)), ASKED), self.facts, strict=True))
        self.chat_of = {fact[0]: at % _CHATS for at, fact in places.items()}
        for at in range(count):
            if at in places:
                yield places[at][0]
                continue
            said = rng.choices(self.common, self.weights, k=rng.randrange(8, 36))
            for word in (rng.choice(self.names), rng.choice(_THINGS)):
                said.insert(rng.randrange(len(said)), word)
            yield " ".join(said).capitalize() + "."


def _folder(folder: Path, number: int) -> Path:
    return folder / f"work{number % _FOLDERS}"


def _fill(home: Home, folder: Path, texts: Iterator[str]) -> None:
    for number in range(_FOLDERS):
        _folder(folder, number).mkdir(exist_ok=True)
    chats = [
        chat.create_chat(home, home.owner, _folder(folder, n), title=f"Talk {n}")
        for n in range(_CHATS)
    ]
    rows = (
        (f"m{at}", chats[at % _CHATS], text, f"2026-01-01T00:00:00.{at:06}Z")
        for at, text in enumerate(texts)
    )
    with home.db.tx() as tx:
        tx.executemany(
            "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,'person',?,?)",
            rows,
        )


def measure(folder: Path, texts: int, seed: int = 1) -> Size:
    world = World(seed)
    home = Home.open(folder / f"home{texts}")
    try:
        _fill(home, folder, world.texts(texts, seed))
        records = Records(home.db)
        began = time.perf_counter()
        while records.catch_up(home.owner):
            pass
        indexed = time.perf_counter() - began
        found, most, took = 0, 0, []
        for number, (said, asked) in enumerate(world.facts):
            place = project_of(home.db, home.owner, _folder(folder, world.chat_of[said]))
            reach = Reach(place) if number % 2 else Reach()
            began = time.perf_counter()
            answer = render(records.search(home.owner, asked, reach))
            took.append((time.perf_counter() - began) * 1000)
            found += said in answer
            most = max(most, tokens(answer))
        size = sum(p.stat().st_size for p in home.path.glob("worker.db*")) // 2**20
    finally:
        home.db.close()
    return Size(texts, ASKED, found, *_times(took), most, round(indexed, 1), size)


def _times(took: Sequence[float]) -> tuple[float, float]:
    ordered = sorted(took)
    return round(ordered[len(ordered) // 2], 1), round(ordered[int(len(ordered) * 0.95)], 1)


def holds(small: Size, large: Size) -> bool:
    lost = (small.found - large.found) / small.asked
    return lost <= ALLOWED and large.p95_ms < MAX_MS and large.most_tokens <= TOLD_TOKENS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--texts", type=int, default=LARGE)
    parser.add_argument("--store", type=Path, help="write what was found to this file")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="worker-record-") as folder:
        small, large = (measure(Path(folder), n) for n in (SMALL, args.texts))
    found = {"small": asdict(small), "large": asdict(large), "holds": holds(small, large)}
    text = json.dumps(found, indent=1)
    print(text)
    if args.store:
        args.store.write_text(text + "\n", "utf-8", newline="\n")
    return 0 if found["holds"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
