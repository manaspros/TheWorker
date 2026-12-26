"""Review 5, second round: how a run that did nothing gets "proven" from an older result."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from core_support import Clock
from test_renewed import day, last
from test_schedules import schedule

from theworker_harness.core import schedules
from theworker_harness.home import Home
from theworker_harness.types import Contract, FileCheck, RunRequest

pytest_plugins = ("core_fixtures",)


def _lead(link: Path, to: Path) -> None:
    if sys.platform == "win32":
        made = ["cmd", "/c", "mklink", "/J", str(link), str(to)]
        subprocess.run(made, check=True, capture_output=True)
    else:
        link.symlink_to(to)


async def test_HD07_a_link_to_an_older_result_is_not_this_run(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """No file is written and no time is changed. The checked name leads to an older copy, whose
    real name no earlier run is known to have written."""
    contract = Contract(checks=[FileCheck(path="out/answer.txt", contains="dinner")])
    every_day = schedule(home, workspace, contract=contract)

    def work(request: RunRequest) -> str:
        for name in ("out", "archive"):
            (request.cwd / name).mkdir()
            (request.cwd / name / "answer.txt").write_text("dinner 1")
        return "Done."

    def only_a_link(request: RunRequest) -> str:
        shutil.rmtree(request.cwd / "out")
        _lead(request.cwd / "out", request.cwd / "archive")
        return "Done."

    await day(home, clock, work)
    assert last(home, every_day).status == "done"
    await day(home, clock, only_a_link)
    assert schedules.history(home, "local", every_day)[0].proven is not True
