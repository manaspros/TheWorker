"""TheWorker itself does not grow: a short run of the measurement, and the stored long one."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from bench import steady
from theworker_harness.engines.process import ChildProcess, clean_env

STORED = Path(steady.__file__).parent / "results" / "steady.json"


async def test_HF11_many_runs_leave_no_program(tmp_path: Path) -> None:
    found = await steady.measure(tmp_path, 24, quiet=True)
    assert found.runs == 24
    assert found.ended == {"ok": 18, "error": 6}
    assert found.children_left == 0


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS does not tell whose an orphan is")
async def test_HF11_a_program_whose_parent_has_ended_is_found(tmp_path: Path) -> None:
    python = getattr(sys, "_base_executable", sys.executable)
    code = (
        "import subprocess, sys; from subprocess import DEVNULL as no\n"
        "stay = [sys.executable, '-c', 'import time; time.sleep(120)']\n"
        "print(subprocess.Popen(stay, stdin=no, stdout=no, stderr=no).pid)"
    )

    async def plant() -> int:
        await asyncio.sleep(0.5)
        done = await asyncio.to_thread(
            subprocess.run, [python, "-c", code], capture_output=True, env=clean_env(), check=True
        )
        return int(done.stdout)

    planted = asyncio.create_task(plant())
    try:
        found = await steady.measure(tmp_path, 6, quiet=True)
    finally:
        os.kill(await planted, signal.SIGTERM)
    assert found.children_left == 1
    assert not found.holds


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
