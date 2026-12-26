"""Real worker processes, killed at each stage of a run."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from core_support import Fake, check_rules, due, make, writes

from theworker_harness.core import clock, reward, tasks, tick
from theworker_harness.home import Home


async def taken_at_once(home: Home, engine: Fake) -> list[str]:
    """The end of a process takes some milliseconds, also after `kill` has returned."""
    end = time.monotonic() + 5
    while not (ran := await tick.tick(home, {"fake": engine})):
        assert time.monotonic() < end, "the lease of a dead worker was waited for"
    return ran


@contextmanager
def worker(home: Home, stage: str) -> Iterator[subprocess.Popen[str]]:
    process = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("crash_worker.py")), str(home.path), stage],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        yield process
    finally:
        process.kill()
        process.communicate()


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize(
    "stage", ["claimed", "running", "engine ended", "proven", "half stored", "stored"]
)
async def test_HL02_a_worker_killed_at_any_stage(
    home: Home, workspace: Path, stage: str, known: bool
) -> None:
    """`known`: the name of the worker proves on Windows that it is dead. Everywhere else, and in
    each case that is not clear, nobody takes the task before the lease has run out."""
    task_id = make(home, workspace)
    engine = Fake(writes("done.txt"))
    with worker(home, stage) as process:
        assert process.stdout is not None
        assert process.stdout.readline() == "reached\n"
        if stage != "half stored":  # there the dead-to-be worker still holds the write lock
            assert await tick.tick(home, {"fake": engine}) == []
    before = tasks.get(home, "local", task_id)
    assert before.status == ("done" if stage == "stored" else "running")
    if not known:
        with home.db.tx() as tx:
            tx.execute("UPDATE tasks SET lease_owner = '123-0a1b2c3d' WHERE status = 'running'")
    if known and sys.platform == "win32" and stage != "stored":
        ran = await taken_at_once(home, engine)
    else:
        assert await tick.tick(home, {"fake": engine}) == []
        assert engine.requests == []
        with clock.use(lambda: datetime.now(UTC) + timedelta(seconds=tick.LEASE_S + 1)):
            ran = await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", task_id)
    assert task.status == "done"
    statuses = [r.status for r in tasks.runs(home, "local", task_id)]
    if stage == "stored":
        assert (ran, statuses) == ([], ["ok"])
    elif stage in ("claimed", "running"):
        assert (ran, statuses) == ([task_id], ["lost", "ok"])
        assert task.fence == before.fence + 1
        # The checks ran first and did not pass. That does not count against the engine.
        assert [p.passed for p in tasks.proofs(home, "local", task_id)] == [False, True]
    else:
        # The work was there, so the checks were enough. Nobody earned the pass.
        assert (ran, statuses) == ([task_id], ["lost"])
        assert [p.passed for p in tasks.proofs(home, "local", task_id)] == [True]
    counts = [(c.passed, c.failed) for c in reward.counts(home.db, "general")]
    assert counts == ([(1, 0)] if statuses[-1] == "ok" else [])
    check_rules(home)


async def test_HL02_a_worker_killed_while_the_checks_run_first_costs_no_wait_once(
    home: Home, workspace: Path
) -> None:
    """If it happens again, the check itself may be what ends the worker, so then it waits."""
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake()})
    tasks.wake_now(home, "local", task_id)
    with home.db.tx() as tx:
        tx.execute("UPDATE wakes SET kind = 'retry' WHERE status = 'pending'")
    waits = []
    for _ in range(2):
        claim = tick.claim_next(home, {"fake": Fake().probe()}, "dead", set())
        assert claim is not None
        assert claim.before is not None, "only the checks run"
        with home.db.tx() as tx:
            tx.execute("UPDATE tasks SET lease_until = '2000-01-01T00:00:00.000000Z'")
        tick.recover(home)
        waits.append(due(home, task_id) - datetime.now(UTC))
    assert waits[0] <= timedelta(0)
    assert waits[1] > timedelta(minutes=4)
    check_rules(home)


def test_HL02_processes_side_by_side_never_share_a_task(home: Home, tmp_path: Path) -> None:
    folders = [tmp_path / f"w{n}" for n in range(12)]
    for folder in folders:
        folder.mkdir()
        make(home, folder)
    with (
        worker(home, "together") as a,
        worker(home, "together") as b,
        worker(home, "together") as c,
    ):
        for process in (a, b, c):
            assert process.stdout is not None
            assert process.stdout.readline() == "ready\n"
        for process in (a, b, c):
            assert process.stdin is not None
            process.stdin.write("\n")
            process.stdin.flush()
        assert [p.wait(60) for p in (a, b, c)] == [0, 0, 0]
    assert [(f / "starts").read_text() for f in folders] == ["x"] * 12
    assert not any((f / "alone").exists() for f in folders)
    found = tasks.list_(home, "local")
    assert [t.status for t in found] == ["done"] * 12
    assert [t.fence for t in found] == [1] * 12
    owners = home.db.read().execute("SELECT count(*) FROM runs")
    assert owners.fetchone()[0] == 12
    check_rules(home)


async def test_HL02_a_worker_that_lives_keeps_its_task_until_the_lease_ends(
    home: Home, workspace: Path
) -> None:
    """It hangs, so it does not renew. Its process is there, and could go on at any moment."""
    task_id = make(home, workspace)
    engine = Fake(writes("done.txt"))
    with worker(home, "running") as process:
        assert process.stdout is not None
        assert process.stdout.readline() == "reached\n"
        for _ in range(3):
            assert await tick.tick(home, {"fake": engine}) == []
        assert tasks.get(home, "local", task_id).status == "running"
        assert engine.requests == []


def test_HL02_no_task_runs_twice_while_workers_are_killed(home: Home, tmp_path: Path) -> None:
    """Three workers at a time take tasks, and each time the oldest is killed in its work. Each
    run holds a port of its task for as long as its process lives, so two at once are noticed."""
    folders = [tmp_path / f"w{n}" for n in range(8)]
    for folder in folders:
        folder.mkdir()
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            (folder / "port").write_text(str(free.getsockname()[1]))
        make(home, folder)
    kills = 4 if sys.platform == "win32" else 0  # elsewhere each one costs a whole lease
    running: list[subprocess.Popen[bytes]] = []

    def begin() -> None:
        script = Path(__file__).with_name("crash_worker.py")
        running.append(subprocess.Popen([sys.executable, str(script), str(home.path), "serving"]))

    def starts() -> int:
        return sum(len(f.read_text()) for f in tmp_path.glob("w*/starts"))

    def until(check: Callable[[], bool]) -> None:
        end = time.monotonic() + 60
        while not check():
            assert time.monotonic() < end, "a task waited for a lease"
            for task in tasks.list_(home, "local"):
                # Killed twice in a row, it waits 5 minutes on purpose. That is no lease.
                if task.wake and task.wake.due_at > datetime.now(UTC) + timedelta(minutes=1):
                    tasks.wake_now(home, "local", task.id)
            time.sleep(0.02)

    try:
        for _ in range(3):
            begin()
        for _ in range(kills):
            before = starts()
            until(lambda before=before: starts() > before)  # type: ignore[misc]
            running.pop(0).kill()
            begin()
        until(lambda: all((folder / "done.txt").exists() for folder in folders))
        until(lambda: all(t.status == "done" for t in tasks.list_(home, "local")))
    finally:
        for one in running:
            one.kill()
            one.wait()
    assert not list(tmp_path.glob("w*/twice"))
    found = [
        [r.status for r in tasks.runs(home, "local", t.id)] for t in tasks.list_(home, "local")
    ]
    assert all(set(one) <= {"ok", "lost"} and one.count("ok") <= 1 for one in found), found
    if kills:
        assert any("lost" in one for one in found), "nobody was killed in its work"
    check_rules(home)
