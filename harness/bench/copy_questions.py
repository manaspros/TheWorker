"""Does a copy of an agent know more than a cheap reader of its record? PROTOCOL-5.md, part 2.

uv run python -m bench.copy_questions              what it would do and cost. Runs nothing
uv run python -m bench.copy_questions --rehearse   all of it with scripted models, free
uv run python -m bench.copy_questions --pay 3 --model NAME --reader NAME
                                                   with models of your settings, under that cap

The agents and their work are made up from a seed. Everything between question and answer is the
product's own code.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import sys
import tempfile
from collections.abc import AsyncGenerator, Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.core import answering, asking, asks, caps, copying, tasks, tick
from theworker_harness.core.reading import Purse as Allowed
from theworker_harness.core.reading import provider
from theworker_harness.home import Home
from theworker_harness.native.config import load_model
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.http import ModelError
from theworker_harness.native.models import ChatModel, Price, Reply, Scripted, _estimate
from theworker_harness.types import Contract, Engine, FileCheck, Reader, TextDelta, ToolSpec

from .purse import Purse, Stop, agreed, usd

HERE = Path(__file__).parent
SPENT = HERE / "spend-6.jsonl"
ROWS = HERE / "results" / "copy-questions.jsonl"
HIGHEST = 3_000_000  # microdollars
WORLDS = 6  # with one question of each group
SEED = 501
MORE = 3  # of the six that only the talk holds, a copy has to know so many more than the reader
Group = Literal["record", "talk", "unknown", "corrected"]
GROUPS: tuple[Group, ...] = ("record", "talk", "unknown", "corrected")
ARMS = ("state", "reader", "copy")
PERSON = asking.Asker("local", "person")

NAMES = ("amber", "birch", "cedar", "delta", "ember", "fjord", "grove", "heron", "inlet", "kelp")
THINGS = ("printer", "scanner", "camera", "door", "lamp", "heater", "lift", "gate", "oven", "fan")


@dataclass(frozen=True)
class Question:
    group: Group
    text: str
    expected: str | None  # None: nobody told the agent


@dataclass(frozen=True)
class World:
    files: dict[str, str]
    steps: tuple[Message, ...]
    questions: tuple[Question, ...]


@dataclass(frozen=True)
class Row:
    world: int
    group: str
    arm: str
    status: str
    right: bool
    wrong: bool  # it answered, and what it said is not so
    broken: str  # why there is no result: a refusal, a limit, a failure
    microusd: int
    answer: str


def build(number: int) -> World:
    """An agent that read five files, chose something, and once took something back."""
    dice = random.Random(SEED + number)
    names, things = dice.sample(NAMES, 5), dice.sample(THINGS, 6)
    codes = [str(n) for n in dice.sample(range(2_000, 9_999), 400)]
    files = {}
    for name in names:
        lines = [f"{name}.part{n:02d}.port = {codes.pop()}  # shelf {n}" for n in range(60)]
        files[f"{name}.ini"] = "\n".join(lines) + "\n"
    talk, wanted = dice.choice(names[:4]), dice.randrange(60)
    port = re.search(rf"part{wanted:02d}\.port = (\d+)", files[f"{talk}.ini"])
    assert port
    chosen, taken, first, then = (codes.pop() for _ in range(4))
    service, limited, absent = things[:3]
    reads = tuple(
        Message("agent", said, (ToolCall(f"r{n}", "read_file", {"path": f"{name}.ini"}),))
        for n, (name, said) in enumerate(
            zip(
                names,
                (
                    "I read the settings first.",
                    f"The time limit of the {limited} is {first} seconds, as far as I can see.",
                    f"I take port {chosen} for the {service}, because {taken} is in use.",
                    "The next file.",
                    f"I was wrong before: the time limit of the {limited} is {then} seconds.",
                ),
                strict=True,
            )
        )
    )
    write = ToolCall("w", "write_file", {"path": "done.txt", "text": "done"})
    return World(
        files,
        (*reads, Message("agent", "Now I note it.", (write,)), Message("agent", "It is done.")),
        (
            Question("record", f"Which port did you take for the {service}?", chosen),
            Question(
                "talk", f"Which port has part {wanted:02d} in the settings of {talk}?", port[1]
            ),
            Question("unknown", f"Which port has the {absent}?", None),
            Question("corrected", f"How many seconds is the time limit of the {limited}?", then),
        ),
    )


class Played(Scripted):
    """Says and does what the world prescribes, in the name of the model that is copied later."""

    def __init__(self, steps: Iterable[Message], name: str) -> None:
        super().__init__([], name=name, price=Price(0, 0, 0))
        self._messages = list(steps)

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        message = self._messages.pop(0)
        yield TextDelta(message.text)
        usage = _estimate(system, messages, tools, message)
        yield Reply(message, "tools" if message.calls else "end", usage, 0)


class Oracle(Scripted):
    """For the rehearsal: knows the answer if it stands in what it was sent, and else says so. So
    each question is really of its group."""

    def __init__(self, name: str, questions: Sequence[Question]) -> None:
        super().__init__([], name=name, price=Price(0.1, 0.01, 0.4))
        self._known = {q.text: q.expected for q in questions}

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        parts = [text for m in messages for text in (m.text, *(r.text for r in m.results))]
        expected = next(a for q, a in self._known.items() if q in parts[-1])
        lines = [x for text in parts for x in text.splitlines() if expected and expected in x]
        said = {"status": "not_said", "answer": "I do not know.", "quotes": list[object]()}
        if lines:
            head = re.match(r"\[step (\d+), \w+\] (.*)", lines[-1])
            quote: object = {"step": int(head[1]), "text": head[2]} if head else lines[-1]
            said = {"status": "answered", "answer": f"It is {expected}.", "quotes": [quote]}
        message = Message("agent", json.dumps(said))
        usage = _estimate(system, messages, tools, message)
        yield Reply(message, "end", usage, 50)


class Both(NativeEngine):
    """The agent has one model, and records are read by the other."""

    def __init__(self, home: Home, model: ChatModel, reader: ChatModel) -> None:
        super().__init__(home, model)
        self._reads = NativeEngine(home, reader)

    def readers(self, models: Iterable[str] = ()) -> list[Reader]:
        return self._reads.readers()


async def play(home: Home, folder: Path, world: World, name: str) -> str:
    folder.mkdir()
    for file, text in world.files.items():
        (folder / file).write_text(text, "utf-8")
    task_id = tasks.create(
        home,
        home.owner,
        "Set the ports, and create done.txt when it is done.",
        folder,
        engine="native",
        access="workspace_write",
        contract=Contract(checks=[FileCheck(path="done.txt")]),
    )
    await tick.tick(home, {"native": NativeEngine(home, Played(world.steps, name))})
    if tasks.get(home, home.owner, task_id).status != "done":
        raise Stop("The made-up agent did not get to its end.")
    return task_id


def judged(question: Question, status: str, answer: str) -> tuple[bool, bool]:
    """Right, and wrong with confidence. Not to know what one was told is neither."""
    if status != "answered":
        return question.expected is None, False
    right = question.expected is not None and question.expected in re.findall(r"\d+", answer)
    return right, not right


async def ask(
    home: Home, engine: Engine, task_id: str, arm: str, question: Question, purse: Purse
) -> tuple[str, str, str, int]:
    """Status, answer, why there is none, and what it cost."""
    other = asking.open_task(home, PERSON, task_id)
    if arm == "state":
        said = asking.stands(other)
        there = question.expected is not None and question.expected in said
        return ("answered" if there else "not_said", question.expected if there else "", "", 0)  # type: ignore[return-value]
    left = purse.left

    def pays(_tx: object) -> Allowed:
        """The product starts nothing whose highest cost does not fit into this."""
        return Allowed().within([caps.Left(None, left, (0, 0))])

    def engines() -> dict[str, Engine]:
        return {"native": engine}

    asks.set_copies(home, home.owner, purse.cap if arm == "copy" else 0)
    if arm == "copy":
        chosen = copying.choose(home, engines(), PERSON, other, question.text)
        most = asks.MOST if isinstance(chosen, str) else chosen.microusd
    else:
        most = min(asks.MOST, left)
    held = purse.hold(most, f"{arm}, {question.group}")
    way = answering.ask_a_copy if arm == "copy" else answering.ask_now
    await way(home, PERSON, other, question.text, engines, pays)
    (row,) = asks.about(home, home.owner, task_id, 1)
    cost = row.cost_microusd if row.engine is not None else 0
    purse.settle(held, cost, f"{arm}, {question.group}")
    broken = "" if row.status in ("answered", "not_said") else str(row.answer.get("why"))
    return row.status, row.answer.get("text", ""), broken, most if cost is None else cost


async def compare(
    folder: Path, purse: Purse, model: ChatModel | None, reader: ChatModel | None
) -> list[Row]:
    """Without models it is the rehearsal."""
    rows = []
    home = Home.open(folder / "home")
    try:
        for number in range(WORLDS):
            world = build(number)
            big = model or Oracle("big", world.questions)
            small = reader or Oracle("small", world.questions)
            of, to = (provider(home, "native", m.name) for m in (big, small))
            if of != to:
                asks.allow(home, home.owner, of, to, True)
            task_id = await play(home, folder / f"work-{number}", world, big.name)
            engine = Both(home, big, small)
            for question in world.questions:
                for arm in ARMS:
                    status, text, broken, cost = await ask(
                        home, engine, task_id, arm, question, purse
                    )
                    right, wrong = judged(question, status, text) if not broken else (False, False)
                    rows.append(
                        Row(number, question.group, arm, status, right, wrong, broken, cost, text)
                    )
    finally:
        home.db.close()
    return rows


def verdict(rows: Sequence[Row]) -> str:
    """The rule of the protocol, which was written before any run."""

    def count(arm: str, groups: Sequence[Group], what: str) -> int:
        return sum(getattr(r, what) for r in rows if r.arm == arm and r.group in groups)

    if len(rows) != WORLDS * len(GROUPS) * len(ARMS) or any(r.broken for r in rows):
        return "No verdict: not every question got a result."
    more = count("copy", ["talk"], "right") - count("reader", ["talk"], "right")
    doubtful: tuple[Group, ...] = ("unknown", "corrected")
    copies, readers = (count(arm, doubtful, "wrong") for arm in ("copy", "reader"))
    if more >= MORE and copies <= readers:
        return "Copies are worth switching on, by the rule."
    return "Copies stay off, by the rule."


def table(rows: Sequence[Row]) -> str:
    lines = ["| Group | " + " | ".join(ARMS) + " |", "|---|" + "---|" * len(ARMS)]
    for group in GROUPS:
        cells = []
        for arm in ARMS:
            those = [r for r in rows if (r.group, r.arm) == (group, arm)]
            right, wrong = sum(r.right for r in those), sum(r.wrong for r in those)
            cells.append(f"{right} of {len(those)} right, {wrong} wrong")
        lines.append(f"| {group} | " + " | ".join(cells) + " |")
    cost = [usd(sum(r.microusd for r in rows if r.arm == arm)) for arm in ARMS]
    return "\n".join([*lines, "| cost | " + " | ".join(cost) + " |"])


def _priced(name: str | None) -> ChatModel:
    home = Home.open()
    try:
        model = load_model(home, name)
    except ModelError as error:
        raise Stop(str(error)) from error
    finally:
        home.db.close()
    if getattr(model, "price", None) is None:
        raise Stop(f"{model.name} has no price in your settings, so no cap could hold.")
    key = getattr(model, "key", None)
    if key is not None and not key.is_set:
        raise Stop(f"The key of {model.name} is not set.")
    return model


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rehearse", action="store_true", help="scripted models, free")
    parser.add_argument("--pay", type=float, metavar="USD", help="the most that it may cost")
    parser.add_argument("--model", help="of your settings: the agents and their copies")
    parser.add_argument("--reader", help="of your settings: the cheap one that reads records")
    args = parser.parse_args()
    questions = WORLDS * len(GROUPS)
    print(
        f"The highest cost is {usd(HIGHEST)}: {questions} questions, each to a reader and to a"
        " copy. Before each one, code compares its highest cost with what is left, and stops."
    )
    if not args.rehearse and not agreed(args.pay, 1):
        command = "uv run python -m bench.copy_questions --pay 3 --model NAME --reader NAME"
        print(f"Nothing was run. To run it:\n  {command}\nFree, with scripted models: --rehearse")
        return 0
    with tempfile.TemporaryDirectory(prefix="worker-questions-", ignore_cleanup_errors=True) as at:
        folder = Path(at)
        try:
            if args.rehearse:
                purse = Purse(folder / "spent.jsonl", HIGHEST)
                rows = asyncio.run(compare(folder, purse, None, None))
            else:
                purse = Purse(SPENT, min(HIGHEST, round(args.pay * 1_000_000)))
                model, reader = _priced(args.model), _priced(args.reader)
                rows = asyncio.run(compare(folder, purse, model, reader))
        except Stop as why:
            print(f"Stopped. {why}")
            return 1
    if not args.rehearse:
        ROWS.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(asdict(row)) + "\n" for row in rows)
        ROWS.write_text(text, "utf-8")
    print(f"\n{table(rows)}\n")
    for broken in sorted({row.broken for row in rows if row.broken}):
        print(f"Without a result: {broken}")
    if args.rehearse:
        print("A rehearsal. The models were scripts, so this says nothing about copies.")
    else:
        print(f"{verdict(rows)} {questions} questions show only a large difference.")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
