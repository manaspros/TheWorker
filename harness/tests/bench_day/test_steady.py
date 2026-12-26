"""TheWorker itself does not grow: a short run of the measurement, and the stored long one."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from bench import steady
from theworker_harness.engines.process import ChildProcess, clean_env

STORED = Path(steady.__file__).parent / "results" / "steady.json"


async def test_HF11_many_runs_leave_no_program(tmp_path: Path) -> None:
    found = await steady.measure(tmp_path, 24, quiet=True)
    assert found.runs == 24
    assert found.ended == {"ok": 18, "error": 6}
    assert found.children_left == 0


async def test_HF11_a_program_leaves_no_handle(tmp_path: Path) -> None:
    async def one() -> None:
        argv = [sys.executable, "-I", "-S", "-c", "print('x' * 1000)"]
        async with await ChildProcess.start(
            argv, cwd=tmp_path, env=clean_env(), timeout_s=60
        ) as child:
            assert [len(line.text) async for line in child.lines()] == [1000]
            assert await child.wait() == 0

    for _ in range(2):  # what is opened once and kept
        await asyncio.gather(*(one() for _ in range(4)))
    before = steady.handles()
    for _ in range(5):
        await asyncio.gather(*(one() for _ in range(4)))
    assert steady.handles() < before + 20  # one for each program


def test_HF11_the_stored_measurement_holds() -> None:
    """1,000 runs take too long for each test run. `uv run python -m bench.steady` makes it anew."""
    found = json.loads(STORED.read_text("utf-8"))
    assert found["runs"] == 1000
    assert found["late_mb"] <= found["early_mb"] * (1 + steady.ALLOWED)
    assert found["children_left"] == 0
    assert found["holds"] is True
