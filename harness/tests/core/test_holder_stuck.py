"""HL02: a worker killed while it starts a program leaves that program paused for ever. It never
ran, so it is no reason to doubt that the worker is dead."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest

from theworker_harness.core import holder

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="only Windows takes at once")

_PAUSED = 0x4  # CREATE_SUSPENDED: as Windows leaves a child whose parent died while making it

# A worker that says its name, starts one child and ends without it.
_WORKER = """
import subprocess, sys
from theworker_harness.core import holder
name = holder.new_name()
child = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(60)"],
    creationflags=int(sys.argv[1]),
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
print(name, child.pid, flush=True)
"""


def left_behind(flags: int) -> tuple[str, int]:
    done = subprocess.run(
        [sys.executable, "-c", _WORKER, str(flags)],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    name, child = done.stdout.split()
    return name, int(child)


def dead_within(name: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while not holder.is_dead(name):
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


def test_HL02_a_child_that_never_ran_does_not_keep_a_dead_workers_tasks() -> None:
    name, child = left_behind(_PAUSED)
    try:
        assert not holder.is_dead(name), "a child this young may still be about to run"
        assert dead_within(name, 20)
    finally:
        os.kill(child, signal.SIGTERM)


def test_HL02_a_child_that_runs_still_keeps_them() -> None:
    name, child = left_behind(0)
    try:
        assert not dead_within(name, 8)
    finally:
        os.kill(child, signal.SIGTERM)
