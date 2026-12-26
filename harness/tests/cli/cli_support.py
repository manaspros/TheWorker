"""What the command tests share besides the `cli` fixture."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from theworker_harness.home import Home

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


def writes(home: Home, name: str, text: str) -> None:
    """From now on the engine of `cli` writes a file before it says that it is done."""
    script = (
        f"import sys; sys.stdin.read(); open({name!r}, 'w').write({text!r}); print('All done.')"
    )
    config = home.config_file.read_text("utf-8")
    kept = config[: config.index("[engines.say]")]
    argv = json.dumps([PYTHON, "-c", script])
    home.config_file.write_text(f"{kept}[engines.say]\nargv = {argv}\n", encoding="utf-8")
