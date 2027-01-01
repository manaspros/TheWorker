"""What the review of usage and the forecast found (HQ01 to HQ05). All made up."""

from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, Fake, make
from test_usage import _week, add_ask, add_run, add_search

from theworker_harness.core import forecast, tick, usage, watches
from theworker_harness.home import Home
from theworker_harness.store import events
from theworker_harness.types import FilesLook, Finished, RunRequest, Usage
from theworker_harness.web import views

pytest_plugins = ("core_fixtures",)


def over(home: Home, task_id: str) -> None:
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE tasks SET status = 'cancelled', next_wake_id = NULL, waiting_kind = NULL"
            " WHERE id = ?",
            (task_id,),
        )


def daily(home: Home, workspace: Path) -> str:
    return make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", engine="claude")


def occurrence(home: Home, workspace: Path, schedule: str) -> str:
    found = make(home, workspace, parent_id=schedule, engine="claude")
    over(home, found)
    return found


def test_HQ05_the_forecast_counts_subtasks_and_questions(
    home: Home, workspace: Path, clock: Clock
) -> None:
    schedule = daily(home, workspace)
    for _ in range(5):
        one = occurrence(home, workspace, schedule)
        part = make(home, workspace, parent_id=one, engine="claude")
        over(home, part)
        add_run(home, clock, one, tokens=1000)
        add_run(home, clock, part, tokens=50_000)
        add_ask(home, clock, part, 10_000, None, by=part)
    [found] = forecast.week(home, home.owner).schedules
    assert found.tokens is not None
    assert found.tokens.mid == 7 * 61_000


def test_HQ01_a_search_of_a_run_that_ended_without_a_count_stays(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    run_id = add_run(home, clock, task_id, tokens=None, status="lost")
    add_search(home, task_id, run_id, 700, 12)
    found: dict[str, Any] = usage.report(home, home.owner)
    assert found["total"]["tokens"] == 700
    assert found["total"]["microusd"] == 12
    assert found["total"]["unreported"] == 1


def test_HQ02_a_run_at_work_is_running_and_not_unreported(
    home: Home, workspace: Path, clock: Clock
) -> None:
    add_run(home, clock, make(home, workspace), tokens=0, status="running")
    total: dict[str, Any] = usage.report(home, home.owner)["total"]  # type: ignore[assignment]
    assert (total["running"], total["unreported"]) == (1, 0)


def test_HQ01_schedules_of_one_name_are_kept_apart(
    home: Home, workspace: Path, clock: Clock
) -> None:
    for tokens in (10, 20):
        add_run(home, clock, occurrence(home, workspace, daily(home, workspace)), tokens=tokens)
    rows: Any = usage.report(home, home.owner, by="schedule")["rows"]
    assert sorted(r["tokens"] for r in rows) == [10, 20]
    titles = [p.title for p in forecast.week(home, home.owner).schedules]
    assert len(set(titles)) == 2


def test_HQ05_a_watch_is_counted_by_how_often_it_found_a_change(
    home: Home, workspace: Path, clock: Clock
) -> None:
    schedule = make(home, workspace, rule="FREQ=HOURLY", engine="claude")
    watches.set_watch(home, home.owner, schedule, FilesLook(patterns=["inbox/*"]))
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE tasks SET created_at = ? WHERE id = ?",
            (_ago(clock, 28), schedule),
        )
    for _ in range(8):  # in 28 days: about 2 a week, of 168 looks
        add_run(home, clock, occurrence(home, workspace, schedule), tokens=1000)
    [found] = forecast.week(home, home.owner).schedules
    assert found.kind == "watch"
    assert found.starts == 2
    assert 0 <= found.starts_low <= 2 <= found.starts_high < 10


def _ago(clock: Clock, days: int) -> str:
    from theworker_harness.store.db import stamp

    return stamp(clock() - timedelta(days=days))


@pytest.mark.parametrize("kind", ["steady", "wide", "skewed"])
def test_HQ04_through_week_the_range_holds_the_true_week(
    home: Home, workspace: Path, clock: Clock, kind: str
) -> None:
    rng = random.Random(11)
    trials, truth = 100, {}
    for _ in range(trials):
        schedule = daily(home, workspace)
        for tokens in _week(rng, kind, rng.randint(5, 20)):
            add_run(home, clock, occurrence(home, workspace, schedule), tokens=round(tokens))
        truth[schedule] = sum(_week(rng, kind, 7))
    planned = forecast.week(home, home.owner).schedules
    held = sum(p.tokens.low <= truth[p.id] <= p.tokens.high for p in planned if p.tokens)
    print(f"{kind}: {held} of {trials}")
    assert held >= 80


@pytest.mark.parametrize("counted", [True, False])
def test_HQ01_a_search_that_a_lost_run_never_added_is_added(
    home: Home, workspace: Path, clock: Clock, counted: bool
) -> None:
    task_id = make(home, workspace)
    run_id = add_run(home, clock, task_id, tokens=1000, status="lost")
    add_search(home, task_id, run_id, 5000, None, counted=counted)
    assert usage.report(home, home.owner)["total"]["tokens"] == 6000  # type: ignore[index]


async def test_HQ05_a_finished_run_is_the_same_in_usage_forecast_and_task(
    home: Home, workspace: Path, clock: Clock
) -> None:
    schedule = daily(home, workspace)

    def searched(request: RunRequest) -> Finished:
        """As `worker mcp` does: a search that the engine cannot add to its own total."""
        data = {
            "input_tokens": 5000,
            "cached_tokens": 0,
            "output_tokens": 0,
            "cost_microusd": 70,
            "counted": False,
        }
        with home.db.tx() as tx:
            events.emit(tx, home.owner, "finding", data, task_id=one, run_id=request.run_id)
        return Finished("ok", "done", Usage(1000, 0, 0), 30, exit_code=0)

    made = []
    for _ in range(5):
        one = make(home, workspace, parent_id=schedule, engine="fake")
        await tick.tick(home, {"fake": Fake(searched, cost=None)})
        over(home, one)
        made.append(one)
    for task_id in made:
        assert views.task_spend(home, task_id)[0] == 6000
    total: dict[str, Any] = usage.report(home, home.owner)["total"]  # type: ignore[assignment]
    assert (total["tokens"], total["microusd"]) == (5 * 6000, 5 * 100)
    [found] = [p for p in forecast.week(home, home.owner).schedules if p.id == schedule]
    assert found.tokens is not None
    assert found.microusd is not None
    assert (found.tokens.mid, found.microusd.mid) == (7 * 6000, 7 * 100)
    # A person's question about an occurrence is in usage and in the forecast alike. A task's own
    # limit does not count it.
    for task_id in made:
        add_ask(home, clock, task_id, 10_000, None)
    assert usage.report(home, home.owner)["total"]["tokens"] == 5 * 16_000  # type: ignore[index]
    [found] = [p for p in forecast.week(home, home.owner).schedules if p.id == schedule]
    assert found.tokens is not None
    assert found.tokens.mid == 7 * 16_000
    assert views.task_spend(home, made[0])[0] == 6000
