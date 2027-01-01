"""Where the tokens went, and whether the week fits (HQ01 to HQ06). All made up."""

from __future__ import annotations

import json
import math
import random
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, make

from theworker_harness.core import caps, forecast, usage
from theworker_harness.home import Home
from theworker_harness.store import events
from theworker_harness.store.db import new_id, stamp

pytest_plugins = ("core_fixtures",)


def add_run(
    home: Home,
    clock: Clock,
    task_id: str | None = None,
    *,
    chat_id: str | None = None,
    tokens: int | None = 100,
    cost: int | None = None,
    engine: str = "claude",
    ago: timedelta = timedelta(hours=1),
    status: str = "ok",
) -> str:
    run_id = new_id("run")
    used = {"input_tokens": tokens or 0, "output_tokens": 0, "known": tokens is not None}
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, chat_id, engine, status, usage, cost_microusd,"
            " started_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                run_id,
                task_id,
                chat_id,
                engine,
                status,
                json.dumps(used),
                cost,
                stamp(clock() - ago),
            ),
        )
    return run_id


def add_search(
    home: Home, task_id: str, run_id: str, tokens: int, cost: int | None, *, counted: bool = True
) -> None:
    data = {"input_tokens": tokens, "output_tokens": 0, "cost_microusd": cost, "counted": counted}
    with home.db.tx() as tx:
        events.emit(tx, home.owner, "finding", data, task_id=task_id, run_id=run_id)


def add_chat(home: Home, workspace: Path, clock: Clock) -> str:
    chat_id = new_id("chat")
    at = stamp(clock())
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO chats(id, owner, title, engine, workspace, created_at, updated_at)"
            " VALUES (?,?,'Talk','claude',?,?,?)",
            (chat_id, home.owner, str(workspace), at, at),
        )
    return chat_id


def add_ask(
    home: Home, clock: Clock, task_id: str, tokens: int, cost: int | None, by: str | None = None
) -> None:
    """A question about a task, asked by the person, or by the task `by`."""
    at = stamp(clock() - timedelta(hours=2))
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO asks(id, owner, asked_by, task_id, about_task, question, status, engine,"
            " usage, cost_microusd, created_at, until, ended_at)"
            " VALUES (?,?,'person',?,?,'q','answered','claude',?,?,?,?,?)",
            (
                new_id("ask"),
                home.owner,
                by,
                task_id,
                json.dumps({"input_tokens": tokens, "output_tokens": 0}),
                cost,
                at,
                at,
                at,
            ),
        )


def add_forgotten(home: Home, clock: Clock, tokens: int, cost: int | None) -> None:
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO forgotten_use(what, at, owner, engine, tokens, known, cost_microusd)"
            " VALUES ('run',?,?,'codex',?,1,?)",
            (stamp(clock() - timedelta(hours=3)), home.owner, tokens, cost),
        )


def made_up(home: Home, workspace: Path, clock: Clock, seed: int) -> tuple[int, int, int]:
    """A random history. Returns the tokens, known money and runs that did not report."""
    rng = random.Random(seed)
    tasks_ = [make(home, workspace) for _ in range(3)]
    chats = [add_chat(home, workspace, clock)]
    tokens = money = silent = 0
    for _ in range(rng.randint(5, 30)):
        count = rng.choice([None, rng.randint(1, 10_000)])
        cost = rng.choice([None, rng.randint(0, 5000)]) if count else None
        ago = timedelta(hours=rng.randint(0, 100))
        what = rng.randrange(6)
        if what == 0:
            add_run(home, clock, chat_id=chats[0], tokens=count, cost=cost, ago=ago)
        elif what == 1:
            add_ask(home, clock, rng.choice(tasks_), count or 5, cost)
            count = count or 5
        elif what == 2:
            add_forgotten(home, clock, count or 7, cost)
            count = count or 7
        else:
            task_id = rng.choice(tasks_)
            engine = rng.choice(["claude", "codex", "job"])
            if engine == "job":
                count, cost = 0, 0
            run_id = add_run(home, clock, task_id, tokens=count, cost=cost, ago=ago, engine=engine)
            if count and rng.random() < 0.5:
                # A search can claim more than its run: it is still inside the run.
                spent = None if cost is None else rng.randint(0, cost + 100)
                add_search(home, task_id, run_id, rng.randint(0, count + 100), spent)
        tokens += count or 0
        money += cost or 0
        silent += count is None
    return tokens, money, silent


@pytest.mark.parametrize("seed", range(20))
def test_HQ01_every_grouping_adds_up_to_what_is_stored(
    home: Home, workspace: Path, clock: Clock, seed: int
) -> None:
    tokens, money, silent = made_up(home, workspace, clock, seed)
    for by in usage.BY:
        found = usage.report(home, home.owner, days=30, by=by, tz="Asia/Kolkata")
        for part in (found["rows"], found["days"]):
            assert sum(r["tokens"] for r in part) == tokens  # type: ignore[attr-defined]
            assert sum(r["microusd"] for r in part) == money  # type: ignore[attr-defined]
            assert sum(r["unreported"] for r in part) == silent  # type: ignore[attr-defined]
        assert found["total"]["tokens"] == tokens  # type: ignore[index]
    assert all(r.tokens >= 0 for r in usage.load(home, home.owner, clock() - timedelta(days=30)))


def test_HQ02_what_was_not_reported_is_said_and_jobs_are_counted(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    add_run(home, clock, task_id, tokens=None)
    add_run(home, clock, task_id, tokens=0, cost=0, engine="job")
    found: dict[str, Any] = usage.report(home, home.owner, by="model")
    assert found["total"]["unreported"] == 1
    assert found["total"]["tokens"] == 0
    assert found["jobs"] == 1
    assert {r["name"] for r in found["rows"]} == {"not reported", "no model"}


def test_HQ03_purposes_and_the_day_of_the_person(home: Home, workspace: Path, clock: Clock) -> None:
    task_id = make(home, workspace)
    first = add_run(home, clock, task_id, tokens=1, ago=timedelta(hours=12))
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO proofs(id, task_id, run_id, contract_hash, passed, results, created_at)"
            " VALUES (?,?,?,'h',0,'[]',?)",
            (new_id("pr"), task_id, first, stamp(clock() - timedelta(hours=11))),
        )
    second = add_run(home, clock, task_id, tokens=10, ago=timedelta(hours=1))
    add_search(home, task_id, second, 4, None)
    add_ask(home, clock, task_id, 100, None)
    add_run(home, clock, chat_id=add_chat(home, workspace, clock), tokens=1000)
    rows = {r["name"]: r["tokens"] for r in usage.report(home, home.owner)["rows"]}  # type: ignore[attr-defined]
    assert rows == {
        usage.FIRST: 1,
        usage.REPEAT: 6,
        usage.SEARCH: 4,
        usage.ASKS: 100,
        usage.CHAT: 1000,
    }
    # The clock is at 10:00 UTC: 22:00 of the day before is still "yesterday" in London,
    # and already "today" in Tokyo.
    london = usage.report(home, home.owner, days=2, tz="Europe/London")["days"]
    tokyo = usage.report(home, home.owner, days=2, tz="Asia/Tokyo")["days"]
    assert [d["tokens"] for d in london] == [1, 1110]  # type: ignore[attr-defined]
    assert [d["tokens"] for d in tokyo] == [0, 1111]  # type: ignore[attr-defined]


def _week(rng: random.Random, kind: str, n: int) -> list[float]:
    if kind == "steady":
        return [max(0.0, rng.gauss(20_000, 2_000)) for _ in range(n)]
    if kind == "wide":
        return [rng.uniform(5_000, 60_000) for _ in range(n)]
    return [rng.lognormvariate(math.log(15_000), 0.7) for _ in range(n)]  # now and then much more


@pytest.mark.parametrize("kind", ["steady", "wide", "skewed"])
def test_HQ04_the_range_holds_the_true_week_in_80_of_100(kind: str) -> None:
    rng = random.Random(7)
    held = 0
    for _ in range(100):
        parts, truth = [], 0.0
        for _schedule in range(rng.randint(1, 4)):
            starts = rng.choice([1, 5, 7, 14, 56])
            past = _week(rng, kind, rng.randint(5, 20))
            parts.append(forecast.span(past, starts, starts, starts))
            truth += sum(_week(rng, kind, starts))
        low, high = forecast.together(parts)
        held += low <= truth <= high
    assert held >= 80, f"{kind}: the range held the true value {held} times in 100"


def test_HQ05_fewer_than_five_runs_are_not_enough(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", engine="claude")
    for number in range(6):
        week = forecast.week(home, home.owner)
        [one] = week.schedules
        assert (one.tokens is None) == (number < 5), number
        assert one.rests_on == number
        occurrence = make(home, workspace, parent_id=task_id, engine="claude")
        with home.db.tx() as tx:
            tx.execute(
                "UPDATE tasks SET status = 'cancelled', next_wake_id = NULL,"
                " waiting_kind = NULL WHERE id = ?",
                (occurrence,),
            )
        add_run(home, clock, occurrence, tokens=1000)
    assert week.not_counted == 0
    assert week.tokens is not None
    low, high = week.tokens
    assert low <= 7000 <= high


def test_HQ06_what_will_not_fit_is_said_first_with_one_thing_to_do(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", engine="claude")
    for _ in range(6):
        occurrence = make(home, workspace, parent_id=task_id, engine="claude")
        with home.db.tx() as tx:
            tx.execute(
                "UPDATE tasks SET status = 'cancelled', next_wake_id = NULL,"
                " waiting_kind = NULL WHERE id = ?",
                (occurrence,),
            )
        add_run(home, clock, occurrence, tokens=50_000, ago=timedelta(days=3))
    caps.set_caps(home, home.owner, tokens=10_000, microusd=None)
    week = forecast.week(home, home.owner)
    assert week.wont_fit
    assert week.wont_fit[0].startswith("Will not fit,")
    assert "Do the thing" in week.uses_most
    assert "worker " in week.uses_most
    assert week.limits == []  # no engine reported one, so none is named
    note = {
        "kind": "rate_limit",
        "data": {
            "status": "rejected",
            "rateLimitType": "five_hour",
            "resetsAt": (clock() + timedelta(days=2)).timestamp(),
        },
    }
    run_id = add_run(home, clock, task_id, tokens=1)
    with home.db.tx() as tx:
        events.emit(tx, home.owner, "note", note, task_id=task_id, run_id=run_id)
    [said] = forecast.week(home, home.owner).limits
    assert "claude reported that its five hour limit is reached" in said


def test_HQ07_worker_usage_says_the_totals_and_the_week(
    home: Home, workspace: Path, clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    from theworker_harness.cli.main import main

    task_id = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", engine="claude")
    add_run(home, clock, task_id, tokens=1200)
    add_run(home, clock, task_id, tokens=None)
    assert main(["--home", str(home.path), "usage", "--by", "engine"]) == 0
    said = capsys.readouterr().out
    assert "1,200 tokens" in said
    assert "1 not reported" in said
    assert "not enough yet (0 of 5 finished runs)" in said
    assert main(["--home", str(home.path), "usage", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["spent"]["total"]["tokens"] == 1200
    assert main(["--home", str(home.path), "usage", "--days", "0"]) == 2


def test_HQ03_a_run_with_nothing_to_do_is_named_needless(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    run_id = add_run(home, clock, task_id, tokens=50)
    with home.db.tx() as tx:
        events.emit(tx, home.owner, "schedule.unwritten", {}, task_id=task_id)
        tx.execute(
            "UPDATE tasks SET status = 'cancelled', next_wake_id = NULL, waiting_kind = NULL"
            " WHERE id = ?",
            (task_id,),
        )
    assert run_id
    rows = usage.report(home, home.owner)["rows"]
    assert [r["name"] for r in rows] == [usage.NEEDLESS]  # type: ignore[attr-defined]
