"""A watched schedule never waits longer because earlier starts for the same thing got nowhere."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import Clock, Fake, make, python

from theworker_harness.core import notices, tasks, tick, watches
from theworker_harness.home import Home
from theworker_harness.types import ChecksLook, Contract, FilesLook, Finished, Limits

pytest_plugins = ("core_fixtures",)

EVERY_TEN = "FREQ=MINUTELY;INTERVAL=10"
BROKEN = "import pathlib,sys; sys.exit(pathlib.Path('status.txt').read_text() != 'fine')"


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
        contract=Contract(checks=[python(BROKEN)]),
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
    await minutes(24 * 60)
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
    task_id = make(home, workspace, rule=nine, contract=Contract(checks=[python(BROKEN)]))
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
