"""The checks run before a timed or a retry wake starts an engine (docs/ALWAYS-ON.md, section 2)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from core_support import Clock, Fake, check_rules, due, make, python, writes

from theworker_harness.core import contracts, reward, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import (
    Contract,
    FileCheck,
    Finished,
    PersonCheck,
    RunRequest,
    Usage,
)

pytest_plugins = ("core_fixtures",)
BOTH = Contract(checks=[FileCheck(path="done.txt"), PersonCheck(question="Good?")])


@pytest.mark.parametrize("wait", ["retry", "NEXT: 2 h waiting for the build", "ASK: Which colour?"])
async def test_HT04_checks_that_now_pass_finish_a_waiting_task_without_an_engine(
    home: Home, workspace: Path, clock: Clock, wait: str
) -> None:
    task_id = make(home, workspace)
    engine = Fake(lambda request: wait)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).open
    (workspace / "done.txt").touch()  # somebody else did it
    clock.now = due(home, task_id)
    assert await tick.tick(home, {"fake": engine}) == [task_id]
    task = tasks.get(home, "local", task_id)
    assert (task.status, len(engine.requests), task.attempts) == ("done", 1, 1)
    check_rules(home)


async def test_HT04_checks_that_always_passed_do_not_finish_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "done.txt").touch()
    task_id = make(home, workspace)  # such as a refactor
    answers = ["NEXT: 2 h waiting for a review", "done"]
    engine = Fake(lambda request: answers.pop(0))
    await tick.tick(home, {"fake": engine})
    clock.move(hours=2)
    await tick.tick(home, {"fake": engine})
    assert (tasks.get(home, "local", task_id).status, len(engine.requests)) == ("done", 2)


async def test_HT04_checks_that_fail_start_the_engine_at_once_with_fresh_results(
    home: Home, workspace: Path, clock: Clock
) -> None:
    code = "import sys; sys.exit(open('state').read())"
    task_id = make(home, workspace, contract=Contract(checks=[python(code)]))
    (workspace / "state").write_text("old trouble", "utf-8")
    engine = Fake(lambda request: "NEXT: 2 h waiting for the build")
    await tick.tick(home, {"fake": engine})
    (workspace / "state").write_text("new trouble", "utf-8")
    clock.move(hours=2)
    assert await tick.tick(home, {"fake": engine}) == [task_id]
    prompt = engine.requests[1].prompt
    assert ("new trouble" in prompt, "old trouble" in prompt) == (True, False)
    assert "waiting for the build" in prompt
    runs = tasks.runs(home, "local", task_id)
    assert (tasks.get(home, "local", task_id).attempts, len(runs)) == (2, 2)
    # Two runs, two failures, though the checks ran three times. The first try counts.
    assert home.db.read().execute("SELECT count(*) FROM rewards").fetchone()[0] == 2
    (count,) = reward.counts(home.db, "general")
    assert (count.passed, count.failed) == (0, 1)
    check_rules(home)


async def test_HT04_a_wait_for_the_person_stays_one_when_the_checks_do_not_pass(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    engine = Fake(lambda request: "ASK: Which colour?")
    await tick.tick(home, {"fake": engine})
    for _ in range(3):
        clock.now = due(home, task_id)
        await tick.tick(home, {"fake": engine})
        task = tasks.get(home, "local", task_id)
        assert (task.waiting_kind, task.waiting_on) == ("person", "Which colour?")
    assert len(engine.requests) == 1


async def test_HT04_what_only_a_person_can_decide_still_waits_for_them(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, contract=BOTH)
    engine = Fake(writes("done.txt"))
    await tick.tick(home, {"fake": engine})
    clock.now = due(home, task_id)
    await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", task_id)
    assert (task.waiting_kind, task.waiting_on, len(engine.requests)) == ("person", "Good?", 1)


@pytest.mark.parametrize("end", ["dies", "is stopped", "breaks"])
async def test_HT04_a_harness_that_ends_during_the_checks_keeps_the_wait(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch, end: str
) -> None:
    """Without this, a wait for the person would become a retry, which starts an engine."""
    task_id = make(home, workspace)
    engine = Fake(lambda request: "ASK: Which colour?")
    await tick.tick(home, {"fake": engine})
    clock.now = due(home, task_id)
    if end == "dies":
        claim = tick.claim_next(home, {"fake": engine.probe()}, "dies", set())
        assert claim is not None
        assert claim.before is not None
        clock.move(seconds=tick.LEASE_S + 1)
        tick.recover(home)
    else:
        begun = asyncio.Event()

        async def prove(*_: object) -> None:
            begun.set()
            if end == "breaks":
                raise RuntimeError("no luck")
            await asyncio.sleep(60)

        with monkeypatch.context() as patch:
            patch.setattr(contracts, "prove", prove)
            job = asyncio.create_task(tick.tick(home, {"fake": engine}))
            await asyncio.wait_for(begun.wait(), 10)
            if end == "is stopped":
                job.cancel()
            await asyncio.gather(job, return_exceptions=True)
    task = tasks.get(home, "local", task_id)
    assert (task.waiting_kind, task.waiting_on) == ("person", "Which colour?")
    clock.now = max(clock.now, due(home, task_id))
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).waiting_kind == "person"
    assert len(engine.requests) == 1
    check_rules(home)


async def test_HT04_an_answer_while_the_checks_run_is_not_lost(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id = make(home, workspace)
    answers = ["ASK: Which colour?", "ok"]
    engine = Fake(lambda request: answers.pop(0))
    await tick.tick(home, {"fake": engine})
    clock.now = due(home, task_id)
    prove = contracts.prove

    async def slow(*args: object) -> contracts.Proof:
        monkeypatch.setattr(contracts, "prove", prove)
        tasks.answer(home, "local", task_id, "Blue.")
        return await prove(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(contracts, "prove", slow)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 2
    assert "Blue." in engine.requests[1].prompt


async def test_HT05_an_engine_that_is_down_is_not_blamed_for_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, engine="fake")
    down = Finished("error", "", Usage(), 0, stopped="down")
    answers: list[Finished | str] = [down, down, "nothing yet"]

    def act(request: RunRequest) -> Finished | str:
        return answers.pop(0)

    for _ in range(3):
        await tick.tick(home, {"fake": Fake(act)})
        clock.now = due(home, task_id)
    (count,) = reward.counts(home.db, "general")
    assert (count.passed, count.failed) == (0, 1)
