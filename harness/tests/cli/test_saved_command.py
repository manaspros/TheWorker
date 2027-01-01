"""`worker saved`, `worker skills run` and `--input` (docs/SAVED-WORK.md)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from cli_support import only_task

from theworker_harness.core import piece, saved, tasks
from theworker_harness.home import Home
from theworker_harness.skills import registry

Run = Callable[..., tuple[int, str]]
pytest_plugins = ("cli_fixtures",)

REPORT = (
    "import os\n"
    "open('done.txt', 'w').write(os.environ['WORKER_INPUT_MONTH'])\n"
    "print('report for', os.environ['WORKER_INPUT_MONTH'])\n"
)


def approved(home: Home, workspace: Path) -> str:
    package = piece.make(
        "saved-report",
        workspace,
        steps=[[sys.executable, "report.py"]],
        files={"report.py": REPORT},
        inputs={"month": "March"},
        does="Writes the report.",
    )
    digest = registry.add_package(home, package, origin="saved")
    registry.approve(home, digest, activate=False)
    registry.allow_scripts(home, digest)
    return digest


def test_HV18_the_goal_before_the_values_is_the_same_job(cli: Run, home: Home) -> None:
    code, out = cli("do", "Report for {month}", "--input", "month=March", "--detach", "--write")
    assert code in (0, 4), out
    one = tasks.get(home, "local", only_task(cli))
    assert one.goal == "Report for March"
    assert saved.inputs(home.db.read(), one) == ("Report for {month}", {"month": "March"})
    code, out = cli("do", "Report", "--input", "month=March")
    assert code != 0
    assert "{month}" in out


def test_HV20_an_approved_skill_runs_by_command_and_as_a_job(
    cli: Run, home: Home, workspace: Path
) -> None:
    digest = approved(home, workspace)
    code, out = cli("skills", "run", digest[:8], "--input", "month=April", "--dir", str(workspace))
    assert code == 0, out
    assert "report for April" in out
    assert (workspace / "done.txt").read_text("utf-8") == "April"
    code, out = cli(
        "schedule", "add", "Report for {month}", "--input", "month=May", "--every", "day 9am",
        "--skill", "saved-report", "--check", f'"{sys.executable}" -c "print(1)"',
        "--dir", str(workspace),
    )  # fmt: skip
    assert code == 0, out
    assert "no engine and no model" in out
    (workspace / "done.txt").unlink()
    code, out = cli("schedule", "run", only_task(cli))
    assert code == 0, out
    assert (workspace / "done.txt").read_text("utf-8") == "May"


def test_HV20_a_skill_that_is_not_approved_does_not_run(
    cli: Run, home: Home, workspace: Path
) -> None:
    package = piece.make(
        "saved-no", workspace, steps=[[sys.executable, "a.py"]], files={"a.py": "open('a','w')"}
    )
    digest = registry.add_package(home, package, origin="saved")
    code, out = cli("skills", "run", digest[:8], "--dir", str(workspace))
    assert code != 0, out
    assert not (workspace / "a").exists()


def test_HV21_saved_lists_switches_and_asks(
    cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out = cli("saved")
    assert code == 0, out
    assert "No job came back yet" in out
    code, out = cli("saved", "off")
    assert code == 0, out
    assert not saved.enabled(home)
    assert "switched off" in cli("saved")[1]
    assert cli("saved", "on")[0] == 0
    assert saved.enabled(home)
    monkeypatch.setattr("theworker_harness.connect.person.at_a_terminal", lambda: False)
    code, out = cli("saved", "ask", "off")
    assert code == 2, out
    assert saved.asks(home)
    code, out = cli("saved", "list", "--json")
    assert json.loads(out) == []


def test_HV22_suspended_skills_are_restored_and_expiry_set_by_command(
    cli: Run, home: Home, workspace: Path
) -> None:
    digest = approved(home, workspace)
    registry.suspend(home, digest, "a test")
    code, out = cli("skills", "restore", digest[:8])
    assert code == 0, out
    assert registry.show(home, digest).status == "candidate"
    code, out = cli("skills", "expire", digest[:8], "30d")
    assert code == 0, out
    assert registry.show(home, digest).expires_at
    assert cli("skills", "expire", digest[:8], "never")[0] == 0
    assert not registry.show(home, digest).expires_at
