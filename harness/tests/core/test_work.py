"""Pausing, stopping and going on with all work, looking for engines, and what keeps a computer
awake."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, Fake, make, writes

from theworker_harness.core import chat, links, pauses, tasks, tick, watches, work
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import FilesLook, Finished, Usage

pytest_plugins = ("core_fixtures",)
ME = "local"


async def until(check: Callable[[], object], seconds: float = 15) -> None:
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.02)


def folder(workspace: Path, name: str) -> Path:
    made = workspace / name
    made.mkdir()
    return made


def status(home: Home, task_id: str) -> str:
    return tasks.get(home, ME, task_id).status


class Server:
    """`tick.serve` with one fake engine, as `worker up` runs it."""

    def __init__(self, home: Home, engine: Fake) -> None:
        self.end = asyncio.Event()
        self.job = asyncio.create_task(tick.serve(home, {"fake": engine}, self.end))

    async def __aenter__(self) -> Server:
        return self

    async def __aexit__(self, *_: object) -> None:
        self.end.set()
        await self.job


async def test_a_pause_finishes_what_runs_and_starts_nothing_new(
    home: Home, workspace: Path
) -> None:
    engine = Fake(writes("done.txt"), pause=1.5)
    first = make(home, folder(workspace, "a"))
    async with Server(home, engine):
        await until(lambda: engine.requests)
        work.pause(home, ME)
        later = make(home, folder(workspace, "b"))
        assert work.status(home).running == 1
        await until(lambda: status(home, first) == "done")
        await asyncio.sleep(2.5)  # longer than it takes to look for new work twice
        assert (len(engine.requests), status(home, later)) == (1, "waiting_wake")
        assert work.status(home).running == 0

        work.go_on(home, ME)
        await until(lambda: status(home, later) == "done")
    assert work.status(home).state == "on"


async def test_a_paused_server_makes_no_looks_calls_or_late_answers(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schedule = make(home, folder(workspace, "a"), rule="FREQ=MINUTELY")
    watches.set_watch(home, ME, schedule, FilesLook(patterns=["*"]))
    tasks.wake_now(home, ME, schedule)
    chat_id = chat.create_chat(home, ME, workspace, engine="fake")
    down = Finished("error", "", Usage(), 0, error="No.", stopped="down")
    async for _ in chat.send(home, {"fake": Fake(lambda _: down)}, ME, chat_id, "Hello"):
        pass
    pauses.try_now(home, ME, "fake")
    begun: list[str] = []

    async def noted(*_: object) -> None:
        begun.append("call")

    monkeypatch.setattr(links, "step", noted)
    monkeypatch.setattr(links, "programs_go_on", noted)
    work.pause(home, ME)
    engine = Fake()
    async with Server(home, engine):
        await asyncio.sleep(2.5)
        assert (begun, engine.requests) == ([], [])
        found = watches.get(home, ME, schedule)
        assert found is not None
        assert found.looks == 0

        # What the person writes now is answered, with what waited.
        async for _ in chat.send(home, {"fake": engine}, ME, chat_id, "Still there?"):
            pass
        assert len(engine.requests) == 1
        assert chat.waiting(home, ME, chat_id) is None
        work.go_on(home, ME)
        await until(lambda: begun and len(engine.requests) == 2)


async def test_a_pause_is_kept_over_a_restart(home: Home, workspace: Path, clock: Clock) -> None:
    work.pause(home, ME)
    clock.move(hours=3)
    again = Home.open(home.path)
    found = work.status(again)
    assert (found.state, found.since) == ("paused", clock.now - timedelta(hours=3))
    task_id = make(again, workspace)
    with pytest.raises(Refused, match="worker resume"):
        await tick.tick(again, {"fake": Fake(writes("done.txt"))})
    assert status(again, task_id) == "waiting_wake"
    work.pause(again, ME)
    assert work.status(again).since == found.since, "a second time changes nothing"


async def test_a_stop_ends_the_runs_and_costs_no_attempt(home: Home, workspace: Path) -> None:
    engine = Fake(writes("done.txt"), pause=60)
    task_id = make(home, workspace)
    server = Server(home, engine)
    await until(lambda: engine.requests)
    work.stop(home, ME)
    async with asyncio.timeout(10):
        await server.job
    assert engine.closed == 1
    assert work.status(home).running == 0
    found = tasks.get(home, ME, task_id)
    assert (found.status, found.attempts) == ("waiting_wake", 0)
    with pytest.raises(Refused, match="stopped"):
        await tick.tick(home, {"fake": Fake()})

    work.go_on(home, ME)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert status(home, task_id) == "done"


async def test_a_pause_while_the_checks_run_first_starts_no_engine_after_them(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = Fake(lambda _: "not yet")
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": engine})
    clock.move(hours=1)
    real = tick._prove_and_land

    async def slow(*given: object) -> object:
        found = await real(*given)  # type: ignore[arg-type]
        work.pause(home, ME)
        return found

    monkeypatch.setattr(tick, "_prove_and_land", slow)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 1
    assert status(home, task_id) == "waiting_wake"


async def test_looking_for_engines_starts_what_waited_for_one(home: Home, workspace: Path) -> None:
    engine = Fake(writes("done.txt"), available=False)
    task_id = make(home, folder(workspace, "a"), engine="fake")
    other = make(home, folder(workspace, "b"), needs=[make(home, workspace, engine="none")])
    async with Server(home, engine):
        await until(lambda: tasks.get(home, ME, task_id).waiting_kind == "event")
        await until(lambda: tasks.get(home, ME, other).waiting_kind == "event")
        due = tasks.get(home, ME, other).wake
        engine.available = True
        work.look_for_engines(home, ME)
        await until(lambda: status(home, task_id) == "done")
        assert tasks.get(home, ME, other).wake == due, "it waits for a task and not for an engine"


async def test_looking_for_engines_tries_a_refused_sign_in_again_and_no_outage(
    home: Home, workspace: Path, clock: Clock
) -> None:
    for why, tried in (("key", True), ("limited", False)):
        refusal = Finished("error", "", Usage(), 0, error="No.", stopped=why)  # type: ignore[arg-type]
        engine = Fake(lambda _, r=refusal: r)  # type: ignore[misc]
        task_id = make(home, folder(workspace, why), engine="fake")
        await tick.tick(home, {"fake": engine})
        work.look_for_engines(home, ME)
        assert (pauses.holds(home.db.read(), "fake") is None) == tried
        clock.move(days=1)
        await tick.tick(home, {"fake": Fake(writes("done.txt"))})
        assert status(home, task_id) == "done"


def test_only_the_person_at_this_computer_decides(home: Home) -> None:
    for act in (work.pause, work.go_on, work.stop, work.look_for_engines):
        with pytest.raises(Refused):
            act(home, "somebody")
    with pytest.raises(Refused):
        work.stay_awake(home, "somebody", True)
    assert work.state(home) == "on"


async def test_what_comes_next_leaves_out_what_waits_for_a_person(
    home: Home, workspace: Path, clock: Clock
) -> None:
    assert work.status(home).next_due is None

    def asks(request: object) -> str:
        tasks.ask_person(home, request.task_id, "Which one?")  # type: ignore[attr-defined]
        return ""

    make(home, folder(workspace, "a"))
    await tick.tick(home, {"fake": Fake(asks)})
    assert work.status(home).next_due is None
    at = clock.now + timedelta(hours=5)
    task_id = make(home, folder(workspace, "b"), start_at=at)
    assert work.status(home).next_due == at
    watches.set_watch(home, ME, task_id, FilesLook(patterns=["*"]), every=timedelta(minutes=30))
    assert work.status(home).next_due == clock.now + timedelta(minutes=30)


async def test_awake_only_when_it_is_on_and_something_runs_or_is_due_soon(
    home: Home, workspace: Path, clock: Clock
) -> None:
    make(home, workspace, start_at=clock.now + timedelta(minutes=20))
    clock.move(minutes=10)
    assert not work.needs_awake(home), "off until the person switches it on"
    work.stay_awake(home, ME, True)
    assert work.needs_awake(home)
    clock.move(minutes=-10)
    assert not work.needs_awake(home), "20 minutes is not soon"
    clock.move(minutes=10)
    work.pause(home, ME)
    assert not work.needs_awake(home), "nothing will start"
    work.go_on(home, ME)

    seen: list[bool] = []

    def looks(_: object) -> None:
        work.pause(home, ME)
        seen.append(work.needs_awake(home))

    clock.move(minutes=10)
    await tick.tick(home, {"fake": Fake(looks)})
    assert seen == [True], "a run that a pause lets finish still needs the computer"
    assert not work.needs_awake(home)
