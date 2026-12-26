"""A worker that runs a task whose engine starts a program, and stops at one place to be killed.

python worker.py HOME PLACE
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Run as a script, so the folder of the repository is not on the path yet.
sys.path.insert(0, str(Path(__file__).parents[2]))

from tests.codemode.crash_worker import stop_at
from tests.codemode.support import WRITE_TWICE, runs
from tests.connect.support import Caller
from theworker_harness.core import tick
from theworker_harness.home import Home

if __name__ == "__main__":
    home = Home.open(Path(sys.argv[1]))
    stop_at(sys.argv[2])
    asyncio.run(tick.tick(home, {"fake": Caller(home, runs(WRITE_TWICE))}))
