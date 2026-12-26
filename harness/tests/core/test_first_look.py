"""A schedule that repeats a finished task knows from the start what that task saw (R16)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, Fake, make, python, writes

from theworker_harness.core import tasks, tick, watches
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import CommandLook, FilesLook, Look, RunRequest

pytest_plugins = ("core_fixtures",)
INBOX = FilesLook(patterns=["inbox/*.txt"])
LIST = CommandLook(argv=python("import os; print(sorted(os.listdir('inbox')))").argv)
EVERY_TEN = "FREQ=MINUTELY;INTERVAL=10"


@pytest.fixture
def inbox(workspace: Path) -> Path:
    folder = workspace / "inbox"
    folder.mkdir()
    (folder / "first.txt").write_text("one", "utf-8")
    return folder


def once(home: Home, workspace: Path, look: Look | None = INBOX) -> str:
    task_id = make(home, workspace)
    if look is not None:
        with home.db.tx() as tx:
            watches.remember(tx, "local", task_id, look)
    return task_id


def repeat(home: Home, workspace: Path, follows: str, look: Look = INBOX) -> str:
    task_id = make(home, workspace, rule=EVERY_TEN)
    with home.db.tx() as tx:
        watches.put(tx, "local", task_id, look, None, follows)
    return task_id


async def looks(home: Home, engine: Fake, clock: Clock, times: int = 1) -> int:
    """How many runs these looks started."""
    before = len(engine.requests)
    for _ in range(times):
        clock.move(minutes=10)
        await tick.tick(home, {"fake": engine})
    return len(engine.requests) - before


@pytest.mark.parametrize("look", [INBOX, LIST])
async def test_HT01_an_unchanged_list_starts_no_engine_after_the_task_that_did_it(
    home: Home, workspace: Path, clock: Clock, inbox: Path, look: Look
) -> None:
    engine = Fake(writes("done.txt"))
    first = once(home, workspace, look)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", first).status == "done"
    schedule = repeat(home, workspace, first, look)

    assert await looks(home, engine, clock, times=3) == 0
    (inbox / "second.txt").write_text("two", "utf-8")
    assert await looks(home, engine, clock) == 1
    assert await looks(home, engine, clock) == 0
    assert watches.get(home, "local", schedule).looks == 5  # type: ignore[union-attr]


async def test_HT02_what_came_during_the_work_is_found_by_the_first_look(
    home: Home, workspace: Path, clock: Clock, inbox: Path
) -> None:
    def act(request: RunRequest) -> str:
        (inbox / "late.txt").write_text("came while it worked", "utf-8")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    first = once(home, workspace)
    await tick.tick(home, {"fake": Fake(act)})
    repeat(home, workspace, first)
    assert await looks(home, Fake(writes("done.txt")), clock) == 1


@pytest.mark.parametrize("reason", ["not done", "other look", "other folder", "nothing kept", "x"])
async def test_HT01_without_a_known_list_the_first_look_starts_the_work(
    home: Home, workspace: Path, clock: Clock, inbox: Path, tmp_path: Path, reason: str
) -> None:
    engine, folder, look = Fake(writes("done.txt")), workspace, INBOX
    first = once(home, workspace, None if reason == "nothing kept" else INBOX)
    if reason != "not done":
        await tick.tick(home, {"fake": engine})
    if reason == "other look":
        look = FilesLook(patterns=["inbox/*"])
    if reason == "other folder":
        folder = tmp_path / "other"
        folder.mkdir()
    repeated = repeat(home, folder, "nobody" if reason == "x" else first, look)
    assert watches.get(home, "local", repeated).started_at is None  # type: ignore[union-attr]
    if reason == "not done":
        tasks.cancel(home, "local", first)
    assert await looks(home, engine, clock) == 1


async def test_HT03_a_look_that_fails_before_the_work_stops_nothing_and_is_not_trusted(
    home: Home, workspace: Path, clock: Clock
) -> None:
    look = CommandLook(argv=["there-is-no-such-program"])
    engine = Fake(writes("done.txt"))
    first = once(home, workspace, look)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", first).status == "done"
    repeated = repeat(home, workspace, first, look)
    assert watches.get(home, "local", repeated).started_at is None  # type: ignore[union-attr]


async def test_the_day_without_a_start_counts_from_the_first_task(
    home: Home, workspace: Path, clock: Clock, inbox: Path
) -> None:
    engine = Fake(writes("done.txt"))
    first = once(home, workspace)
    await tick.tick(home, {"fake": engine})
    clock.move(hours=20)
    task_id = make(home, workspace, rule=EVERY_TEN)
    with home.db.tx() as tx:
        watches.put(tx, "local", task_id, INBOX, timedelta(days=1), first)
    assert await looks(home, engine, clock, times=22) == 0
    assert await looks(home, engine, clock, times=3) == 1


def test_a_look_at_the_checks_cannot_be_remembered(home: Home, workspace: Path) -> None:
    from theworker_harness.types import ChecksLook, Contract

    planned = watches.Planned(workspace, Contract(), repeats=False)
    with pytest.raises(Refused):
        watches.check(home, "local", planned, ChecksLook())
