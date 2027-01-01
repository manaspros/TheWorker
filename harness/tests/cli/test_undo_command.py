"""`worker undo` and `worker redo` at the command line (HG06, HG08)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from theworker_harness.cli.main import main
from theworker_harness.core import pictures
from theworker_harness.home import Home


def _run(home: Home, workspace: Path) -> None:
    (workspace / "a.txt").write_bytes(b"before\n")
    pictures.take(home, workspace, "run_1", "before", task="task_1")
    (workspace / "a.txt").write_bytes(b"after\n")
    pictures.take(home, workspace, "run_1", "after", task="task_1")


def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith(("WORKER_RUN", "CLAUDE", "CODEX_", "AI_AGENT")):
            monkeypatch.delenv(name)


def test_HG08_undo_shows_then_does_and_redo_does_it_again(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _quiet(monkeypatch)
    _run(home, workspace)
    base = ["--home", str(home.path)]
    assert main([*base, "undo", "--dir", str(workspace), "--diff"]) == 2  # nobody to ask
    said = capsys.readouterr().out
    assert "changes     a.txt" in said
    assert "+++ after undo" in said
    assert "-after" in said
    assert "+before" in said
    assert (workspace / "a.txt").read_bytes() == b"after\n"
    assert main([*base, "undo", "--dir", str(workspace), "--yes"]) == 0
    assert (workspace / "a.txt").read_bytes() == b"before\n"
    assert main([*base, "redo", "--dir", str(workspace), "--yes"]) == 0
    assert (workspace / "a.txt").read_bytes() == b"after\n"
    assert main([*base, "status"]) == 0
    assert "Pictures for undo:" in capsys.readouterr().out


@pytest.mark.parametrize("command", ["undo", "redo"])
def test_HG06_a_process_of_a_run_is_refused(
    home: Home,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    _run(home, workspace)
    monkeypatch.setenv("WORKER_RUN_TOKEN", "t")
    assert main(["--home", str(home.path), command, "--dir", str(workspace), "--yes"]) == 1
    assert "Only a person" in capsys.readouterr().err
    assert (workspace / "a.txt").read_bytes() == b"after\n"
