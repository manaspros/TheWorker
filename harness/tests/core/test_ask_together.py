"""Many questions at the same moment cannot pass a limit that each of them alone would keep."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Sequence
from pathlib import Path
from typing import Any

import pytest
from core_support import Fake, make

from theworker_harness.context.messages import Message
from theworker_harness.core import answering, asking, asks, caps, life, tick
from theworker_harness.core.reading import Purse
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Price, Reply, Scripted
from theworker_harness.types import Engine, Limits, TextDelta, ToolSpec, Usage

pytest_plugins = ("core_fixtures",)

PERSON = asking.Asker("local", "person")
MANY = 12


class Slow(Scripted):
    """Each answer costs `cost` and takes a moment, so that the others are there meanwhile."""

    def __init__(self, cost: int, seconds: float = 0.3) -> None:
        # Its longest answer, of 2,000 tokens, costs that much by its price.
        super().__init__(["{}"] * MANY, name="small", price=Price(0, 0, cost / 2_000))
        self.cost, self.seconds = cost, seconds

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        self.requests.append(tuple(messages))
        await asyncio.sleep(self.seconds)
        yield Reply(Message("agent", "{}"), "end", Usage(900, 0, 100), self.cost)


async def together(
    home: Home, workspace: Path, model: Slow, asker: asking.Asker, pays: Any = None
) -> list[asks.Ask]:
    task_id = make(home, workspace)
    engines: dict[str, Engine] = {"native": NativeEngine(home, model)}
    other = asking.open_task(home, asker, task_id)
    await asyncio.gather(
        *(
            answering.ask_now(
                home,
                asker,
                other,
                f"Why, number {n}?",
                lambda: engines,
                pays or answering.purse_of(asker, other),
            )
            for n in range(MANY)
        )
    )
    return asks.about(home, "local", task_id)


def spent(all_: list[asks.Ask]) -> int:
    return sum(a.cost_microusd or 0 for a in all_)


async def test_the_day_limit_for_outside_holds_when_many_ask_at_once(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(asks, "WAIT_S", 3.0)
    asks.set_outside(home, "local", 50_000)
    asker = asking.Asker("local", "agent", outside=True, folder=workspace)
    model = Slow(cost=37_000)
    found = await together(home, workspace, model, asker)
    assert len(found) == MANY
    assert model.requests
    assert spent(found) <= 50_000
    assert {a.status for a in found} <= {"not_said", "refused"}


async def test_the_cap_of_the_day_holds_when_many_ask_at_once(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One whose highest cost does not fit into what the cap leaves is not started."""
    monkeypatch.setattr(asks, "WAIT_S", 3.0)
    caps.set_caps(home, "local", tokens=None, microusd=60_000)
    model = Slow(cost=40_000)
    found = await together(home, workspace, model, PERSON)
    assert len(model.requests) == 1  # it leaves 20,000 of 60,000
    assert spent(found) == 40_000
    caps.set_caps(home, "local", tokens=2_100, microusd=None)
    model = Slow(cost=1)
    await together(home, workspace, model, PERSON)
    assert len(model.requests) == 2  # 1,000 were used, and each uses 1,000


async def test_a_question_at_work_holds_back_no_run_and_tells_nobody(
    home: Home, workspace: Path
) -> None:
    caps.set_caps(home, "local", tokens=None, microusd=60_000, reserve_percent=0)
    about, task_id = make(home, workspace), make(home, workspace)
    with home.db.tx() as tx:
        for _ in range(2):
            ask_id = asks.add(tx, "local", "person", "Why?", about_task=about)
            asks.begin(tx, ask_id, "native", None, "small")
        assert answering.the_person(tx).later
        assert caps.reached(tx, life.load(tx, task_id)) is None
        assert not tx.execute("SELECT 1 FROM events WHERE type = 'notice'").fetchone()


async def test_the_limits_of_a_task_hold_for_its_questions_together(
    home: Home, workspace: Path
) -> None:
    about = make(home, workspace)
    limits = Limits(max_microusd=120_000, max_tokens=100_000)
    task_id = make(home, workspace, limits=limits)
    await tick.tick(home, {"fake": Fake()})  # its run used 110 tokens and 1000 microdollars

    def purse() -> Purse:
        with home.db.tx() as tx:
            return tick._purse(tx, life.load(tx, task_id))

    def begin() -> str:
        with home.db.tx() as tx:
            ask_id = asks.add(tx, "local", "agent", "Why?", task_id=task_id, about_task=about)
            asks.begin(tx, ask_id, "native", None, "small")
        return ask_id

    assert (purse().refuses, purse().later, purse().most) == (None, None, 50_000)
    first = begin()
    assert purse().later is None
    second = begin()
    assert purse().later  # these two may use 100,000 of the 119,000 that are left
    for ask_id, cost in ((first, 50_000), (second, 60_000)):
        with home.db.tx() as tx:
            asks.spent(tx, ask_id, Usage(10, 0, 10), cost)
            asks.end(tx, ask_id, "reader", "answered", {})
    assert (purse().refuses, purse().later, purse().most) == (None, None, 9_000)


async def test_what_changed_while_it_waited_for_a_place_counts(home: Home, workspace: Path) -> None:
    """The person took back the yes, or the limit was used up, after the question was asked."""
    asks.set_outside(home, "local", 1_000_000)
    asker = asking.Asker("local", "agent", outside=True, folder=workspace)
    about = make(home, workspace)
    model = Slow(cost=1)
    engines: dict[str, Engine] = {"native": NativeEngine(home, model)}
    other = asking.open_task(home, asker, about)
    holding = []
    with home.db.tx() as tx:
        for _ in range(asks.AT_ONCE):
            holding.append(asks.add(tx, "local", "person", "Why?", about_task=about))
            asks.begin(tx, holding[-1], "native", None, "small")
    pays = answering.purse_of(asker, other)
    asked = asyncio.create_task(
        answering.ask_now(home, asker, other, "Why?", lambda: engines, pays)
    )
    await asyncio.sleep(1)
    asks.set_outside(home, "local", 0)
    with home.db.tx() as tx:
        for ask_id in holding:
            asks.end(tx, ask_id, "reader", "failed", {})
    assert "No money is set" in await asyncio.wait_for(asked, 30)
    assert model.requests == []


async def test_a_cap_in_money_starts_no_reader_without_a_known_price(
    home: Home, workspace: Path
) -> None:
    """The cap of the day, and that of a schedule for what it made. One in tokens needs no price."""
    task_id = make(home, workspace)

    async def asked() -> tuple[int, str]:
        model = Scripted(["{}"], name="small")
        engines: dict[str, Engine] = {"native": NativeEngine(home, model)}
        other = asking.open_task(home, PERSON, task_id)
        said = await answering.ask_now(
            home, PERSON, other, "Why?", lambda: engines, answering.the_person
        )
        return len(model.requests), said

    caps.set_caps(home, "local", tokens=1_000_000, microusd=None)
    assert (await asked())[0] == 1
    caps.set_caps(home, "local", tokens=None, microusd=1_000_000)
    requests, said = await asked()
    assert requests == 0
    assert "no price" in said
    caps.set_caps(home, "local", tokens=None, microusd=None)

    def purse(task: str) -> Purse:
        with home.db.tx() as tx:
            return tick._purse(tx, life.load(tx, task))

    plan = make(home, workspace, limits=Limits(day_microusd=30_000), rule="FREQ=HOURLY;BYMINUTE=0")
    made = make(home, workspace, parent_id=plan)
    assert (purse(made).known_cost, purse(made).most) == (True, 30_000)
    assert (purse(task_id).known_cost, purse(task_id).most) == (False, asks.MOST)
    # The part of the cap that is kept for the person is not for what starts by itself.
    caps.set_caps(home, "local", tokens=None, microusd=70_000)  # 50,000 are charged
    with home.db.tx() as tx:
        assert answering.the_person(tx).most == 20_000
        (left,) = caps.left(tx, None, by_person=False)
        assert left == (None, 6_000, (0, 0))
