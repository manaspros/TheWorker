from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from core_support import (
    DONE,
    PERSON,
    Clock,
    Fake,
    check_rules,
    claim_run,
    due,
    make,
    python,
    writes,
)

from theworker_harness.core import approvals, contracts, schedule, tasks, tick
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.store.events import after, emit
from theworker_harness.types import (
    Contract,
    EngineEvent,
    Finished,
    Limits,
    Note,
    RunRequest,
    Usage,
)

pytest_plugins = ("core_fixtures",)


async def test_a_task_that_works_is_done_with_its_proof(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    engine = Fake(writes("done.txt"))
    assert await tick.tick(home, {"fake": engine}) == [task_id]
    task = tasks.get(home, "local", task_id)
    assert task.status == "done"
    assert task.proof_id == tasks.proofs(home, "local", task_id)[-1].id
    (run,) = tasks.runs(home, "local", task_id)
    assert (run.engine, run.engine_version, run.model, run.status, run.exit_code) == (
        "fake",
        "1.0",
        "fake-model",
        "ok",
        0,
    )
    assert (run.usage, run.cost_microusd) == (Usage(100, 0, 10), 1000)
    types = [e.type for e in after(home.db, "local", task_id=task_id)]
    assert types == [
        "task.created",
        "engine_chosen",
        "run.started",
        "steering_files",
        "results_before",
        "checks_before",
        "started",
        "text",
        "finished",
        "results_made",
        "proof",
        "task.closed",
    ]
    assert await tick.tick(home, {"fake": engine}) == []
    check_rules(home)


async def test_HL01_every_wait_in_a_long_life_has_one_wake(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, limits=Limits(max_attempts=2, max_no_progress=9))
    engine = Fake()
    for _ in range(8):
        await tick.tick(home, {"fake": engine})
        check_rules(home)
        clock.now = max(clock.now, due(home, task_id))
    assert len(engine.requests) == 2


async def test_HL03_a_missed_wake_fires_once(home: Home, workspace: Path, clock: Clock) -> None:
    start = clock.now + timedelta(hours=1)
    parent = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", tz="Asia/Kolkata", start_at=start)
    assert due(home, parent) == datetime(2027, 1, 5, 3, 30, tzinfo=UTC)
    clock.now = datetime(2027, 1, 15, 12, 0, tzinfo=UTC)  # ten occurrences were missed
    engine = Fake(writes("done.txt"))
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 1
    assert len(tasks.list_(home, "local", parent_id=parent)) == 1
    again = tasks.get(home, "local", parent)
    assert (again.status, due(home, parent)) == (
        "waiting_wake",
        datetime(2027, 1, 16, 3, 30, tzinfo=UTC),
    )
    fired = home.db.read().execute(
        "SELECT count(*) FROM wakes WHERE task_id = ? AND status = 'fired'", (parent,)
    )
    assert fired.fetchone()[0] == 1
    check_rules(home)


async def test_HL03_a_late_one_time_task_runs_once(
    home: Home, workspace: Path, clock: Clock
) -> None:
    make(home, workspace, start_at=clock.now + timedelta(hours=1))
    engine = Fake(writes("done.txt"))
    assert await tick.tick(home, {"fake": engine}) == []
    clock.move(days=30)
    await tick.tick(home, {"fake": engine})
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 1


async def test_a_repeating_task_proves_each_occurrence_and_ends_with_its_rule(
    home: Home, workspace: Path, clock: Clock
) -> None:
    parent = make(home, workspace, rule="FREQ=DAILY;COUNT=2", contract=DONE)
    engine = Fake(writes("done.txt"))
    for _ in range(4):
        await tick.tick(home, {"fake": engine})
        clock.move(days=1)
        check_rules(home)
    children = tasks.list_(home, "local", parent_id=parent)
    assert [c.status for c in children] == ["done", "done"]
    assert tasks.get(home, "local", parent).status == "expired"


async def test_a_repeating_task_does_not_pile_up(home: Home, workspace: Path, clock: Clock) -> None:
    parent = make(home, workspace, rule="FREQ=HOURLY", limits=Limits(max_no_progress=50))
    for _ in range(3):
        clock.move(hours=1)
        await tick.tick(home, {"fake": Fake()})
    assert len(tasks.list_(home, "local", parent_id=parent)) == 1
    assert "occurrence_skipped" in [e.type for e in after(home.db, "local", task_id=parent)]


async def test_waking_or_moving_a_schedule_keeps_the_schedule(
    home: Home, workspace: Path, clock: Clock
) -> None:
    parent = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", contract=DONE)
    planned = due(home, parent)
    tasks.wake_now(home, "local", parent)
    assert due(home, parent) == planned
    assert len(tasks.list_(home, "local", parent_id=parent)) == 1
    with pytest.raises(Refused, match="still open"):
        tasks.wake_now(home, "local", parent)
    # Moved twice: what counts is the place it had in the calendar.
    tasks.reschedule(home, "local", parent, clock.now + timedelta(hours=2))
    tasks.reschedule(home, "local", parent, clock.now + timedelta(hours=1))
    clock.move(hours=1)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert due(home, parent) == planned + timedelta(days=1)
    clock.now = planned + timedelta(days=1)
    await tick.tick(home, {"fake": Fake()})
    assert due(home, parent) == planned + timedelta(days=2)
    check_rules(home)


async def test_HL06_an_occurrence_that_waits_for_the_person_is_not_piled_upon(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """It asked something it needs. One that only waits for a judgement is replaced (HP07)."""
    parent = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", contract=PERSON)

    def asks(request: object) -> str:
        running = home.db.read().execute("SELECT id FROM tasks WHERE status = 'running'")
        tasks.ask_person(home, running.fetchone()["id"], "Which one?")
        return "I need to know."

    for _ in range(4):
        clock.move(days=1)
        await tick.tick(home, {"fake": Fake(asks)})
    (child,) = tasks.list_(home, "local", parent_id=parent)
    skipped = [e for e in after(home.db, "local", task_id=parent) if e.type == "occurrence_skipped"]
    assert len(skipped) == 3
    tasks.confirm_done(home, "local", child.id, True)
    clock.move(days=1)
    await tick.tick(home, {"fake": Fake()})
    assert len(tasks.list_(home, "local", parent_id=parent)) == 2


@pytest.mark.parametrize("last", ["NEXT: 2 h waiting for the office", "NEXT: 10 m again", "Done."])
async def test_HL04_waiting_for_someone_else_is_not_going_in_circles(
    home: Home, workspace: Path, clock: Clock, last: str
) -> None:
    """Only a wait of about an hour or more leaves the count alone, and attempts still end it."""
    limits = Limits(max_attempts=6, max_no_progress=2)
    task_id = make(home, workspace, limits=limits)
    engine = Fake(lambda request: last)
    for _ in range(12):
        await tick.tick(home, {"fake": engine})
        clock.move(days=1)
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    if "office" in last:
        assert (len(engine.requests), task.no_progress) == (6, 0)
        assert "tried 6 times" in (task.waiting_on or "")
    else:
        assert len(engine.requests) == 3
        assert "changed nothing" in (task.waiting_on or "")


async def test_HL05_a_wait_does_not_forget_the_runs_that_changed_nothing(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, limits=Limits(max_no_progress=5))
    said = iter(["x", "x", "NEXT: 2 h waiting for the office", "x"])
    counts = []
    for _ in range(4):
        await tick.tick(home, {"fake": Fake(lambda request: next(said))})
        counts.append(tasks.get(home, "local", task_id).no_progress)
        clock.move(hours=3)
    assert counts == [0, 1, 1, 2]


@pytest.mark.parametrize("usage", [Usage(), Usage(5, 0, 5, known=False)])
async def test_HL04_unknown_tokens_stop_at_a_token_limit(
    home: Home, workspace: Path, clock: Clock, usage: Usage
) -> None:
    task_id = make(home, workspace, limits=Limits(max_tokens=1000))
    engine = Fake(lambda request: Finished("ok", "", usage, None))
    for _ in range(2):
        await tick.tick(home, {"fake": engine})
        clock.move(days=1)
    task = tasks.get(home, "local", task_id)
    assert (task.waiting_kind, len(engine.requests)) == ("budget", 1)
    tasks.raise_limits(home, "local", task_id, max_tokens=None)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 2


async def test_HL04_a_run_that_was_lost_used_an_unknown_number_of_tokens(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, limits=Limits(max_tokens=1000))
    assert await claim_run(home, Fake(), "dies")
    clock.move(minutes=5)
    tick.recover(home)
    assert await claim_run(home, Fake(), "next") is None
    assert tasks.get(home, "local", task_id).waiting_kind == "budget"


def test_HL04_a_task_waits_while_other_runs_hold_the_money(
    home: Home, workspace: Path, clock: Clock
) -> None:
    parent = make(home, workspace, access="read_only", limits=Limits(max_microusd=1000))
    able = {"fake": Fake().probe()}
    first = tick.claim_next(home, able, "a", set(), 2)
    assert first is not None
    assert (first.task.id, first.max_microusd) == (parent, 1000)
    part = make(home, workspace, access="read_only", parent_id=parent)
    skipped: set[str] = set()
    assert tick.claim_next(home, able, "b", skipped, 2) is None
    assert skipped == {part}
    assert tasks.get(home, "local", part).status == "waiting_wake"
    tick.finish(home, first, Finished("ok", "", Usage(1, 0, 1), 400), None)
    second = tick.claim_next(home, able, "b", set(), 2)
    assert second is not None
    assert (second.task.id, second.max_microusd) == (part, 600)


async def test_HL04_attempts_stop_and_ask(home: Home, workspace: Path, clock: Clock) -> None:
    count = iter(range(99))
    engine = Fake(lambda r: writes("log.txt", str(next(count)))(r))
    task_id = make(home, workspace, limits=Limits(max_attempts=3))
    for _ in range(3):
        await tick.tick(home, {"fake": engine})
        clock.now = due(home, task_id)
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert "3 times" in (task.waiting_on or "")
    # Check-backs remind. They do not spend a run.
    for _ in range(3):
        await tick.tick(home, {"fake": engine})
        clock.now = due(home, task_id)
    assert len(engine.requests) == 3
    assert [e.type for e in after(home.db, "local", task_id=task_id)].count("reminder") == 3
    tasks.answer(home, "local", task_id, "Look in the attic")
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 4
    assert "Look in the attic" in engine.requests[-1].prompt


async def test_HL04_no_progress_stops_and_asks(home: Home, workspace: Path, clock: Clock) -> None:
    # The failure text differs each time in ways that are not progress.
    noisy = python("import time; print(f'failed in {time.time():.2f}s'); raise SystemExit(1)")
    task_id = make(
        home, workspace, contract=Contract(checks=[noisy]), limits=Limits(max_no_progress=2)
    )
    engine = Fake()
    for _ in range(6):
        await tick.tick(home, {"fake": engine})
        clock.now = due(home, task_id)
    task = tasks.get(home, "local", task_id)
    assert (task.waiting_kind, len(engine.requests)) == ("person", 3)
    assert "changed nothing" in (task.waiting_on or "")


@pytest.mark.parametrize(
    ("limits", "cost", "words"),
    [
        (Limits(max_tokens=200), 1000, "token limit"),
        (Limits(max_microusd=1500), 1000, "money limit"),
        (Limits(max_microusd=10**9), None, "unknown"),
    ],
)
async def test_HL04_budget_stops_and_asks(
    home: Home, workspace: Path, clock: Clock, limits: Limits, cost: int | None, words: str
) -> None:
    engine = Fake(cost=cost)
    task_id = make(home, workspace, limits=limits)
    for _ in range(5):
        await tick.tick(home, {"fake": engine})
        clock.now = due(home, task_id)
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "budget")
    assert words in (task.waiting_on or "")
    assert len(engine.requests) == (1 if cost is None else 2)
    if limits.max_microusd == 1500:
        assert [r.max_microusd for r in engine.requests] == [1500, 500]
    # An answer is not money. Only a new limit lets it run again.
    tasks.answer(home, "local", task_id, "go on")
    before = len(engine.requests)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == before
    tasks.raise_limits(home, "local", task_id, max_tokens=None, max_microusd=None)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == before + 1


async def test_HL05_a_proposal_is_clamped(home: Home, workspace: Path, clock: Clock) -> None:
    limits = Limits(min_wait_s=600, max_wait_s=3600)
    for asked, given in ((1, 600), (1800, 1800), (10**8, 3600)):
        task_id = make(home, workspace, limits=limits)

        def act(request: RunRequest, task_id: str = task_id, asked: int = asked) -> str:
            at = clock.now + timedelta(seconds=asked)
            schedule.propose(home, task_id, at, "the build", run_id=request.run_id)
            return "waiting for the build"

        await tick.tick(home, {"fake": Fake(act)})
        wake = tasks.get(home, "local", task_id).wake
        assert wake is not None
        assert (wake.kind, wake.reason) == ("proposed", "the build")
        assert wake.due_at == clock.now + timedelta(seconds=given)
        with pytest.raises(NotFound):
            schedule.propose(home, task_id, clock.now, "late")
        tasks.cancel(home, "local", task_id)


async def test_HL05_an_engine_without_tools_can_propose_in_words(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake(lambda r: "Started it.\nNEXT: 2 h waiting for the build")})
    wake = tasks.get(home, "local", task_id).wake
    assert wake is not None
    assert (wake.due_at - clock.now, wake.reason) == (timedelta(hours=2), "waiting for the build")


async def test_without_a_proposal_the_back_off_table_is_used(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, tz="Asia/Kolkata", limits=Limits(max_no_progress=20))
    waits = []
    for _ in range(5):
        await tick.tick(home, {"fake": Fake()})
        waits.append(due(home, task_id) - clock.now)
        clock.now = due(home, task_id)
    assert waits[:3] == [timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2)]
    assert clock.now.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %H:%M") == "06 09:00"
    assert waits[4] == timedelta(days=1)


def test_HL06_local_time_survives_a_clock_change() -> None:
    rule = "DTSTART:20270301T090000\nRRULE:FREQ=DAILY"
    at = datetime(2027, 3, 27, 0, 0, tzinfo=UTC)
    seen = []
    for _ in range(3):
        found = schedule.next_occurrence(rule, "Europe/Berlin", at)
        assert found is not None
        seen.append(found.strftime("%d %H:%M"))
        at = found
    assert seen == ["27 08:00", "28 07:00", "29 07:00"]


@pytest.mark.parametrize(
    ("start", "after_", "expected"),
    [
        # 02:30 does not exist on 28 March: once, moved to 03:30 local time.
        ("20270327T023000", "2027-03-27T02:00Z", ["28 01:30", "29 00:30"]),
        # 02:30 exists twice on 31 October: the first one only.
        ("20271030T023000", "2027-10-30T01:00Z", ["31 00:30", "01 01:30"]),
    ],
)
def test_HL06_skipped_and_repeated_hours(start: str, after_: str, expected: list[str]) -> None:
    at = datetime.fromisoformat(after_)
    seen = []
    for _ in expected:
        found = schedule.next_occurrence(f"DTSTART:{start}\nRRULE:FREQ=DAILY", "Europe/Berlin", at)
        assert found is not None
        seen.append(found.strftime("%d %H:%M"))
        at = found
    assert seen == expected


def test_schedules_that_make_no_sense_are_refused(
    home: Home, workspace: Path, clock: Clock
) -> None:
    for rule, tz in (
        ("FREQ=SECONDLY", "UTC"),
        ("every day", "UTC"),
        ("FREQ=DAILY;UNTIL=20200101T000000Z", "UTC"),
        ("FREQ=DAILY", "Mars/Base"),
        ("FREQ=WEEKLY;BYMONTH=2;BYMONTHDAY=30", "UTC"),
        ("FREQ=DAILY;INTERVAL=7;BYDAY=TU", "UTC"),
        ("FREQ=DAILY;INTERVAL=0", "UTC"),
        ("FREQ=MINUTELY;COUNT=99999999", "UTC"),
        ("FREQ=DAILY;COUNT=many", "UTC"),
        ("DTSTART:20270101T090000\nRRULE:FREQ=DAILY\nRDATE:20270102T090000", "UTC"),
    ):
        with pytest.raises(Refused):
            make(home, workspace, rule=rule, tz=tz)
    assert (
        schedule.next_occurrence(
            schedule.anchored("FREQ=DAILY;UNTIL=20270106T120000Z", "Asia/Kolkata", clock.now),
            "Asia/Kolkata",
            datetime(2027, 1, 6, 11, 0, tzinfo=UTC),
        )
        is None
    )


async def test_an_end_date_ends_the_task(home: Home, workspace: Path, clock: Clock) -> None:
    end = clock.now + timedelta(minutes=3)
    task_id = make(home, workspace, limits=Limits(expires_at=end))
    await tick.tick(home, {"fake": Fake()})
    assert due(home, task_id) == end
    clock.now = end
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", task_id).status == "expired"


async def test_cancel_stops_a_running_engine_and_nothing_is_stored_after(
    home: Home, workspace: Path
) -> None:
    engine = Fake(writes("done.txt"), pause=30)
    task_id = make(home, workspace)
    job = asyncio.create_task(tick.tick(home, {"fake": engine}))
    while not engine.requests:
        await asyncio.sleep(0.01)
    tasks.cancel(home, "local", task_id)
    await asyncio.wait_for(job, 5)
    assert engine.closed == 1
    assert tasks.get(home, "local", task_id).status == "cancelled"
    assert [r.status for r in tasks.runs(home, "local", task_id)] == ["cancelled"]
    assert tasks.proofs(home, "local", task_id) == []


async def test_an_outdated_worker_stores_nothing(home: Home, workspace: Path, clock: Clock) -> None:
    task_id = make(home, workspace)
    able = {"fake": Fake().probe()}
    old = tick.claim_next(home, able, "old", set())
    assert old is not None
    assert tick.claim_next(home, able, "other", set()) is None
    clock.move(seconds=tick.LEASE_S + 1)
    tick.recover(home)
    new = await claim_run(home, Fake(), "new")
    assert new is not None
    assert new.task.fence == old.task.fence + 1
    (workspace / "done.txt").touch()
    proof = await contracts.prove(home, old.task, old.run_id)
    assert proof.passed

    def everything() -> list[str]:
        return list(home.db.read().iterdump())

    before = everything()
    ok = Finished("ok", "I did it", cost_microusd=1)
    with pytest.raises(tick.LeaseLost):
        tick.finish(home, old, ok, proof)
    with pytest.raises(tick.LeaseLost):
        tick.renew(home, old)
    assert everything() == before
    assert [r.status for r in tasks.runs(home, "local", task_id)] == ["lost", "running"]
    tick.finish(home, new, ok, await contracts.prove(home, new.task, new.run_id))
    assert tasks.get(home, "local", task_id).status == "done"


async def test_lost_runs_restart_at_once_then_back_off(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    waits = []
    for _ in range(3):
        assert await claim_run(home, Fake(), "w")
        clock.move(seconds=tick.LEASE_S + 1)
        tick.recover(home)
        waits.append((due(home, task_id) - clock.now).total_seconds())
        clock.now = due(home, task_id)
    assert waits == [0, 300, 1800]


async def test_stopping_the_harness_gives_the_task_back(home: Home, workspace: Path) -> None:
    engine = Fake(pause=30)
    task_id = make(home, workspace)
    stop = asyncio.Event()
    job = asyncio.create_task(tick.serve(home, {"fake": engine}, stop))
    while not engine.requests:
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(job, 5)
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.attempts, engine.closed) == ("waiting_wake", 0, 1)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, "local", task_id).status == "done"


@pytest.mark.parametrize("how", ["raises", "says nothing", "hangs", "error"])
async def test_an_engine_that_breaks_is_an_error_not_an_end(
    home: Home, workspace: Path, clock: Clock, how: str
) -> None:
    def act(request: RunRequest) -> Finished:
        if how == "raises":
            raise RuntimeError("boom")
        return Finished("error", "", error="not logged in")

    engine = Fake(act, pause=30 if how == "hangs" else 0)
    if how == "says nothing":

        async def silent(request: RunRequest):  # type: ignore[no-untyped-def]
            return
            yield

        engine.run = silent  # type: ignore[method-assign]
    task_id = make(home, workspace, contract=PERSON, limits=Limits(run_timeout_s=0.1))
    await tick.tick(home, {"fake": engine})
    (run,) = tasks.runs(home, "local", task_id)
    assert run.status == ("timeout" if how == "hangs" else "error")
    # The person is not asked whether broken work is done.
    task = tasks.get(home, "local", task_id)
    assert task.status == "waiting_wake"
    assert task.wake is not None
    assert "did not finish" in task.wake.reason


async def test_a_missing_engine_waits_without_spending_attempts(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, engine="codex")
    other = Fake(writes("done.txt"))
    await tick.tick(home, {"fake": other})
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind, task.attempts) == ("waiting_on", "event", 0)
    clock.now = due(home, task_id)
    await tick.tick(home, {"codex": Fake(writes("done.txt"), name="codex")})
    assert tasks.get(home, "local", task_id).status == "done"
    assert other.requests == []


async def test_a_question_and_an_honest_no_go_to_the_person(
    home: Home, workspace: Path, clock: Clock
) -> None:
    def asks(request: RunRequest) -> str:
        tasks.ask_person(home, task_id, "Which colour?", run_id=request.run_id)
        return "I asked."

    task_id = make(home, workspace)
    engine = Fake(asks)
    await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", task_id)
    assert (task.waiting_kind, task.waiting_on) == ("person", "Which colour?")
    tasks.answer(home, "local", task_id, "Blue")
    engine.act = lambda r: "Tried.\nCANNOT: there is no blue paint"
    await tick.tick(home, {"fake": engine})
    assert "you had asked: Which colour?" in engine.requests[-1].prompt
    assert "Blue" in engine.requests[-1].prompt
    assert "no blue paint" in (tasks.get(home, "local", task_id).waiting_on or "")


async def test_an_answer_during_a_run_is_not_missed(home: Home, workspace: Path) -> None:
    def answered(request: RunRequest) -> str:
        if len(engine.requests) == 1:
            tasks.answer(home, "local", task_id, "Use the back door")
        else:
            writes("done.txt")(request)
        return "ok"

    engine = Fake(answered)
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": engine})
    assert "Use the back door" in engine.requests[1].prompt
    assert tasks.get(home, "local", task_id).status == "done"


async def test_two_writers_never_share_a_folder_but_readers_run_together(
    home: Home, workspace: Path
) -> None:
    active = {"now": 0, "most": 0}

    class Counting(Fake):
        async def run(self, request: RunRequest):  # type: ignore[no-untyped-def]
            active["now"] += 1
            active["most"] = max(active["most"], active["now"])
            await asyncio.sleep(0.4)  # longer than starting one takes
            active["now"] -= 1
            (request.cwd / "done.txt").touch()
            yield Finished("ok", "")

    for access, most in (("workspace_write", 1), ("read_only", 3)):
        active["most"] = 0
        (workspace / "done.txt").unlink(missing_ok=True)
        ids = [make(home, workspace, access=access) for _ in range(3)]
        await tick.tick(home, {"fake": Counting()}, max_parallel=3)
        assert active["most"] == most
        assert {tasks.get(home, "local", i).status for i in ids} == {"done"}


def test_unknown_and_not_yours_look_the_same(home: Home, workspace: Path) -> None:
    task_id = make(home, workspace)
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('eve','Eve','x')")
    asked = approvals.ask(home, task_id, "send", {"a": 1})
    calls: list[Callable[[str, str], object]] = [
        lambda who, i: tasks.get(home, who, i),
        lambda who, i: tasks.runs(home, who, i),
        lambda who, i: tasks.proofs(home, who, i),
        lambda who, i: tasks.messages(home, who, i),
        lambda who, i: tasks.cancel(home, who, i),
        lambda who, i: tasks.fail(home, who, i, ""),
        lambda who, i: tasks.wake_now(home, who, i),
        lambda who, i: tasks.reschedule(home, who, i, datetime.now(UTC)),
        lambda who, i: tasks.answer(home, who, i, "x"),
        lambda who, i: tasks.confirm_done(home, who, i, True),
        lambda who, i: tasks.set_contract(home, who, i, Contract()),
        lambda who, i: tasks.raise_limits(home, who, i, max_attempts=99),
        lambda who, i: tasks.create(home, who, "g", workspace, parent_id=i),
        lambda who, i: tasks.create(home, who, "g", workspace, needs=[i]),
    ]
    for call in calls:
        texts = []
        for who, ident in (("eve", task_id), ("eve", "task_nope"), ("local", "task_nope")):
            with pytest.raises(NotFound) as caught:
                call(who, ident)
            texts.append(str(caught.value))
        assert len(set(texts)) == 1
    with pytest.raises(NotFound):
        approvals.decide(home, "eve", asked, True)
    assert approvals.pending(home, "eve") == []
    assert tasks.list_(home, "eve") == []
    with pytest.raises(NotFound):
        tasks.create(home, "nobody", "g", workspace)


def test_a_closed_task_takes_no_orders(home: Home, workspace: Path) -> None:
    task_id = make(home, workspace)
    tasks.fail(home, "local", task_id, "not worth it")
    assert tasks.get(home, "local", task_id).status == "failed"
    for call in (tasks.wake_now, tasks.cancel):
        with pytest.raises(Refused):
            call(home, "local", task_id)
    with pytest.raises(sqlite3.IntegrityError), home.db.tx() as tx:
        tx.execute("UPDATE tasks SET status = 'waiting_wake' WHERE id = ?", (task_id,))


async def test_the_sweeper_repairs_what_can_be_repaired_and_goes_on(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The database refuses these states, so its triggers are taken away to make them."""
    unreadable, asleep, fine = (make(home, workspace, access="read_only") for _ in range(3))
    conn = home.db.read()
    conn.execute("DROP TRIGGER wake_in_use")
    conn.execute("UPDATE tasks SET contract = '{', contract_hash = 'x' WHERE id = ?", (unreadable,))
    conn.execute("UPDATE wakes SET status = 'cancelled' WHERE task_id = ?", (asleep,))
    engine = Fake(writes("done.txt"))
    await tick.tick(home, {"fake": engine})
    assert [tasks.get(home, "local", i).status for i in (asleep, fine)] == ["done", "done"]
    assert "task.repaired" in [e.type for e in after(home.db, "local", task_id=asleep)]


def test_ending_one_expired_task_ends_those_under_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """Found by the random walk: the sweeper once acted on tasks as they were before."""
    limits = Limits(expires_at=clock.now + timedelta(hours=1))
    parent = make(home, workspace, limits=limits)
    child = make(home, workspace, limits=limits, parent_id=parent)
    waits = make(home, workspace, limits=limits, needs=[child])
    clock.move(hours=1)
    tick.recover(home)
    found = [tasks.get(home, "local", i).status for i in (parent, child, waits)]
    assert found == ["expired", "cancelled", "expired"]
    check_rules(home)


def test_moving_a_schedule_twice_to_now(home: Home, workspace: Path, clock: Clock) -> None:
    """Found by the random walk: both moves once claimed the same place in the calendar."""
    parent = make(home, workspace, rule="FREQ=HOURLY")
    able = {"fake": Fake().probe()}
    for _ in range(2):
        tasks.reschedule(home, "local", parent, clock.now)
        tick.claim_next(home, able, "w", set())
    assert due(home, parent) == clock.now + timedelta(hours=2)  # after the hour that was moved


async def test_the_person_moves_the_next_time(home: Home, workspace: Path, clock: Clock) -> None:
    end = clock.now + timedelta(days=60)
    limits = Limits(min_wait_s=3600, max_wait_s=7200, expires_at=end)
    task_id = make(home, workspace, limits=limits, contract=PERSON)
    in_a_month = clock.now + timedelta(days=30)
    for asked, stored in (
        (in_a_month, in_a_month),
        (clock.now - timedelta(days=1), clock.now),
        (end + timedelta(days=1), end),
        (clock.now, clock.now),
    ):
        assert tasks.reschedule(home, "local", task_id, asked) == stored
        assert due(home, task_id) == stored
        check_rules(home)
    engine = Fake()
    await tick.tick(home, {"fake": engine})
    # Now it waits for the person. Moving that moves the reminder and starts nothing.
    tasks.reschedule(home, "local", task_id, clock.now)
    await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", task_id)
    assert (task.waiting_kind, len(engine.requests)) == ("person", 1)
    with pytest.raises(Refused):
        tasks.reschedule(home, "local", task_id, datetime(2027, 1, 5))
    tasks.cancel(home, "local", task_id)
    with pytest.raises(Refused):
        tasks.reschedule(home, "local", task_id, clock.now)


@pytest.mark.parametrize("access", ["read_only", "workspace_write"])
async def test_the_engine_may_run_exactly_the_contracts_commands(
    home: Home, workspace: Path, access: str
) -> None:
    commands = [python("pass"), python("print('a b')")]
    contract = Contract(checks=[*commands, *DONE.checks])
    make(home, workspace, contract=contract, access=access)
    engine = Fake(writes("done.txt"))
    await tick.tick(home, {"fake": engine})
    expected = () if access == "read_only" else tuple(tuple(c.argv) for c in commands)
    assert engine.requests[0].allow_commands == expected


class Counting(Fake):
    """Says how much it used after each answer, and then does not end by itself."""

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        yield Note("usage", {"input_tokens": 100, "cached_tokens": 0, "output_tokens": 5})
        yield Note("usage", {"input_tokens": 300, "cached_tokens": 0, "output_tokens": 20})
        self.act(request)
        await asyncio.sleep(60)


@pytest.mark.parametrize("how", ["cancelled", "stopped", "timeout", "error", "lost"])
async def test_HL04_a_run_that_is_cut_off_still_counts_its_tokens(
    home: Home, workspace: Path, clock: Clock, how: str
) -> None:
    def act(request: RunRequest) -> None:
        if how == "error":
            raise RuntimeError("broke")

    limits = Limits(max_tokens=1000, run_timeout_s=1 if how == "timeout" else 60)
    task_id = make(home, workspace, limits=limits)
    engine, stop = Counting(act), asyncio.Event()
    job = asyncio.create_task(tick.serve(home, {"fake": engine}, stop))

    def used() -> int:
        found = tasks.runs(home, "local", task_id)
        return found[0].usage.input_tokens + found[0].usage.output_tokens if found else 0

    try:
        async with asyncio.timeout(20):
            while used() < 320:
                await asyncio.sleep(0.02)
            if how == "cancelled":
                tasks.cancel(home, "local", task_id)
            elif how == "lost":
                clock.move(minutes=5)
                tick.recover(home)
            elif how == "stopped":
                stop.set()
            while tasks.runs(home, "local", task_id)[0].status == "running":
                await asyncio.sleep(0.02)
    finally:
        stop.set()
        await job
    first = tasks.runs(home, "local", task_id)[0]
    assert first.status == ("cancelled" if how == "stopped" else how)
    assert first.usage == Usage(300, 0, 20)
    assert tick._spent(home.db.read(), task_id).unmeasured == 0
    notes = [e for e in after(home.db, "local", task_id=task_id) if e.type == "note"]
    assert notes == []


async def test_HL04_a_paid_search_does_not_make_an_unmeasured_run_look_measured(
    home: Home, workspace: Path
) -> None:
    def act(request: RunRequest) -> Finished:
        used = {"input_tokens": 7, "cached_tokens": 0, "output_tokens": 1, "cost_microusd": 3}
        with home.db.tx() as tx:
            emit(tx, "local", "finding", used, task_id=task_id, run_id=request.run_id)
        return Finished("ok", "", Usage(), None)

    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake(act)})
    spent = tick._spent(home.db.read(), task_id)
    assert (spent.tokens, spent.unmeasured, spent.unpriced) == (8, 1, 1)


async def test_HL04_a_run_refused_before_any_model_call_costs_the_task_nothing(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """Such as today's limit in hosted mode, or a model server that is down for days."""
    limits = Limits(max_tokens=1000, max_microusd=1000, max_no_progress=2)
    task_id = make(home, workspace, limits=limits)
    refused = Fake(lambda request: Finished("error", "", Usage(), 0, error="not today"))
    for _ in range(6):
        await tick.tick(home, {"fake": refused})
        clock.move(days=1)
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.no_progress, len(refused.requests)) == ("waiting_wake", 0, 6)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, "local", task_id).status == "done"


def test_HL06_a_slow_rule_is_refused_in_little_processor_time(clock: Clock) -> None:
    """Such a rule can come from any hosted person, many times."""
    slow = (
        "FREQ=HOURLY;BYMINUTE=10,21,36,0,23,2,29,59;BYDAY=SU,WE;BYEASTER=46;BYWEEKNO=29",
        "FREQ=MINUTELY;INTERVAL=7;BYHOUR=3;BYEASTER=46;BYWEEKNO=29",
        "FREQ=HOURLY;INTERVAL=5;BYHOUR=3;BYMONTH=2;BYMONTHDAY=30",
        "FREQ=WEEKLY;BYHOUR=21;BYYEARDAY=16;BYSETPOS=5",
        "FREQ=YEARLY;BYEASTER=46;BYWEEKNO=29;BYSETPOS=" + ",".join(map(str, range(1, 90))),
        "FREQ=DAILY;BYMONTH=2;BYMONTHDAY=30;BYMINUTE=" + ",".join(["1"] * 5000),
    )
    for rule in slow:
        began = time.thread_time()
        with pytest.raises(Refused):
            schedule.anchored(rule, "UTC", clock.now)
        assert time.thread_time() - began < 1, rule
