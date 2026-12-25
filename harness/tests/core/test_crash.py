"""Real worker processes, killed at each stage of a run."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from core_support import Fake, check_rules, make, writes

from theworker_harness.core import clock, reward, tasks, tick
from theworker_harness.home import Home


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


@pytest.mark.parametrize(
    "stage", ["claimed", "running", "engine ended", "proven", "half stored", "stored"]
)
async def test_HL02_a_worker_killed_at_any_stage(home: Home, workspace: Path, stage: str) -> None:
    task_id = make(home, workspace)
    engine = Fake(writes("done.txt"))
    with worker(home, stage) as process:
        assert process.stdout is not None
        assert process.stdout.readline() == "reached\n"
        if stage != "half stored":  # there the dead-to-be worker still holds the write lock
            assert await tick.tick(home, {"fake": engine}) == []
    before = tasks.get(home, "local", task_id)
    assert before.status == ("done" if stage == "stored" else "running")
    # Its lease has not run out, so nobody takes the task yet.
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
