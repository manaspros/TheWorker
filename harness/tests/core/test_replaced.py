"""The first runs of a job that replaced an agent schedule are compared with what that one left."""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from core_support import Clock, Fake, check_rules, make, python, writes

from theworker_harness.core import jobs, notices, replaced, schedules, tasks, tick
from theworker_harness.home import Home
from theworker_harness.store import events
from theworker_harness.types import Contract, FileCheck, RunRequest

pytest_plugins = ("core_fixtures",)

HOURLY = "FREQ=HOURLY;BYMINUTE=30"
SAME = "open('done.txt', 'w').write('x')"
OTHER = "open('done.txt', 'w').write('something else')"
NOTHING = "print('nothing')"


async def agent_schedule(home: Home, folder: Path, clock: Clock, **options: object) -> str:
    task_id = make(home, folder, rule="FREQ=DAILY;BYHOUR=9", **options)
    for _ in range(5):
        clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)
        await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    schedules.pause(home, "local", task_id)
    return task_id


def replacing(home: Home, folder: Path, agent: str, script: str) -> str:
    (folder / "job.py").write_text(script, "utf-8")
    contract = jobs.contract(folder, [[sys.executable, "job.py"]])
    task_id = jobs.create(
        home, "local", "Numbers", folder, contract, jobs.settings(1, tell="failure"), rule=HOURLY
    )
    replaced.note(home, task_id, agent)
    return task_id


async def hours(home: Home, clock: Clock, count: int) -> None:
    for _ in range(count):
        clock.move(hours=1)
        await tick.tick(home, {})


def compared(home: Home) -> list[str]:
    return [n.text for n in notices.recent(home, "local", 100) if "agent" in n.text]


def lines(home: Home, task_id: str) -> list[str]:
    return [e.text for e in reversed(schedules.history(home, "local", task_id)) if e.kind == "run"]


async def test_HP14_a_job_that_leaves_what_the_agent_left_is_said_to_match(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = await agent_schedule(home, workspace, clock)
    task_id = replacing(home, workspace, agent, SAME)
    await hours(home, clock, 2)
    assert compared(home) == [], "it takes three runs to say that they match"
    await hours(home, clock, 2)
    first, _second, third, fourth = lines(home, task_id)
    assert "Run 1 of 3" in first
    assert "the same files (done.txt)" in first
    assert "Run 3 of 3" in third
    assert "compared" not in fourth.lower()
    (notice,) = compared(home)
    assert "match" in notice
    assert "done.txt" in notice
    assert "in the files that the checks name" in notice


@pytest.mark.parametrize(
    ("script", "why"),
    [(OTHER, "done.txt has other content"), (NOTHING, "done.txt was not written")],
)
async def test_HP14_a_job_that_leaves_something_else_is_said_once_and_goes_on(
    home: Home, workspace: Path, clock: Clock, script: str, why: str
) -> None:
    agent = await agent_schedule(home, workspace, clock)
    task_id = replacing(home, workspace, agent, script)
    await hours(home, clock, 4)
    assert all(why in line for line in lines(home, task_id)[:3])
    (notice,) = compared(home)
    assert "differs" in notice
    assert why in notice
    assert schedules.get(home, "local", task_id).state == "on"
    assert len(tasks.list_(home, "local", parent_id=task_id)) == 4
    assert (workspace / "job.py").read_text("utf-8") == script


async def test_HP14_without_a_file_that_the_agent_wrote_it_cannot_be_compared(
    home: Home, workspace: Path, clock: Clock
) -> None:
    check_rules(home)
    checks = Contract(checks=[python("pass")])
    agent = await agent_schedule(home, workspace, clock, contract=checks)
    task_id = replacing(home, workspace, agent, SAME)
    await hours(home, clock, 1)
    assert "cannot be compared" in lines(home, task_id)[0]
    (notice,) = compared(home)
    assert "cannot be compared" in notice


async def test_HP14_a_file_changed_since_the_agents_last_run_cannot_be_compared(
    home: Home, workspace: Path, clock: Clock
) -> None:
    agent = await agent_schedule(
        home, workspace, clock, contract=Contract(checks=[FileCheck(path="done.txt")])
    )
    (workspace / "done.txt").write_text("edited by the person", "utf-8")
    task_id = replacing(home, workspace, agent, SAME)
    await hours(home, clock, 1)
    assert "cannot be compared" in lines(home, task_id)[0]
    assert "changed since" in lines(home, task_id)[0]


async def test_HP14_agent_runs_that_noted_no_state_of_their_files_cannot_be_compared(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As the runs from before this was noted. A file edited since must not count as a match."""
    really = events.emit

    def as_before(tx: Any, owner: str, kind: str, data: dict[str, Any], **ids: Any) -> None:
        really(tx, owner, kind, {k: v for k, v in data.items() if k != "seen"}, **ids)

    with monkeypatch.context() as old:
        old.setattr("theworker_harness.core.renewed.emit", as_before)
        agent = await agent_schedule(home, workspace, clock)
    (workspace / "done.txt").write_text("edited by the person", "utf-8")
    script = "open('done.txt', 'w').write('edited by the person')"
    task_id = replacing(home, workspace, agent, script)
    await hours(home, clock, 1)
    assert "cannot be compared" in lines(home, task_id)[0]


async def test_HP14_a_second_try_that_writes_again_is_what_the_agent_left(
    home: Home, workspace: Path, clock: Clock
) -> None:
    contract = Contract(checks=[FileCheck(path="done.txt", contains="good")])
    agent = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", contract=contract)
    tries: list[int] = []

    def act(request: RunRequest) -> str:
        tries.append(1)
        (request.cwd / "done.txt").write_text("bad thing" if len(tries) % 2 else "good", "utf-8")
        return "done"

    engine = Fake(act)
    for _ in range(3):
        clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)
        await tick.tick(home, {"fake": engine})
        clock.move(hours=1)
        await tick.tick(home, {"fake": engine})
    schedules.pause(home, "local", agent)
    task_id = replacing(home, workspace, agent, "open('done.txt', 'w').write('good')")
    await hours(home, clock, 1)
    assert "the same files" in lines(home, task_id)[0]
