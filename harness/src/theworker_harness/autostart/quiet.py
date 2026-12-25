"""Run one tick with no console window (Windows).

Task Scheduler starts this with pythonw, which has no console. The tick runs as a
child with a hidden console that its own children (checks, engines) inherit, so
nothing flashes on screen. The child is the harness itself, so it gets the whole environment, also
WORKER_SECRET_KEY.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

LOG_LIMIT = 1_000_000


def main(home: str) -> int:
    log = Path(home) / "tick.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.exists() and log.stat().st_size > LOG_LIMIT:
        log.replace(log.with_suffix(".old.log"))
    python = Path(sys.executable).with_name("python.exe")
    with log.open("ab") as out:
        return subprocess.run(
            [str(python), "-X", "utf8", "-m", "theworker_harness.cli", "--home", home, "tick"],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
