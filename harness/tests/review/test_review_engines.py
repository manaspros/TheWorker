"""Review: what engines leak, and what the person is told about them (R3, R12)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from core_support import make

from theworker_harness.cli.main import main
from theworker_harness.core import tick
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home

SECRET = "sk-review-0123456789abcdef"


async def test_R12_a_key_an_engine_prints_is_not_stored(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The harness hides a key it passed on when it shows an error, and nowhere else."""
    monkeypatch.setenv("REVIEW_API_KEY", SECRET)
    script = "import os; print('using', os.environ['REVIEW_API_KEY'])"
    spec = CommandSpec(argv=(sys.executable, "-c", script), env=("REVIEW_API_KEY",))
    make(home, workspace, engine="tool")
    await tick.tick(home, {"tool": CommandEngine("tool", spec)})
    everything = "\n".join(home.db.read().iterdump())
    assert "using" in everything
    assert SECRET not in everything


def test_R3_nobody_is_told_that_an_unlimited_command_cannot_write(
    home: Home,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A command engine has the person's own rights. Without --write the CLI says it can read
    only, and the engine then writes."""
    script = "import pathlib; pathlib.Path('written.txt').write_text('x'); print('Done.')"
    off = "".join(f"[engines.{name}]\nenabled = false\n" for name in ("claude", "codex", "native"))
    argv = json.dumps([sys.executable, "-c", script])
    home.config_file.write_text(f"{off}[engines.say]\nargv = {argv}\n", "utf-8")
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setattr("theworker_harness.cli.render.nothing_will_wake_it", lambda home: None)
    main(["do", "Look around", "--engine", "say", "--file-check", "never.txt"])
    said = capsys.readouterr().out
    wrote = (workspace / "written.txt").exists()
    assert not (wrote and "can read but not change files" in said), said
