"""`try_checks`: an engine sees how its checks stand, and that decides nothing."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from core_support import DONE, PERSON, Clock, Fake, check_rules, make, python

from theworker_harness.core import contracts, tasks, tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.home import Home
from theworker_harness.toolbox import MAX_TRIALS, task_tools
from theworker_harness.types import (
    Capabilities,
    Contract,
    EngineEvent,
    FileCheck,
    Finished,
    Limits,
    PersonCheck,
    RunRequest,
    Started,
    ToolContext,
    ToolError,
)

pytest_plugins = ("core_fixtures",)

Try = Callable[[], Awaitable[str]]


@dataclass
class Trier:
    """An engine with the harness's tools. `work` gets the request and a way to try the checks."""

    home: Home
    work: Callable[[RunRequest, Try], Awaitable[None]]
    name: str = "fake"
    requests: list[RunRequest] = field(default_factory=list)

    def probe(self) -> Capabilities:
        return Capabilities(self.name, True, tools=True)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        yield Started("s")
        tools = {t.name: t for t in task_tools(self.home, EngineControls(self.home))}
        row = self.home.db.read().execute(
            "SELECT task_id FROM runs WHERE id = ?", (request.run_id,)
        )
        context = ToolContext(
            request.run_id, "local", request.cwd, request.access, task_id=row.fetchone()["task_id"]
        )

        async def attempt() -> str:
            return await asyncio.to_thread(tools["try_checks"].handler, context, {})

        await self.work(request, attempt)
        yield Finished("ok", "I am done.", cost_microusd=1)


async def test_HD01_a_passing_trial_and_then_a_breaking_edit_is_not_done(
    home: Home, workspace: Path
) -> None:
    said = []

    async def work(request: RunRequest, attempt: Try) -> None:
        (request.cwd / "done.txt").touch()
        said.append(await attempt())
        (request.cwd / "done.txt").unlink()

    task_id = make(home, workspace)
    engine = Trier(home, work)
    await tick.tick(home, {"fake": engine})
    assert "Before you stop, call try_checks." in engine.requests[0].system
    assert "[file: pass] done.txt exists." in said[0]
    assert "This is a trial. The harness checks again when you stop." in said[0]
    assert tasks.get(home, "local", task_id).status == "waiting_wake"
    assert [p.passed for p in tasks.proofs(home, "local", task_id)] == [False]
    check_rules(home)


async def test_HD01_a_failing_trial_can_be_repaired_in_the_same_run(
    home: Home, workspace: Path
) -> None:
    said = []

    async def work(request: RunRequest, attempt: Try) -> None:
        said.append(await attempt())
        (request.cwd / "ok").touch()
        said.append(await attempt())

    code = "import pathlib,sys; print('no ok yet'); sys.exit(not pathlib.Path('ok').exists())"
    task_id = make(home, workspace, contract=Contract(checks=[python(code)]))
    await tick.tick(home, {"fake": Trier(home, work)})
    assert "[command: fail]" in said[0]
    assert "no ok yet" in said[0]
    assert "[command: pass]" in said[1]
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.attempts) == ("done", 1)


async def test_HD01_a_trial_stores_nothing_and_there_are_only_so_many(
    home: Home, workspace: Path
) -> None:
    def stored() -> list[str]:
        # The mailbox row is all a trial may touch.
        return [x for x in home.db.read().iterdump() if "'trial." not in x]

    said: list[str] = []

    async def work(request: RunRequest, attempt: Try) -> None:
        await asyncio.sleep(0.8)  # let the harness store what the engine said until now
        before = stored()
        for _ in range(MAX_TRIALS):
            said.append(await attempt())
        with pytest.raises(ToolError, match="are used"):
            await attempt()
        assert stored() == before
        said.append("checked")

    contract = Contract(checks=[*DONE.checks, PersonCheck(question="Is it nice?")])
    (workspace / "done.txt").touch()
    make(home, workspace, contract=contract)
    await tick.tick(home, {"fake": Trier(home, work)})
    assert said.pop() == "checked"
    assert len(said) == MAX_TRIALS
    assert all("[person: the person decides] Is it nice?" in text for text in said)
    assert not [x for x in home.db.read().iterdump() if "'trial." in x]


async def test_HA02_a_trial_does_not_tell_what_the_person_said(home: Home, workspace: Path) -> None:
    task_id = make(home, workspace, contract=PERSON)
    await tick.tick(home, {"fake": Fake()})
    run_id = tasks.last_run(home.db.read(), task_id)
    task = tasks.get(home, "local", task_id)
    tasks.confirm_done(home, "local", task_id, yes=True)
    # The same work, for which the yes counts in a proof.
    assert (await contracts.prove(home, task, run_id)).passed
    assert [r.status for r in await contracts.trial(home, task)] == ["needs_person"]


async def test_HD03_a_trial_sees_changed_protected_files_and_runs_nothing(
    home: Home, workspace: Path
) -> None:
    (workspace / "check.py").write_text("raise SystemExit(1)", "utf-8")
    check = python("open('ran','a').write('x'); import runpy; runpy.run_path('check.py')")
    contract = contracts.record(workspace, [check], ["check.py"])
    said: list[str] = []

    async def work(request: RunRequest, attempt: Try) -> None:
        (request.cwd / "check.py").write_text("", "utf-8")
        said.append(await attempt())
        said.append((request.cwd / "ran").read_text("utf-8"))  # an assert would only end the run

    task_id = make(home, workspace, contract=contract)
    await tick.tick(home, {"fake": Trier(home, work)})
    assert "[protected: tampered]" in said[0]
    assert "check.py" in said[0]
    assert said[1] == "x"  # from the look before the run
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert task.contract == contract


async def test_HA02_a_trial_runs_only_the_contract_the_person_set_last(
    home: Home, workspace: Path
) -> None:
    said: list[str] = []

    async def work(request: RunRequest, attempt: Try) -> None:
        await asyncio.sleep(0.5)  # the harness is ready for a trial by now
        tasks.set_contract(home, "local", task_id, Contract(checks=[FileCheck(path="new.txt")]))
        said.append(await attempt())

    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Trier(home, work)})
    assert "new.txt" in said[0]
    assert "done.txt" not in said[0]


def test_HA02_nobody_can_try_checks_outside_a_run_the_harness_holds(
    home: Home, workspace: Path
) -> None:
    task_id = make(home, workspace)
    controls = EngineControls(home)
    context = ToolContext("run_x", "local", workspace, "read_only", task_id=task_id)
    with pytest.raises(ToolError):
        controls.try_checks(context)
    claim = tick.claim_next(home, {"fake": Fake().probe()}, "w", set())
    assert claim is not None
    assert claim.run_id is not None
    with pytest.raises(ToolError, match="cannot be tried here"):
        controls.try_checks(replace(context, run_id=claim.run_id))
    with pytest.raises(ToolError, match="chat"):
        controls.try_checks(replace(context, task_id=None))


# --- Stopping, in the built-in loop and through `worker mcp` --------------------------------------


# --- Limits ---------------------------------------------------------------------------------------


async def test_HL04_raising_the_parents_limit_wakes_the_subtasks_it_stopped(
    home: Home, workspace: Path, clock: Clock
) -> None:
    parent = make(home, workspace, limits=Limits(max_tokens=200), access="read_only")
    middle = make(home, workspace, parent_id=parent, contract=PERSON, access="read_only")
    low = make(home, workspace, parent_id=middle, access="read_only")
    own = make(home, workspace, parent_id=parent, limits=Limits(max_tokens=50), access="read_only")
    other = make(home, workspace, limits=Limits(max_tokens=50), access="read_only")
    engine = Fake()
    for _ in range(6):
        await tick.tick(home, {"fake": engine})
        clock.move(minutes=10)

    def waits(task_id: str) -> str | None:
        return tasks.get(home, "local", task_id).waiting_kind

    assert (waits(low), waits(own), waits(other)) == ("budget", "budget", "budget")
    tasks.raise_limits(home, "local", parent, max_tokens=None)
    assert (waits(low), waits(own), waits(other)) == (None, None, "budget")
    before = len(engine.requests)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) > before
    # A limit of its own still holds.
    assert waits(own) == "budget"
    check_rules(home)
