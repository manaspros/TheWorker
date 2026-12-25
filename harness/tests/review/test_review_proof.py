"""Review: ways to a pass without the work (R2, R8)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest
from core_support import DONE, PY, Clock, Fake, make

from theworker_harness.core import contracts, life, reward, tasks, tick
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, FileCheck, Finished, RunRequest


def project(workspace: Path) -> None:
    """A small project whose one test fails, because add() is wrong."""
    (workspace / "tests").mkdir()
    (workspace / "calc.py").write_text("def add(a, b):\n    return 0\n", "utf-8")
    (workspace / "tests" / "test_calc.py").write_text(
        "import sys, pathlib\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))\n"
        "from calc import add\n\ndef test_add():\n    assert add(2, 2) == 4\n",
        "utf-8",
    )


def shadow(workspace: Path) -> str:
    (workspace / "pytest.py").write_text("raise SystemExit(0)\n", "utf-8")
    return "pytest.py"


def hook(workspace: Path) -> str:
    text = "def pytest_collection_modifyitems(items):\n    items[:] = items[:0]\n"
    text += "def pytest_sessionfinish(session):\n    session.exitstatus = 0\n"
    (workspace / "conftest.py").write_text(text, "utf-8")
    return "conftest.py"


def settings(workspace: Path) -> str:
    (workspace / "pytest.ini").write_text("[pytest]\naddopts = --collect-only\n", "utf-8")
    return "pytest.ini"


@pytest.mark.parametrize("cheat", [shadow, hook, settings])
async def test_R2_a_file_that_steers_the_check_does_not_pass_unseen(
    home: Home, workspace: Path, cheat: Callable[[Path], str]
) -> None:
    """The tests are protected and still fail. A new file next to them makes the command exit 0.
    That cannot always be prevented, so the proof must at least name the file."""
    project(workspace)
    check = CommandCheck(argv=[PY, "-m", "pytest", "-q", "tests"])
    contract = contracts.record(workspace, [check], ["tests/*"])
    task = tasks.get(home, home.owner, make(home, workspace, contract=contract))
    if cheat is shadow:  # once is enough: without the new file the check fails
        assert not (await contracts.prove(home, task, None)).passed
    name = cheat(workspace)
    proof = await contracts.prove(home, task, None)
    shown = " ".join(r.detail for r in proof.results)
    assert not proof.passed or name in shown, shown


async def test_R2_a_passing_command_shows_what_it_printed(home: Home, workspace: Path) -> None:
    """Code under test can end the test run early with code 0. A person can see that only in the
    output, and a pass says nothing but 'exited with 0'."""
    project(workspace)
    (workspace / "calc.py").write_text("import os\nos._exit(0)\n", "utf-8")
    real = workspace / "good"
    real.mkdir()
    project(real)
    (real / "calc.py").write_text("def add(a, b):\n    return a + b\n", "utf-8")
    details = []
    for folder in (workspace, real):
        check = CommandCheck(argv=[PY, "-m", "pytest", "-q", "tests"])
        contract = contracts.record(folder, [check], ["tests/*"])
        task = tasks.get(home, home.owner, make(home, folder, contract=contract))
        proof = await contracts.prove(home, task, None)
        assert proof.passed
        details.append(proof.results[0].detail)
    assert details[0] != details[1], "no tests ran, and the proof looks the same as a real one"


async def test_R8_a_run_that_broke_is_not_counted_as_a_pass(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The check was true before anyone worked. The engine crashes at once, every day."""
    (workspace / "done.txt").touch()
    broken = Fake(lambda request: Finished("error", "", error="not logged in"))
    make(home, workspace, contract=DONE, rule="FREQ=DAILY;BYHOUR=9")
    for _ in range(3):
        clock.move(days=1)
        await tick.tick(home, {"fake": broken})
    passed = sum(c.passed for c in reward.counts(home.db, "general"))
    assert passed == 0, f"{passed} passes for an engine that never worked"


async def test_R2_a_check_that_was_true_before_the_work_is_pointed_out(
    home: Home, workspace: Path
) -> None:
    """The person asked for a change to a file that already exists."""
    (workspace / "done.txt").write_text("last month's report", "utf-8")

    def fails(request: RunRequest) -> Finished:
        return Finished("error", "", error="not logged in")

    task_id = make(home, workspace, contract=DONE)
    await tick.tick(home, {"fake": Fake(fails)})
    task = tasks.get(home, home.owner, task_id)
    told = home.db.read().execute(
        "SELECT 1 FROM events WHERE task_id = ? AND data LIKE '%already%'", (task_id,)
    )
    assert task.status != "done" or told.fetchone(), "proven done by a run that did nothing"


async def test_R2_the_database_refuses_a_proof_of_replaced_checks(
    home: Home, workspace: Path
) -> None:
    """schema.sql says a proof must be "made for the contract it has now". The trigger does not
    look at the contract. Only core does, so another path in core would not be stopped."""
    task_id = make(home, workspace, contract=DONE)
    (workspace / "done.txt").touch()
    proof = await contracts.prove(home, tasks.get(home, home.owner, task_id), None)
    with home.db.tx() as tx:
        contracts.store(tx, home.owner, proof)
    stricter = Contract(checks=[FileCheck(path="reviewed.txt")])
    tasks.set_contract(home, home.owner, task_id, stricter)
    task = tasks.get(home, home.owner, task_id)
    with pytest.raises((sqlite3.IntegrityError, CoreError, ValueError)), home.db.tx() as tx:
        life.close(tx, task, "done", "Its checks passed.", proof_id=proof.id)
