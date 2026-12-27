"""Plays the trial of copies with a stand-in for Claude Code. Used by several files."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from bench.copy_trial import HIGHEST, report, trial
from bench.purse import Purse
from theworker_harness.engines import claude_copy
from theworker_harness.home import Home

FAKE = str(Path(__file__).with_name("fake_claude.py"))


async def tried(home: Home, tmp_path: Path, mode: str, cap: int = HIGHEST) -> tuple[int, set[str]]:
    workspace = tmp_path / "work"
    workspace.mkdir()
    purse = Purse(tmp_path / "spent.jsonl", cap)
    command = [sys.executable, FAKE, mode]
    version, checks = await trial(home, workspace, purse, command=command, seconds=1, settle_s=0.3)
    persons = Home.open(tmp_path / "persons")
    code = report(version, checks, purse, persons, tmp_path / "found.json")
    assert claude_copy.shown(persons) == (version if code == 0 else None)
    persons.db.close()
    return code, {check.what for check in checks if not check.ok}


async def keeps(home: Home, tmp_path: Path, mode: str, broken: str) -> None:
    """Passes with a program that keeps every promise, and names the one that is broken."""
    code, failed = await tried(home, tmp_path, mode)
    row = json.loads((tmp_path / "found.json").read_text("utf-8"))
    missed = [check["missed"] for check in row["checks"] if "missed" in check]
    assert missed == ([20_000] * 2 if mode == "forgets" else [100] * 2)
    assert (code, broken in failed) == ((0, False) if mode == "good" else (1, True)), failed
    assert mode != "good" or not failed
