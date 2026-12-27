"""A watched schedule never waits longer because earlier starts for the same thing got nowhere."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, Fake, make

from theworker_harness.core import clock as core_clock
from theworker_harness.core import notices, tasks, tick, watches
from theworker_harness.core.controls import EngineControls
from theworker_harness.home import Home
from theworker_harness.types import (
    ChecksLook,
    Contract,
    FileCheck,
    FilesLook,
    Finished,
    Limits,
    RunRequest,
    ToolContext,
)

pytest_plugins = ("core_fixtures",)

EVERY_TEN = "FREQ=MINUTELY;INTERVAL=10"
FINE = FileCheck(path="status.txt", contains="fine")  # no process, as it is looked at for days


@pytest.mark.parametrize("case", ["broken again", "failing anew", "after connection errors"])
async def test_HT08_a_real_event_starts_at_the_next_look_whatever_happened_before(
    home: Home, workspace: Path, clock: Clock, case: str
) -> None:
    status = workspace / "status.txt"
    status.write_text("fine", "utf-8")
    task_id = make(
        home,
        workspace,
        rule=EVERY_TEN,
        contract=Contract(checks=[FINE]),
        limits=Limits(max_attempts=1),
    )
    look = ChecksLook() if case == "failing anew" else FilesLook(patterns=["status.txt"])
    watches.set_watch(home, "local", task_id, look, full_every=None)
    engine = Fake(lambda request: "I am done.")
    if case == "after connection errors":
        engine.act = lambda request: Finished("error", "", error="Connection reset.")

    async def minutes(count: int) -> int:
        before = len(engine.requests)
        for _ in range(count // 10):
            await tick.tick(home, {"fake": engine})
            clock.move(minutes=10)
        return len(engine.requests) - before

    await minutes(20)
    status.write_text("broken", "utf-8")
    await minutes((24 if case == "broken again" else 8) * 60)  # so long that added waits had shown
    if case != "after connection errors":
        status.write_text("fine", "utf-8")
        await minutes(60)
        status.write_text("broken", "utf-8")
    assert await minutes(20) >= 1
    assert tasks.list_(home, "local", parent_id=task_id)


async def test_HT08_a_run_that_stays_open_for_a_day_is_told_once_and_nothing_else_changes(
    home: Home, workspace: Path, clock: Clock
) -> None:
    status = workspace / "status.txt"
    status.write_text("broken", "utf-8")
    nine = "FREQ=DAILY;BYHOUR=9"
    task_id = make(home, workspace, rule=nine, contract=Contract(checks=[FINE]))
    watches.set_watch(home, "local", task_id, FilesLook(patterns=["status.txt"]))
    engine = Fake(lambda request: "I am done.")

    def told() -> list[str]:
        return [n.text for n in notices.recent(home, "local", about="schedule")]

    async def until(day: int, hour: int) -> None:
        end = clock.now.replace(day=day, hour=hour, minute=0)
        while clock.now < end:
            await tick.tick(home, {"fake": engine})
            clock.move(minutes=30)

    start = clock.now.day
    await until(start + 1, 8)
    assert told() == []
    await until(start + 4, 12)
    (said,) = told()
    assert "stands still" in said
    assert "for a day" in said
    assert len(tasks.list_(home, "local", parent_id=task_id)) == 1


def _watched(home: Home, workspace: Path) -> str:
    (workspace / "status.txt").write_text("fine", "utf-8")
    task_id = make(home, workspace, rule=EVERY_TEN, contract=Contract(checks=[FINE]))
    watches.set_watch(home, "local", task_id, FilesLook(patterns=["status.txt"]), full_every=None)
    return task_id


def _later(home: Home, request: RunRequest) -> None:
    context = ToolContext(
        owner="local",
        workspace=request.cwd,
        access=request.access,
        task_id=request.task_id,
        chat_id=None,
        run_id=request.run_id,
    )
    at = core_clock.now() + timedelta(minutes=30)
    EngineControls(home).propose_next(context, at, "waiting", ())


async def test_HT08_six_asks_to_go_on_later_for_one_event_are_told_once_with_their_cost(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = _watched(home, workspace)

    def act(request: RunRequest) -> str:
        _later(home, request)
        return "I wait."

    engine = Fake(act)

    async def pass_time(count: int) -> None:
        for _ in range(count // 10):
            await tick.tick(home, {"fake": engine})
            clock.move(minutes=10)

    def told() -> list[str]:
        return [n.text for n in notices.recent(home, "local", 100, about="schedule")]

    (workspace / "status.txt").write_text("broken", "utf-8")
    await tick.tick(home, {"fake": engine})
    while len(engine.requests) < 5:
        await pass_time(10)
    assert told() == []
    await pass_time(8 * 60)
    (said,) = [text for text in told() if "asked to go on later" in text]
    assert "6 times" in said
    assert "$0.0060" in said
    assert f"worker schedule pause {task_id[:12]}" in said


async def test_HT08_a_healthy_quiet_schedule_never_gets_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    _watched(home, workspace)
    asked: set[str] = set()

    def act(request: RunRequest) -> str:
        if request.task_id not in asked:  # each event: ask once, then do it
            asked.add(request.task_id or "")
            _later(home, request)
            return "I wait."
        (request.cwd / "status.txt").write_text("fine", "utf-8")
        return "done"

    engine = Fake(act)
    for turn in range(10):
        (workspace / "status.txt").write_text(f"broken {turn}", "utf-8")
        for _ in range(12):
            await tick.tick(home, {"fake": engine})
            clock.move(minutes=10)
    assert len(engine.requests) >= 12
    assert not [n for n in notices.recent(home, "local", 100) if "asked to go on" in n.text]
