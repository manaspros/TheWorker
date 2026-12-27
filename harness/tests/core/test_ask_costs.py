"""What a question used is counted wherever the use of runs is, and once."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import Clock, Fake, make

from theworker_harness.core import asks, caps, life, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import Limits, Usage
from theworker_harness.web import views

pytest_plugins = ("core_fixtures",)


async def ran(home: Home, workspace: Path, **options: object) -> str:
    """A task whose one run used 110 tokens and 1000 microdollars."""
    task_id = make(home, workspace, **options)
    await tick.tick(home, {"fake": Fake()})
    return task_id


def used(
    home: Home,
    asker: str | None,
    about: str,
    usage: Usage | None,
    cost: int | None,
    *,
    end: bool = True,
    outside: bool = False,
) -> str:
    with home.db.tx() as tx:
        ask_id = asks.add(
            tx, "local", "agent", "Why?", task_id=asker, about_task=about, outside=outside
        )
        asks.begin(tx, ask_id, "fake", "1", "small")
        if usage is not None:
            asks.spent(tx, ask_id, usage, cost)
        if end:
            asks.end(tx, ask_id, "reader", "answered", {})
    return ask_id


async def test_the_day_counts_what_a_question_used_and_not_as_a_run(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = await ran(home, workspace)
    before = caps.today(home)
    used(home, task_id, task_id, Usage(500, 0, 50), 30)
    after = caps.today(home)
    assert (after.runs, after.questions) == (before.runs, 1)
    assert after.tokens == before.tokens + 550
    assert after.microusd == before.microusd + 30
    assert after.unpriced == before.unpriced
    # One that started no model is no use.
    with home.db.tx() as tx:
        ask_id = asks.add(tx, "local", "person", "Why?", about_task=task_id)
        asks.end(tx, ask_id, "state", "refused", {})
    assert caps.today(home) == after


async def test_a_question_whose_process_died_costs_the_most_that_one_may(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = await ran(home, workspace)
    before = caps.today(home)
    used(home, task_id, task_id, None, None, end=False)
    assert caps.today(home).assumed_microusd == before.assumed_microusd  # it is at work
    assert asks.reserved(home.db.read()) == (asks.MOST_TOKENS, asks.MOST)
    clock.move(seconds=asks.SECONDS + 60)
    after = caps.today(home)
    # Its largest run cost 1000. That says nothing about a question.
    assert (after.assumed_tokens, after.assumed_microusd) == (asks.MOST_TOKENS, asks.MOST)
    # The limit of the task that asked is charged the same, and does not stop it for good.
    tasks.raise_limits(home, "local", task_id, max_microusd=1_000_000)
    spent = tick._spent(home.db.read(), task_id)
    assert (spent.tokens, spent.money, spent.unmeasured, spent.unpriced) == (
        110 + asks.MOST_TOKENS,
        1000 + asks.MOST,
        0,
        0,
    )


async def test_the_limits_of_the_one_who_asks_pay_and_not_those_of_the_asked(
    home: Home, workspace: Path
) -> None:
    asker, asked = await ran(home, workspace), await ran(home, workspace)
    used(home, asker, asked, Usage(500, 0, 50), 30)
    conn = home.db.read()
    assert tick._spent(conn, asker)[:2] == (660, 1030)
    assert tick._spent(conn, asked)[:2] == (110, 1000)
    assert views.task_spend(home, asker) == (660, False)
    assert views.tokens_since(home, "local", "2000-01-01") == 110 + 660


async def test_questions_can_use_up_a_limit(home: Home, workspace: Path) -> None:
    task_id = await ran(home, workspace, limits=Limits(max_microusd=1500))
    used(home, task_id, task_id, Usage(500, 0, 50), 600)
    with home.db.tx() as tx:
        held = tick._limit_reached(tx, life.load(tx, task_id))
    assert held is not None
    assert held.kind == "budget"


async def test_the_day_limit_for_outside_is_nothing_until_the_person_sets_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = await ran(home, workspace)
    conn = home.db.read()
    assert asks.outside_left(conn) == 0
    asks.set_outside(home, "local", 90_000)
    assert asks.outside_left(conn) == 90_000
    used(home, None, task_id, Usage(1, 0, 1), 700, outside=True)
    used(home, task_id, task_id, Usage(1, 0, 1), 900)  # from inside: another purse
    assert asks.outside_left(conn) == 89_300
    used(home, None, task_id, Usage(known=False), None, outside=True)
    assert asks.outside_left(conn) == 39_300  # the most that one may cost
    clock.move(days=1)
    assert asks.outside_left(conn) == 90_000
    with pytest.raises(Refused):
        asks.set_outside(home, "somebody else", 90_000)


async def test_questions_whose_process_died_cannot_pass_a_limit(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """However many are asked, one after the other, and however cheap the runs were."""
    asks.set_outside(home, "local", 3 * asks.MOST)
    task_id = await ran(home, workspace, limits=Limits(max_microusd=1000 + 3 * asks.MOST))
    for left in (2, 1, 0):
        used(home, task_id, task_id, None, None, end=False, outside=True)
        clock.move(seconds=asks.SECONDS + 60)
        assert asks.outside_left(home.db.read()) == left * asks.MOST
    with home.db.tx() as tx:
        assert tick._purse(tx, life.load(tx, task_id)).refuses
