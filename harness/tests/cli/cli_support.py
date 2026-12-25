"""What the command tests share besides the `cli` fixture."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

PYTHON = sys.executable
Run = Callable[..., tuple[int, str]]


def only_task(run: Run) -> str:
    code, out = run("tasks", "--json")
    assert code == 0
    (task,) = json.loads(out)
    return str(task["id"])


def run_module(
    home: Path, cwd: Path, *args: str, stdin: str = "", **env: str
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [PYTHON, "-m", "theworker_harness.cli", "--home", str(home), *args],
        cwd=cwd,
        input=stdin.encode(),
        capture_output=True,
        env={**os.environ, **env},
        timeout=60,
    )
