"""`worker why` prints the counts behind the engine a task gets."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from core_support import PERSON, Fake, make

from theworker_harness.cli.main import main
from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import Finished, Usage


@pytest.fixture(autouse=True)
def two_engines(home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two command engines that can run here, and nothing else."""
    argv = json.dumps([sys.executable, "-c", "pass"])
    home.config_file.write_text(
        "".join(f"[engines.{n}]\nenabled = false\n" for n in ("claude", "codex", "native"))
        + f"[engines.steady]\nargv = {argv}\n[engines.sharp]\nargv = {argv}\n",
        encoding="utf-8",
    )
    home.set_setting("default_engine", "steady")
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.chdir(workspace)


def proven(home: Home, workspace: Path, engine: str, passed: int, failed: int) -> None:
    """Counts as the harness makes them: a run, a proof, and the person's yes or no."""
    for index in range(passed + failed):
        folder = workspace / f"{engine}-{index}"
        folder.mkdir()
        make(home, folder, engine=engine, contract=PERSON)
        claim = tick.claim_next(home, {engine: Fake(name=engine).probe()}, "w", set())
        assert claim is not None
        tick.finish(home, claim, Finished("ok", "", Usage(100, 0, 10), 2000), None)
        tasks.confirm_done(home, home.owner, claim.task.id, index < passed)
        if index >= passed:
            tasks.cancel(home, home.owner, claim.task.id)


def why(home: Home, workspace: Path, capsys: pytest.CaptureFixture[str]) -> str:
    task_id = make(home, workspace, engine="auto")
    assert main(["why", task_id]) == 0
    return capsys.readouterr().out


def rows(out: str) -> dict[str, list[str]]:
    """ENGINE to the rest of its table row: passed, failed, tokens, cost, unknown."""
    lines = out.splitlines()
    head = next(i for i, line in enumerate(lines) if line.startswith("ENGINE"))
    return {line.split()[0]: line.split()[1:] for line in lines[head + 1 :] if line.strip()}


def test_HR03_why_shows_the_counts_that_moved_the_choice(
    home: Home, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    proven(home, workspace, "steady", 3, 9)
    proven(home, workspace, "sharp", 12, 0)

    out = why(home, workspace, capsys)

    assert "(kind of work: general): sharp" in out
    assert "sharp passed 12 of 12" in out
    assert "the default, steady, with 3 of 12" in out
    assert rows(out) == {
        "steady": ["3", "9", "1320", "$0.0240", "0"],
        "sharp": ["12", "0", "1320", "$0.0240", "0"],
    }


def test_HR03_why_shows_the_counts_when_they_are_too_few_to_move_it(
    home: Home, workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    proven(home, workspace, "sharp", 2, 0)

    out = why(home, workspace, capsys)

    assert "(kind of work: general): steady" in out
    assert "steady 0 of 0" in out
    assert "sharp 2 of 2" in out
    assert rows(out)["sharp"][:2] == ["2", "0"]
    assert rows(out)["steady"][:2] == ["0", "0"]
