"""Helpers shared by the engine tests."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path

from theworker_harness.home import Home
from theworker_harness.store.db import canonical, new_id, now
from theworker_harness.types import Contract, EngineEvent, Finished, Limits

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures"
MCP_LAUNCH = (sys.executable, str(HERE / "mcp_launch.py"))


def start_task_run(home: Home, workspace: Path) -> str:
    """A task and its run as `tick` leaves them while the engine works. Returns the run id."""
    task, run, at = new_id("task"), new_id("run"), now()
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO tasks(id, owner, title, goal, workspace, contract, limits, status,"
            " lease_owner, lease_until, fence, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,'running','test','2999-01-01T00:00:00Z',1,?,?)",
            (
                task,
                home.owner,
                "t",
                "g",
                str(workspace),
                canonical(Contract().model_dump(mode="json")),
                canonical(Limits().model_dump(mode="json")),
                at,
                at,
            ),
        )
        tx.execute(
            "INSERT INTO runs(id, task_id, fence, engine, status, started_at)"
            " VALUES (?,?,1,'test','running',?)",
            (run, task, at),
        )
    return run


def end_run(home: Home, run_id: str, status: str = "ok") -> None:
    with home.db.tx() as tx:
        tx.execute("UPDATE runs SET status = ?, ended_at = ? WHERE id = ?", (status, now(), run_id))


async def collect(events: AsyncIterator[EngineEvent]) -> list[EngineEvent]:
    return [event async for event in events]


def finish_of(events: list[EngineEvent]) -> Finished:
    """The one finish of a run, which must be the last event."""
    assert [isinstance(e, Finished) for e in events].count(True) == 1, events
    last = events[-1]
    assert isinstance(last, Finished), events
    return last


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return bool(kernel.WaitForSingleObject(handle, 0) == 0x102)  # still running
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return (
        Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z" if Path("/proc").is_dir() else True
    )
