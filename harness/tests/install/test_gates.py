"""The gate scripts must report failures: a gate that cannot fail proves nothing."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def test_verify_reports_a_failing_and_a_missing_test() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify.py"), "--self-test"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    lines = {line.split()[0]: line for line in done.stdout.splitlines() if line.startswith("ZZ")}
    assert "FAIL" in lines["ZZ02"]
    assert "NOT RUN" in lines["ZZ03"]
    assert "no test names this ID" in lines["ZZ03"]


@pytest.mark.parametrize(
    ("body", "code", "ok"),
    [
        ("def test_a():\n    pass\n", 0, True),
        ("def test_a():\n    assert False\n", 1, False),
        ("import pytest\n@pytest.mark.skip\ndef test_a():\n    pass\n", 0, False),
    ],
)
def test_a_lane_is_good_only_when_something_passed_and_nothing_failed(
    body: str, code: int, ok: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    lanes = importlib.import_module("lanes")

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_made_up.py").write_text(body, "utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", "utf-8")

    (lane,) = lanes.run(tmp_path, lanes.test_files(tmp_path), logs=tmp_path / "logs")

    assert (lane.code, lane.ok) == (code, ok)
