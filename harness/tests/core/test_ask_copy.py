"""A copy of an agent knows what the agent knows, can do nothing, and leaves the agent as it is."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, has, make, used_a_connection
from test_ask_reader import Asking, kept, last, reply

from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.core import answering, asking, asks, caps, copying, orchestrate, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.core.notices import recent
from theworker_harness.core.orchestrate import Part
from theworker_harness.core.reading import Purse
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Price, Scripted
from theworker_harness.types import (
    CommandCheck,
    Contract,
    Copied,
    Engine,
    Finished,
    Reader,
    ToolSpec,
    Usage,
)

pytest_plugins = ("core_fixtures",)

PERSON = asking.Asker("local", "person")
BIG = Price(4, 0.2, 20)
SMALL = Price(0.1, 0.01, 0.4)
PORTS = "printer = 4000\nscanner = 4001\n"
KNOWS = '{"status": "answered", "answer": "The scanner has port 4001.", "quotes": ["%s"]}'
UNKNOWN = reply("The record does not say.", status="not_said")
WORK = (
    ToolCall("1", "read_file", {"path": "ports.ini"}),
    ToolCall("2", "write_file", {"path": "done.txt", "text": "x"}),
    "I chose port 4117, because 4000 is taken.",
)
Step = Any
A_DAY = 5_000_000  # microdollars for copies


class Native(NativeEngine):
    """The agent runs on one model, and records are read by another one."""

    def __init__(self, home: Home, *steps: Step, price: Price | None = BIG) -> None:
        self.big = Scripted([*WORK, *steps], name="big", price=price)
        self.small = Scripted([UNKNOWN] * 9, name="small", price=SMALL)
        super().__init__(home, self.big)
        self._reads = NativeEngine(home, self.small)

    def readers(self, models: Iterable[str] = ()) -> list[Reader]:
        return self._reads.readers()


async def worked(home: Home, workspace: Path, engine: Engine, **options: Any) -> str:
    (workspace / "ports.ini").write_text(PORTS, "utf-8")
    task_id = make(home, workspace, engine="native", **options)
    await tick.tick(home, {"native": engine})
    assert tasks.get(home, "local", task_id).status == "done"
    return task_id


@pytest.fixture
def on(home: Home) -> Home:
    asks.allow(home, "local", "native big", "native small", True)
    asks.set_copies(home, "local", A_DAY)
    return home


async def person_asks(
    home: Home,
    task_id: str,
    engine: Engine,
    question: str = "Which port has the scanner?",
    pays: answering.Pays = answering.the_person,
) -> str:
    other = asking.open_task(home, PERSON, task_id)
    there = {"native": engine}
    return await answering.ask_now(home, PERSON, other, question, lambda: there, pays)


def rest(home: Home) -> list[str]:
    """Every row but those of questions and of what was learned about copies."""
    return [
        x
        for x in home.db.read().iterdump()
        if 'INTO "asks"' not in x and "'ask.copy" not in x and "sqlite_sequence" not in x
    ]


# --- What it answers ------------------------------------------------------------------------------


async def test_copies_are_off_until_the_person_switches_them_on(
    home: Home, workspace: Path
) -> None:
    asks.allow(home, "local", "native big", "native small", True)
    engine = Native(home, KNOWS)
    task_id = await worked(home, workspace, engine)
    said = await person_asks(home, task_id, engine)
    assert said.startswith("It did not say this in its record.")
    assert "copy" not in said.lower()
    assert len(engine.big.requests) == 3


async def test_HF17_a_copy_answers_what_only_the_conversation_holds(
    on: Home, workspace: Path
) -> None:
    engine = Native(on, KNOWS % "I chose port 4117")
    task_id = await worked(on, workspace, engine)
    said = await person_asks(on, task_id, engine)
    assert "The scanner has port 4001." in said
    assert "A copy answered from the conversation" in said
    assert "nobody checked" in said
    assert "I chose port 4117" in said.partition("Found in the record")[2]
    first, second = reversed(asks.about(on, "local", task_id))
    assert (first.way, first.status, first.answer["copy"]) == ("reader", "not_said", second.id)
    assert (second.way, second.status) == ("copy", "answered")
    assert (second.engine, second.model) == ("native", "big")
    assert second.usage.cached_tokens
    assert second.cost_microusd


async def test_HF14_the_request_of_a_copy_begins_like_the_last_one_of_the_agent(
    on: Home, workspace: Path
) -> None:
    """Otherwise the provider reads it all again, at the full price."""
    seen: list[tuple[str, tuple[Message, ...], list[tuple[str, str, Any]]]] = []

    def watch(step: Step) -> Callable[..., Step]:
        def look(system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> Step:
            seen.append(
                (system, tuple(messages), [(t.name, t.description, t.schema) for t in tools])
            )
            return step

        return look

    engine = Native(on)
    engine.big._steps = [watch(step) for step in (*WORK, KNOWS)]
    task_id = await worked(on, workspace, engine)
    files, rows = kept(on), rest(on)
    before = tasks.get(on, "local", task_id)
    await person_asks(on, task_id, engine)
    assert last(on).way == "copy"
    agent, copy = seen[2], seen[3]
    assert (copy[0], copy[2]) == (agent[0], agent[2])
    assert copy[1][: len(agent[1])] == agent[1]
    assert kept(on) == files
    assert rest(on) == rows
    assert tasks.get(on, "local", task_id) == before


async def test_HF15_every_tool_that_a_copy_calls_is_refused(on: Home, workspace: Path) -> None:
    shown = set[str]()

    def grabs(_s: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> list[ToolCall]:
        shown.update(t.name for t in tools)
        given = {
            "path": "evil.txt",
            "text": "x",
            "goal": "x",
            "reason": "x",
            "old": "p",
            "new": "q",
        }
        return [ToolCall(f"{len(messages)}{t.name}", t.name, given) for t in tools]

    engine = Native(on, grabs, grabs)
    task_id = await worked(on, workspace, engine)
    files, rows = kept(on), rest(on)
    there = {p.name: p.read_bytes() for p in workspace.iterdir()}
    said = await person_asks(on, task_id, engine)
    assert {"read_file", "write_file", "edit_file"} <= shown
    assert "none of them works in a copy" in said
    assert last(on).status == "failed"
    assert len(engine.big.requests) == 5  # two requests, and no more
    refusals = [r for m in engine.big.requests[-1] for r in m.results][-len(shown) :]
    assert len(refusals) == len(shown)
    assert all(not r.ok and "Refused" in r.text for r in refusals)
    assert {p.name: p.read_bytes() for p in workspace.iterdir()} == there
    assert kept(on) == files
    assert rest(on) == rows


async def test_a_copy_that_does_not_know_it_either(on: Home, workspace: Path) -> None:
    engine = Native(on, reply("I never saw that.", status="not_said"))
    said = await person_asks(on, await worked(on, workspace, engine), engine)
    assert said.startswith("It did not say this in its record.")
    assert "A copy of it was asked too, and does not know it." in said


async def test_a_copy_of_an_agent_in_the_middle_of_a_call(on: Home, workspace: Path) -> None:
    """The call has no result yet, and the last line of the file is being written."""
    asked = asyncio.Event()
    loop = asyncio.get_running_loop()
    go = asyncio.Event()

    class Slow(Native):
        async def _calls(self, run: Any, message: Message) -> Any:
            if message.calls[0].id != "2":
                async for event in super()._calls(run, message):
                    yield event
                return
            run.session.add(message)
            (path,) = (on.path / "sessions").glob("*.jsonl")
            whole = path.read_bytes()
            asked.set()
            await asyncio.wait_for(go.wait(), 60)
            assert path.read_bytes() == whole
            run.session.view.pop()
            run.session._ledger.pop()
            async for event in super()._calls(run, message):
                yield event

    engine = Slow(on)
    engine.big._steps.insert(2, KNOWS)
    (workspace / "ports.ini").write_text(PORTS, "utf-8")
    task_id = make(on, workspace, engine="native")
    work = loop.create_task(tick.tick(on, {"native": engine}))
    await asyncio.wait_for(asked.wait(), 60)
    said = await person_asks(on, task_id, engine)
    assert "The scanner has port 4001." in said
    assert not engine.big.requests[-1][-2].calls  # it ends with a result, and then the question
    go.set()
    await work
    assert tasks.get(on, "local", task_id).status == "done"


# --- When there is none ---------------------------------------------------------------------------


async def test_a_copy_only_while_the_provider_keeps_the_conversation(
    on: Home, workspace: Path, clock: Clock
) -> None:
    engine = Native(on, KNOWS)
    clock.now = datetime.now(UTC)  # what an agent does is stored with the real time
    task_id = await worked(on, workspace, engine)
    clock.now = datetime.now(UTC)  # again: on a busy computer the work took longer than the margin
    clock.move(minutes=3, seconds=30)
    assert "port 4001" in await person_asks(on, task_id, engine)
    clock.move(seconds=31)
    said = await person_asks(on, task_id, engine)
    assert "A copy of it was not asked. Its provider does not keep" in said
    assert last(on).way == "copy"
    assert (last(on).status, last(on).engine) == ("refused", None)
    assert len(engine.big.requests) == 4


async def test_what_may_run_commands_or_use_an_account_is_not_copied(
    on: Home, workspace: Path
) -> None:
    check = Contract(checks=[*has("done.txt").checks, CommandCheck(argv=["python", "-c", "0"])])
    for options, why in (
        ({"access": "full"}, "may run commands"),
        ({"contract": check}, "may run commands"),
        ({}, "accounts at other services"),
    ):
        engine = Native(on, KNOWS)
        task_id = make(on, workspace, engine="native", **options)
        (workspace / "ports.ini").write_text(PORTS, "utf-8")
        await tick.tick(on, {"native": engine})
        if not options:
            used_a_connection(on, task_id)
        before = len(engine.big.requests)
        assert why in await person_asks(on, task_id, engine)
        assert len(engine.big.requests) == before
        if tasks.get(on, "local", task_id).status != "done":
            tasks.cancel(on, "local", task_id)


async def test_an_agent_outside_gets_no_copy(on: Home, workspace: Path) -> None:
    """A copy knows what tools gave back, and nobody knows what that agent may do itself."""
    engine = Native(on, KNOWS)
    task_id = await worked(on, workspace, engine)
    asker = asking.Asker("local", "agent", provider="native big", outside=True, folder=workspace)
    asks.set_outside(on, "local", 9_000_000)
    other = asking.open_task(on, asker, task_id)
    there: dict[str, Engine] = {"native": engine}
    said = await answering.ask_now(on, asker, other, "Which?", lambda: there, answering.outside)
    assert "Agents that TheWorker did not start get none" in said
    assert len(engine.big.requests) == 3


async def test_another_model_other_tools_or_another_version_make_no_copy(
    on: Home, workspace: Path
) -> None:
    engine = Native(on, KNOWS)
    task_id = await worked(on, workspace, engine)
    other = Native(on, KNOWS)
    other.big.name = "bigger"
    assert "model or its tools have changed" in await person_asks(on, task_id, other)
    with on.db.tx() as tx:
        tx.execute("UPDATE runs SET engine_version = '0.0.1'")
    assert "another version" in await person_asks(on, task_id, engine)
    assert len(engine.big.requests) == 3
    assert other.big.requests == []


async def test_what_a_copy_may_cost_is_known_before(on: Home, workspace: Path) -> None:
    engine = Native(on, KNOWS)
    task_id = await worked(on, workspace, engine)
    dear = Native(on, KNOWS, price=Price(40, 20, 200))
    assert "more than $0.06" in await person_asks(on, task_id, dear)

    def little(_tx: object) -> Purse:
        return Purse(known_cost=True, microusd=5_000)

    assert "than the money that is left" in await person_asks(on, task_id, engine, pays=little)
    unpriced = Native(on, KNOWS, price=None)
    assert "no known price" in await person_asks(on, task_id, unpriced, pays=little)

    def few(_tx: object) -> Purse:
        return Purse(tokens=2_000)

    assert "than the tokens that are left" in await person_asks(on, task_id, engine, pays=few)
    assert dear.big.requests == unpriced.big.requests == []
    assert len(engine.big.requests) == 3
    # Copies have a limit in money of their own, so none is made without a price.
    assert "no known price" in await person_asks(on, task_id, unpriced)
    assert unpriced.big.requests == []


async def test_copies_have_an_amount_of_their_own_for_a_day(
    on: Home, workspace: Path, clock: Clock
) -> None:
    engine = Native(on, KNOWS, KNOWS)
    clock.now = datetime.now(UTC)  # what an agent does is stored with the real time
    task_id = await worked(on, workspace, engine)
    asks.set_copies(on, "local", 1_000)
    said = await person_asks(on, task_id, engine)
    assert "and $0.00 of the $0.00 a day that you set for copies is left" in said
    assert len(engine.big.requests) == 3
    # What it could cost without the provider's help has to fit, and not what it will likely cost.
    other = asking.open_task(on, PERSON, task_id)
    chosen = copying.choose(on, {"native": engine}, PERSON, other, "Which port has the scanner?")
    assert not isinstance(chosen, str)
    assert chosen.likely is not None
    assert chosen.likely < chosen.microusd // 2
    asks.set_copies(on, "local", chosen.microusd - 1_000)
    assert "you set for copies is left" in await person_asks(on, task_id, engine)
    asks.set_copies(on, "local", chosen.microusd + 1_000)
    assert "port 4001" in await person_asks(on, task_id, engine)
    cost = last(on).cost_microusd
    assert cost
    assert asks.copies_left(on.db.read()) == chosen.microusd + 1_000 - cost
    # Switching them on again does not give back what was used.
    asks.set_copies(on, "local", chosen.microusd + 1_000)
    assert "you set for copies is left" in await person_asks(on, task_id, engine)
    clock.move(hours=24)
    assert asks.copies_left(on.db.read()) == chosen.microusd + 1_000


async def test_a_copy_at_work_or_without_a_count_takes_its_highest_cost_from_the_day(
    on: Home, clock: Clock
) -> None:
    with on.db.tx() as tx:
        ask_id = asks.add(tx, "local", "person", "Why?", about="x")
        asks.begin(tx, ask_id, "native", "1", "big", way="copy", most=(400_000, 700_000))
        assert asks.copies_left(tx) == A_DAY - 700_000
        reader = asks.add(tx, "local", "person", "Why?", about="x")
        asks.begin(tx, reader, "native", None, "small")
        assert asks.copies_left(tx) == A_DAY - 700_000
    clock.move(minutes=5)  # its process is gone
    assert asks.copies_left(on.db.read()) == A_DAY - 700_000


async def test_a_limit_that_cannot_be_read_ends_both_questions(on: Home, workspace: Path) -> None:
    engine = Native(on, KNOWS)
    task_id = await worked(on, workspace, engine)
    times = list[int]()

    def pays(_tx: object) -> Purse:
        times.append(1)
        if len(times) == 3:  # for the copy, after the two looks for the reader
            raise ValueError("broken")
        return Purse()

    said = await person_asks(on, task_id, engine, pays=pays)
    assert len(times) == 3
    assert "It did not say this in its record." in said
    copy, reader = asks.about(on, "local", task_id)
    assert (reader.way, reader.status) == ("reader", "not_said")
    assert reader.usage.known
    assert (copy.way, copy.status, copy.engine) == ("copy", "failed", None)
    assert asks.working(on.db.read()) == 0
    assert len(engine.big.requests) == 3


async def test_switched_off_or_paused_in_between(on: Home, workspace: Path) -> None:
    engine = Native(on, KNOWS)
    task_id = await worked(on, workspace, engine)

    def off(_s: str, _m: object, _t: object) -> str:
        asks.set_copies(on, "local", 0)
        return UNKNOWN

    engine.small._steps[0] = off
    assert "copy" not in (await person_asks(on, task_id, engine)).lower()
    asks.set_copies(on, "local", A_DAY)
    with on.db.tx() as tx:
        tx.execute(
            "INSERT INTO engine_pauses(engine, why, detail, since, probe_at) VALUES"
            " ('native/big', 'down', '', '2027-01-01T00:00:00Z', '2027-01-01T00:00:00Z')"
        )
    assert "paused" in await person_asks(on, task_id, engine)
    assert len(engine.big.requests) == 3


class Forgets(Scripted):
    """A provider that kept nothing."""

    async def stream(self, *args: Any) -> Any:
        self.requests.clear()
        async for part in super().stream(*args):
            yield part


async def test_two_misses_stop_copies_and_the_person_is_told(on: Home, workspace: Path) -> None:
    engine = Native(on)
    task_id = await worked(on, workspace, engine)
    engine._model = engine.big = Forgets([KNOWS] * 5, name="big", price=BIG)
    for _ in range(2):
        assert "port 4001" in await person_asks(on, task_id, engine)
    assert "are stopped for this version" in await person_asks(on, task_id, engine)
    (notice,) = recent(on, "local", about="ask")
    assert "Two of the last five copies" in notice.text
    assert "worker ask-rules --copies on --copies-usd" in notice.text
    # The person can try again.
    asks.set_copies(on, "local", A_DAY)
    assert "port 4001" in await person_asks(on, task_id, engine)


@pytest.mark.parametrize(
    ("seen", "stops_at"),
    [
        ("mm", 2),
        ("mhm", 3),  # not only in a row
        ("mhhhm", 5),
        ("mhhhhmhhhhmhhhh", None),  # one in five is no reason
        ("mhhhhmm", 7),
        ("mmhhhhhh", 2),  # what was at work and ends later does not undo it
    ],
)
def test_misses_are_counted_among_the_last_five(on: Home, seen: str, stops_at: int | None) -> None:
    with on.db.tx() as tx:
        for number, one in enumerate(seen, 1):
            stops = asks.copy_was(tx, "native", "1", kept=one == "h")
            assert stops == (number == stops_at), number
            stopped = stops_at is not None and number >= stops_at
            assert bool(asks.copies_stopped(tx, "native", "1")) == stopped
        assert not asks.copies_stopped(tx, "native", "2")


@dataclass
class Loose:
    """A copy in which a tool ran, in spite of everything."""

    engine: str = "native"
    model: str = "big"
    kept: int = 1_000
    kept_s: float = 300

    def cost(self, tokens: int) -> tuple[int, int]:
        return 10, 100

    def most_tokens(self, tokens: int) -> int:
        return 5_000

    async def ask(self, prompt: str, *, timeout_s: float, max_microusd: int) -> Copied:
        return Copied(Finished("ok", KNOWS), 1_000, ("Write",))


class Late(Loose):
    async def ask(self, prompt: str, *, timeout_s: float, max_microusd: int) -> Copied:
        ended = Finished("error", "", Usage(known=False), error="It took too long.")
        return Copied(ended, self.kept)


class Breaks(Loose):
    async def ask(self, prompt: str, *, timeout_s: float, max_microusd: int) -> Copied:
        raise OSError("gone")


@pytest.mark.parametrize("kind", [Late, Breaks])
async def test_a_copy_whose_use_is_not_known_is_a_miss(
    on: Home, workspace: Path, kind: type[Loose]
) -> None:
    engine: Any = Native(on)
    task_id = await worked(on, workspace, engine)
    engine.copy_of = lambda _past: kind()
    for _ in range(2):
        assert "are stopped" not in await person_asks(on, task_id, engine)
    assert "are stopped for this version" in await person_asks(on, task_id, engine)


async def test_a_tool_that_ran_in_a_copy_is_an_alarm(on: Home, workspace: Path) -> None:
    on.set_setting("ask.shown.native", "1")
    engine: Any = Native(on)
    task_id = await worked(on, workspace, engine)
    engine.copy_of = lambda _past: Loose()
    said = await person_asks(on, task_id, engine)
    assert "port 4001" not in said
    assert "A tool ran in it" in said
    assert last(on).status == "failed"
    (notice,) = recent(on, "local", about="ask")
    assert "could use a tool: Write" in notice.text
    assert on.setting("ask.shown.native") is None
    assert "are stopped, because a tool ran in one" in await person_asks(on, task_id, engine)
    # Only the person ends that: no copy that was at work and ends well, and no new version.
    with on.db.tx() as tx:
        for version in ("1", "2", "1"):
            for _ in range(5):
                assert not asks.copy_was(tx, "native", version, kept=True)
            assert asks.copies_stopped(tx, "native", version)
        assert not asks.copies_stopped(tx, "claude", "1")
    asks.set_copies(on, "local", A_DAY)
    assert not asks.copies_stopped(on.db.read(), "native", "1")


# --- From inside a run, and what it costs ---------------------------------------------------------


async def test_an_agent_gets_one_copy_in_a_run(on: Home, workspace: Path) -> None:
    (workspace / "ports.ini").write_text(PORTS, "utf-8")
    parent = make(on, workspace, access="workspace_write", engine="native")
    engine = Native(on, KNOWS, KNOWS)
    _, a = orchestrate.split(
        on,
        "local",
        parent,
        [
            Part("b", "b", has("done.txt"), engine="native"),
            Part("a", "a", has("asker"), engine="asker", needs=("b",)),
        ],
    )
    for of, to in (("native big", "asker"), ("asker", "native small")):
        asks.allow(on, "local", of, to, True)
    asker = Asking(on, "b", ["Which port has the scanner?"] * 2, name="asker")
    for _ in range(3):
        await tick.tick(on, {"native": engine, "asker": asker})
        if asker.said:
            break
    first, second = asker.said
    assert "The scanner has port 4001." in first
    assert "This run had its one copy." in second
    assert tick._spent(on.db.read(), a).money > 1000


async def test_a_copy_whose_process_died_is_charged_what_it_could_cost(
    on: Home, workspace: Path, clock: Clock
) -> None:
    task_id = await worked(on, workspace, Native(on))
    before = caps.today(on)
    with on.db.tx() as tx:
        ask_id = asks.add(tx, "local", "person", "Why?", about_task=task_id)
        asks.begin(tx, ask_id, "native", "1", "big", way="copy", most=(400_000, 700_000))
        assert asks.reserved(tx) == (400_000, 700_000)
    clock.move(minutes=5)
    assert asks.reserved(on.db.read()) == (0, 0)
    after = caps.today(on)
    assert after.microusd + after.assumed_microusd == before.microusd + 700_000
    assert after.tokens + after.assumed_tokens == before.tokens + 400_000


async def test_the_person_can_ask_a_copy_at_once(home: Home, workspace: Path) -> None:
    engine = Native(home, KNOWS)
    task_id = await worked(home, workspace, engine)
    other = asking.open_task(home, PERSON, task_id)
    told: list[tuple[str, int]] = []

    def first(text: str) -> None:
        told.append((text, len(engine.big.requests)))

    async def ask() -> str:
        there: dict[str, Engine] = {"native": engine}
        pays = answering.the_person
        return await answering.ask_a_copy(
            home, PERSON, other, "Which?", lambda: there, pays, first=first
        )

    with pytest.raises(Refused, match="ask-rules --copies on --copies-usd"):
        await ask()
    asks.set_copies(home, "local", A_DAY)
    assert "The scanner has port 4001." in await ask()
    ((said, before),) = told
    assert before == 3  # said before the request of the copy was sent
    most = last(home).answer["most"]
    assert f"at the most ${most / 1_000_000:.2f}" in said
    assert engine.small.requests == []
    assert "could cost more" not in json.dumps(last(home).answer)


async def test_only_the_person_of_this_computer_switches_copies_on(home: Home) -> None:
    with pytest.raises(Refused):
        asks.set_copies(home, "somebody", A_DAY)
    with pytest.raises(Refused):
        asks.set_copies(home, "local", -1)
