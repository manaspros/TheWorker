"""Do older texts that count less, and neighbouring words that count more, help the search?
PROTOCOL-MEMORY-4.md.

`uv run python -m bench.memory_age --seeds 34 ... 43 --half-life H --least L --store FILE` is the
test run: it says for each point of the rule whether it holds. With several half-lives or shares it
is the choosing run, a table for each combination and which one the rule chooses. With `--before`
only today's search is measured, also by code that knows no `now`. No model, no network, no cost.
"""

from __future__ import annotations

import argparse
import inspect
import json
import random
import re
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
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
NO_HARM = tuple((kind, "right", -1.0) for kind in KINDS)
# Only after one year: after three, `before` is right once or never in the small room.
NO_HARM_SMALL = tuple((kind, "right_400", -3.0) for kind in KINDS)
OLD = 10.0  # points that `age` and `both` win after three years, over all kinds and forms
CLOSE = 0.5  # points: combinations this close are decided by the shorter half-life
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


# The number of a chat is drawn anew in each run, and four of its digits can be a port by chance.
_CHAT = re.compile(r"\([a-z]+_[0-9a-f]+\)")


def _read(text: str, values: Sequence[str], present: str | None) -> tuple[bool, bool]:
    text = _CHAT.sub("()", text)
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
    kind: str | None,
    world: str | None = None,
    form: str | None = None,
) -> dict[str, Any]:
    """One arm against `before`, paired by question. Without a kind, world or form: over all,
    with the facts drawn whole."""

    def of(name: str) -> dict[tuple[int, str, str, int], Answer]:
        return {
            (a.seed, a.world, a.form, a.number): a
            for a in answers
            if a.arm == name
            and kind in (None, a.kind)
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


def old_answers(answers: Sequence[Answer], arm: str) -> dict[str, Any] | None:
    """The gate for `age` and `both`. None: the three years were not asked."""
    if not any(a.world == THREE for a in answers):
        return None
    found = compare(answers, arm, "right", None, THREE)
    enough = 100 * (found["right"] - found["before"]) >= OLD * found["asked"]
    return found | {"holds": enough and found["low"] > 0}


def judge(answers: Sequence[Answer], arm: str) -> dict[str, Any]:
    """The gates of the rule for one arm: no harm, the gain and, with age, the old answers."""
    worlds = list(dict.fromkeys(a.world for a in answers))
    harm = []
    for world, form in product(worlds, FORMS):
        for kind, measure, floor in NO_HARM + (NO_HARM_SMALL if world == YEAR else ()):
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
        "old": None if arm.startswith(NEIGHBOURS) else old_answers(answers, arm),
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
    old = judged[AGE]["old"]
    if old is None:
        lost = "old answers: not asked"
    elif old["holds"]:
        lost = "old answers are won back"
    else:
        lost = "old answers are NOT won back, write the loss wherever the memory is described"
    return {
        AGE: f"on, {gain}; {lost}" if age else f"off, can be switched on; {lost}",
        NEIGHBOURS: "stays if HF08 also passes" if neighbours else "taken out",
        BOTH: both or "not asked: the two do not both stay",
    }


@dataclass(frozen=True)
class Candidate:
    half_life: float
    least: float
    right: int  # in 2,000 tokens, over all kinds, forms and worlds
    asked: int
    harmless: bool


def choose(candidates: Sequence[Candidate]) -> Candidate | None:
    """Of those that do no harm the one that is most often right. Of those within `CLOSE` points of
    it the one with the shortest half-life, then the most right, then the largest `least`."""
    harmless = [c for c in candidates if c.harmless]
    if not harmless:
        return None
    best = max(c.right for c in harmless)
    close = [c for c in harmless if 100 * (best - c.right) <= CLOSE * c.asked]
    return min(close, key=lambda c: (c.half_life, -c.right, -c.least))


def chosen(
    answers: Sequence[Answer], arms: Sequence[Arm], judged: dict[str, Any], kind: str
) -> dict[str, Any]:
    """Which combination the rule chooses, by the arms of one kind: `age` or `both`."""
    candidates = []
    for arm in arms:
        if arm.name.split()[0] == kind:
            mine = [a.right for a in answers if a.arm == arm.name]
            harmless = judged[arm.name]["no_harm"] and judged[arm.name]["room_kept"]
            candidates.append(Candidate(arm.half_life, arm.least, sum(mine), len(mine), harmless))
    best = choose(candidates)
    return {
        "candidates": [asdict(c) for c in candidates],
        "chosen": None if best is None else asdict(best),
    }


def counts(answers: Sequence[Answer]) -> list[dict[str, Any]]:
    """How often `before` is right."""
    cells: dict[tuple[str, str, str], list[Answer]] = {}
    for a in answers:
        if a.arm == BEFORE:
            cells.setdefault((a.world, a.form, a.kind), []).append(a)
    return [
        {"world": world, "form": form, "kind": kind, "asked": len(some)}
        | {measure: sum(getattr(a, measure) for a in some) for measure in MEASURES}
        for (world, form, kind), some in cells.items()
    ]


def summary(answers: Sequence[Answer], arms: Sequence[Arm]) -> dict[str, Any]:
    others = [a.name for a in arms if a.name != BEFORE]
    texts = {(a.arm, a.seed, a.world, a.form, a.number): _seen(a) for a in answers}
    found: dict[str, Any] = {
        "arms": {
            a.name: {"half_life_days": a.half_life, "least": a.least, "neighbours": a.neighbours}
            for a in arms
        },
        "before": counts(answers),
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
    if others:
        found["whole_rule"] = {a.world for a in answers} == set(WORLDS)
    if AGE in others:
        found["verdict"] = verdict(found["judged"])
    elif others:
        found["choice"] = {
            kind: chosen(answers, arms, found["judged"], kind) for kind in (AGE, BOTH)
        }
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
    lines = ["== before: how often right", "world form     kind      asked  " + " ".join(MEASURES)]
    lines += [
        f"{r['world']:<5} {r['form']:<8} {r['kind']:<9} {r['asked']:<6} "
        + " ".join(f"{r[m]:>{len(m)}}" for m in MEASURES)
        for r in found["before"]
    ]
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
        if old := judged["old"]:
            lines.append(
                f"{_word(old['holds'])} {arm}: old answers, after three years, all kinds and forms"
                f" (at least +{OLD:.0f}, lower end above 0): {_counts(old)}"
            )
    if "verdict" in found:
        lines.append("\nWhat the rule says:")
        if not found["whole_rule"]:
            lines.append("  NOT THE WHOLE RULE: not every world was asked.")
        lines += [f"  {part}: {says}" for part, says in found["verdict"].items()]
    if "choice" in found:
        lines.append("\nWhat the rule chooses (`age` decides: it can stay without the neighbours):")
        if not found["whole_rule"]:
            lines.append("  NOT THE WHOLE RULE: not every world was asked.")
        for kind, one in found["choice"].items():
            best = one["chosen"]
            says = "no combination does no harm"
            if best:
                says = (
                    f"half_life_days {best['half_life']:g}, least {best['least']:g}: right"
                    f" {best['right']} of {best['asked']}"
                )
            lines.append(f"  by `{kind}`: {says}")
    return "\n".join(lines)


def _word(holds: bool) -> str:
    return "holds" if holds else "FAILS"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--half-life", type=float, nargs="+", help="days")
    parser.add_argument("--least", type=float, nargs="+")
    parser.add_argument("--before", action="store_true", help="today's search alone")
    parser.add_argument("--worlds", nargs="+", choices=list(WORLDS), default=list(WORLDS))
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--store", type=Path, required=True, help="write what was found here")
    args = parser.parse_args(argv)
    if args.before:
        arms = [Arm(BEFORE, 0, 0, False)]
    elif not (args.half_life and args.least):
        parser.error("--half-life and --least are needed, or --before")
    elif not knows_now():
        parser.error("the search of this code takes no `now`: every arm would be `before`")
    else:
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
