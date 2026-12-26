"""R18: a process of a run is refused when it approves a program, also without the variables."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from theworker_harness.connect import commands
from theworker_harness.engines.process import ChildProcess, clean_env

from .support import Team
from .test_programs import item, script

__all__ = ["script"]  # a fixture

APPROVE = f"""
import os, pathlib, sys
sys.path[:0] = {[p for p in sys.path if p]!r}
from theworker_harness.connect import commands
from theworker_harness.home import Home
assert not any(name.startswith("WORKER") for name in os.environ)
commands.approve(Home.open(pathlib.Path(sys.argv[1])), *sys.argv[2:])
"""


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere only the variables tell")
async def test_R18_a_run_that_removed_the_variables_cannot_approve(
    team: Team, script: Path
) -> None:
    link = await commands.add(team.home, "ann", team.bot, item(script))
    digest = commands.view(team.home, "ann", link).digest
    argv = [sys.executable, "-c", APPROVE, str(team.home.path), "ann", link, digest]
    async with await ChildProcess.start(
        argv, cwd=team.home.path, env=clean_env(), timeout_s=30
    ) as process:
        assert await process.wait() != 0
        assert "A process of a run cannot do this" in process.stderr_tail
    assert not commands.view(team.home, "ann", link).approved
    commands.approve(team.home, "ann", link, digest)  # and the person can
    assert commands.view(team.home, "ann", link).approved
