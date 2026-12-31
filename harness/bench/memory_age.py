"""Do older texts that count less, and neighbouring words that count more, help the search?
PROTOCOL-MEMORY-4.md.

`uv run python -m bench.memory_age --seeds 34 ... 43 --half-life H --least L --store FILE` is the
test run: it says for each point of the rule whether it holds. With several half-lives or shares it
is the choosing run, a table for each combination. No model, no network, no cost.

The rule leaves some things open. They are read here as follows.
- "First" is read in the text of the 2,000-token room.
- "Changed and implied" are two gates, one for each kind, not one for both together.
- "Two years" are the 24 added months of 30 days.
"""

from __future__ import annotations

import argparse
import inspect
import json
import random
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from itertools import product
from pathlib import Path
from typing import Any, cast

from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Found, Records, render
from theworker_harness.home import Home

from .memory import fill, interval
from .memory_names_2 import SENTENCE, SHORT, forms
from .memory_world import (
    _ABOUT,
    _NAMED,
    _NOTHING,
    ATTRIBUTES,
    DAYS,
    MONTHS,
    NAMES,
    PER_MONTH,
    Message,
    World,
    _around,
    make,
    month_end,
)

YEAR, THREE = "year", "three"
WORLDS = {YEAR: MONTHS, THREE: MONTHS + 24}  # the month at whose end it is asked
KINDS = ("changed", "unchanged", "implied")
FORMS = (SHORT, SENTENCE)
ROOM, SMALL = 2_000, 400  # tokens
MEASURES = ("right", "right_400", "first", "first_400")  # the last one has no vote
BEFORE, AGE, NEIGHBOURS, BOTH = "before", "age", "neighbours", "both"
# No harm: which kind, which measure, and what the lower end of the interval must be above.
NO_HARM = (
    ("unchanged", "right", -1.0),
    ("unchanged", "right_400", -3.0),
    ("changed", "right", -1.0),
    ("implied", "right", -1.0),
)
GAIN = ("first", "right_400")  # for changed facts, one of them is enough


@dataclass(frozen=True)
class Arm:
    name: str
    half_life: float  # days, 0: off
    least: float
    neighbours: bool


@dataclass(frozen=True)
class Answer:
    seed: int
    world: str
    arm: str
    form: str
    number: int  # of the question
    fact: int
    kind: str
    right: bool  # in the 2,000-token room
    right_400: bool
    first: bool  # of the values that the fact ever had, the first in the text is the present one
    first_400: bool
    tokens: int
    tokens_400: int


# (arm, question, room in tokens, the time of the question) -> the text that is returned
type Search = Callable[[Arm, str, int, datetime], str]


# --- The worlds -----------------------------------------------------------------------------------


def later(seed: int) -> list[Message]:
    """24 months of talk that names the same things and attributes and decides nothing. The same
    services are talked about much as in the year before."""
    names = list(NAMES)
    random.Random(seed).shuffle(names)  # the order that `make` draws first
    weights = [1 / (rank + 3) for rank in range(len(names))]
    rng = random.Random(f"later {seed}")
    found = []
    for month in range(MONTHS, WORLDS[THREE]):
        for _ in range(PER_MONTH):
            at = month_end(month) + timedelta(days=DAYS * rng.random())
            role = rng.choice(("person", "agent"))
            text = rng.choice(_NOTHING)
            if rng.random() < 0.35:
                name = rng.choices(names, weights)[0]
                if rng.random() < 0.45:
                    attribute = rng.choice(list(ATTRIBUTES))
                    text = rng.choice(_ABOUT).format(name=name, attribute=attribute)
                else:
                    text = rng.choice(_NAMED).format(name=name)
            found.append(Message(at, role, _around(rng, text)))
    return sorted(found, key=lambda m: m.at)


def world_of(seed: int, name: str) -> World:
    world = make(seed)
    if name == YEAR:
        return world
    return World(world.messages + later(seed), world.facts, world.questions, world.values)


# --- Asking ---------------------------------------------------------------------------------------


def knows_now() -> bool:
    """Whether the search of this code can be told the time: then it is the one that is built."""
    return "now" in inspect.signature(Records.search).parameters


def settings(arm: Arm) -> str:
    half = int(arm.half_life) if arm.half_life == int(arm.half_life) else arm.half_life
    return (
        f'[memory]\nuse = "words"\nhalf_life_days = {half}\nleast = {arm.least}\n'
        f"neighbours = {'true' if arm.neighbours else 'false'}\n"
    )


def real_search(home: Home) -> Search:
    """The search of this code. An arm is set in config.toml of the home."""

    def search(arm: Arm, question: str, room: int, now: datetime) -> str:
        text = settings(arm)
        if not home.config_file.exists() or home.config_file.read_text("utf-8") != text:
            home.config_file.write_text(text, "utf-8", newline="\n")
        records = Records(home.db)
        find = cast(Callable[..., Found], records.search)
        more: dict[str, Any] = {"now": now} if knows_now() else {}
        return render(find(home.owner, question, Reach(), limit=room, **more))

    return search


def ask(
    world: World, name: str, seed: int, arms: Sequence[Arm], search: Search, month: int = 0
) -> list[Answer]:
    """Every arm, both forms, both rooms, with the name of the messages."""
    now = month_end(month or WORLDS[name])
    found = []
    for arm in arms:
        for number, question in enumerate(world.questions):
            if question.kind not in KINDS or question.other_words:
                continue
            fact = world.facts[question.fact]
            present = fact.present(now)
            values = [s.value for s in fact.statements]
            for form, asked in forms(question, seed):
                texts = [search(arm, asked, room, now) for room in (ROOM, SMALL)]
                (right, first), (right_400, first_400) = (_read(t, values, present) for t in texts)
                found.append(
                    Answer(
                        seed,
                        name,
                        arm.name,
                        form,
                        number,
                        question.fact,
                        question.kind,
                        right,
                        right_400,
                        first,
                        first_400,
                        tokens(texts[0]),
                        tokens(texts[1]),
                    )
                )
    return found


def _read(text: str, values: Sequence[str], present: str | None) -> tuple[bool, bool]:
    named = {value: text.find(value) for value in values if value in text}
    first = bool(named) and min(named, key=lambda v: named[v]) == present
    return present in named, first


def run(seed: int, name: str, arms: Sequence[Arm], folder: Path) -> tuple[list[Answer], float]:
    """Fill a home once, then ask every arm on it. Also how long it took, in seconds."""
    start = time.monotonic()
    world = world_of(seed, name)
    home = fill(folder / f"{name}-{seed}", world, month_end(WORLDS[name]))
    try:
        found = ask(world, name, seed, arms, real_search(home))
    finally:
        home.db.close()
    return found, time.monotonic() - start


# --- Arms -----------------------------------------------------------------------------------------


def arms_of(half_lives: Sequence[float], shares: Sequence[float]) -> list[Arm]:
    """`before` and `neighbours` once, `age` and `both` for each combination."""
    pairs = list(product(half_lives, shares))
    least = shares[0]
    found = [Arm(BEFORE, 0, least, False), Arm(NEIGHBOURS, 0, least, True)]
    for half, share in pairs:
        tail = f" {half:g}/{share:g}" if len(pairs) > 1 else ""
        found += [Arm(AGE + tail, half, share, False), Arm(BOTH + tail, half, share, True)]
    return found


# --- Counting -------------------------------------------------------------------------------------


def compare(
    answers: Sequence[Answer],
    arm: str,
    measure: str,
    kind: str,
    world: str | None = None,
    form: str | None = None,
) -> dict[str, Any]:
    """One arm against `before`, paired by question. Without a world or a form: over all of them,
    with the facts drawn whole."""

    def of(name: str) -> dict[tuple[int, str, str, int], Answer]:
        return {
            (a.seed, a.world, a.form, a.number): a
            for a in answers
            if a.arm == name
            and a.kind == kind
            and world in (None, a.world)
            and form in (None, a.form)
        }

    mine, old = of(arm), of(BEFORE)
    if not mine or mine.keys() != old.keys():
        raise ValueError(f"{arm} and {BEFORE} were not asked the same questions")
    pairs = [
        ((a.seed, a.fact), int(getattr(a, measure)) - int(getattr(old[key], measure)))
        for key, a in mine.items()
    ]
    points, low, high = interval(pairs)
    return {
        "right": sum(getattr(a, measure) for a in mine.values()),
        "before": sum(getattr(a, measure) for a in old.values()),
        "asked": len(mine),
        "points": points,
        "low": low,
        "high": high,
        "won": sum(b > 0 for _, b in pairs),
        "lost": sum(b < 0 for _, b in pairs),
    }


def table(answers: Sequence[Answer], arm: str) -> list[dict[str, Any]]:
    worlds = list(dict.fromkeys(a.world for a in answers))
    return [
        {"world": world, "form": form, "kind": kind, "measure": measure}
        | compare(answers, arm, measure, kind, world, form)
        for world, form, kind, measure in product(worlds, FORMS, KINDS, MEASURES)
    ]


def judge(answers: Sequence[Answer], arm: str) -> dict[str, Any]:
    """The gates of the rule for one arm: no harm in each world and form, and the gain."""
    worlds = list(dict.fromkeys(a.world for a in answers))
    harm = []
    for world, form, (kind, measure, floor) in product(worlds, FORMS, NO_HARM):
        found = compare(answers, arm, measure, kind, world, form)
        where = {"world": world, "form": form, "kind": kind, "measure": measure, "above": floor}
        harm.append(where | found | {"holds": found["low"] > floor})
    gain = []
    for measure in GAIN:
        found = compare(answers, arm, measure, "changed")
        gain.append({"measure": measure} | found | {"holds": found["low"] > 0})
    mine = [a for a in answers if a.arm in (arm, BEFORE)]
    return {
        "harm": harm,
        "no_harm": all(g["holds"] for g in harm),
        "gain": gain,
        "gains": any(g["holds"] for g in gain),
        # A search that does not keep the room would be right by returning everything.
        "room_kept": all(a.tokens <= ROOM and a.tokens_400 <= SMALL for a in mine),
    }


def verdict(judged: dict[str, dict[str, Any]]) -> dict[str, str]:
    """What the rule says about the parts. The speed of HF08 is not measured here."""
    ok = {arm: j["no_harm"] and j["room_kept"] for arm, j in judged.items()}
    age = ok[AGE]
    neighbours = ok[NEIGHBOURS] and judged[NEIGHBOURS]["gains"]
    both = ""
    if age and neighbours:
        both = "does no harm: both stay" if ok[BOTH] else "does harm: only age stays"
        neighbours = ok[BOTH]
    gain = "with a gain" if judged[AGE]["gains"] else "without a gain, say so wherever described"
    return {
        AGE: f"on, {gain}" if age else "off, can be switched on",
        NEIGHBOURS: "stays if HF08 also passes" if neighbours else "taken out",
        BOTH: both or "not asked: the two do not both stay",
    }


def summary(answers: Sequence[Answer], arms: Sequence[Arm]) -> dict[str, Any]:
    others = [a.name for a in arms if a.name != BEFORE]
    texts = {(a.arm, a.seed, a.world, a.form, a.number): _seen(a) for a in answers}
    found: dict[str, Any] = {
        "arms": {
            a.name: {"half_life_days": a.half_life, "least": a.least, "neighbours": a.neighbours}
            for a in arms
        },
        "tables": {name: table(answers, name) for name in others},
        "judged": {name: judge(answers, name) for name in others},
        # An arm that returns just what `before` does may be one that the search did not hear.
        "changed_answers": {
            name: sum(
                seen != texts[BEFORE, *key[1:]] for key, seen in texts.items() if key[0] == name
            )
            for name in others
        },
    }
    worlds = {a.world for a in answers}
    if AGE in others:
        found["whole_rule"] = worlds == set(WORLDS)
        found["verdict"] = verdict(found["judged"])
    return found


def _seen(a: Answer) -> tuple[bool, bool, bool, bool, int, int]:
    return a.right, a.right_400, a.first, a.first_400, a.tokens, a.tokens_400


# --- Showing --------------------------------------------------------------------------------------


def _counts(row: dict[str, Any]) -> str:
    return (
        f"{row['before']:>5} -> {row['right']:>5} of {row['asked']:<5} +{row['won']}/-{row['lost']}"
        f"  {row['points']:+.1f} [{row['low']:+.1f}, {row['high']:+.1f}]"
    )


def show(found: dict[str, Any]) -> str:
    lines = []
    for arm, rows in found["tables"].items():
        setting = found["arms"][arm]
        judged = found["judged"][arm]
        lines.append(
            f"\n== {arm}: half_life_days {setting['half_life_days']:g}, least {setting['least']:g},"
            f" neighbours {setting['neighbours']}"
            f" ({found['changed_answers'][arm]} answers differ from before)"
        )
        lines.append("world form     kind      measure    before -> arm, won/lost, points [95%]")
        lines += [
            f"{r['world']:<5} {r['form']:<8} {r['kind']:<9} {r['measure']:<9} {_counts(r)}"
            for r in rows
        ]
        lines.append("No harm (lower end above the floor):")
        lines += [
            f"  {_word(g['holds'])} {g['world']:<5} {g['form']:<8} {g['kind']:<9}"
            f" {g['measure']:<9} above {g['above']:+.0f}: {_counts(g)}"
            for g in judged["harm"]
        ]
        lines.append("Gain, changed facts, over the worlds and forms (lower end above 0):")
        lines += [f"  {_word(g['holds'])} {g['measure']:<9} {_counts(g)}" for g in judged["gain"]]
        lines.append(f"{_word(judged['no_harm'])} {arm}: no harm")
        lines.append(f"{_word(judged['gains'])} {arm}: gain")
        lines.append(f"{_word(judged['room_kept'])} {arm}: every text is inside its room")
    if "verdict" in found:
        lines.append("\nWhat the rule says:")
        if not found["whole_rule"]:
            lines.append("  NOT THE WHOLE RULE: not every world was asked.")
        lines += [f"  {part}: {says}" for part, says in found["verdict"].items()]
    return "\n".join(lines)


def _word(holds: bool) -> str:
    return "holds" if holds else "FAILS"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--half-life", type=float, nargs="+", required=True, help="days")
    parser.add_argument("--least", type=float, nargs="+", required=True)
    parser.add_argument("--worlds", nargs="+", choices=list(WORLDS), default=list(WORLDS))
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--store", type=Path, required=True, help="write what was found here")
    args = parser.parse_args(argv)
    if not knows_now():
        parser.error("the search of this code takes no `now`: every arm would be `before`")
    arms = arms_of(args.half_life, args.least)
    start = time.monotonic()
    answers: list[Answer] = []
    with tempfile.TemporaryDirectory(prefix="worker-age-") as folder:
        tasks = [
            partial(run, seed, name, arms, Path(folder))
            for seed, name in product(args.seeds, args.worlds)
        ]
        for number, (found, seconds) in enumerate(_each(tasks, args.jobs), 1):
            answers += found
            one = found[0]
            print(
                f"{number}/{len(tasks)}: seed {one.seed}, {one.world}, {seconds:.0f} s",
                file=sys.stderr,
                flush=True,
            )
    # The tasks end in any order.
    answers.sort(key=lambda a: (a.seed, a.world != YEAR, a.arm, a.number, a.form != SHORT))
    result = {"seeds": args.seeds, "worlds": args.worlds, **summary(answers, arms)}
    args.store.write_text(json.dumps(result, indent=1) + "\n", "utf-8", newline="\n")
    print(show(result))
    print(f"\n{time.monotonic() - start:.0f} s", file=sys.stderr)
    return 0


type _Task = partial[tuple[list[Answer], float]]


def _each(tasks: Sequence[_Task], jobs: int) -> Any:
    if jobs <= 1:
        for task in tasks:
            yield task()
        return
    with ProcessPoolExecutor(jobs) as pool:
        for done in as_completed([pool.submit(task) for task in tasks]):
            yield done.result()


if __name__ == "__main__":
    raise SystemExit(main())
