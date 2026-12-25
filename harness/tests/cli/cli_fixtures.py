"""A pytest plugin: `worker` run inside the test, for the command tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cli_support import PYTHON, Run

from theworker_harness.cli.main import main
from theworker_harness.home import Home


@pytest.fixture
def cli(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Run:
    """`worker` in the workspace, with one engine: a command that only says it is done."""
    script = "import sys; sys.stdin.read(); print('All done.')"
    home.config_file.write_text(
        "[engines.claude]\nenabled = false\n[engines.codex]\nenabled = false\n"
        "[engines.native]\nenabled = false\n"
        f"[engines.say]\nargv = {json.dumps([PYTHON, '-c', script])}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("TZ", "Asia/Kolkata")
    monkeypatch.setenv("NO_COLOR", "1")
    # The real Task Scheduler is never asked: this is about the commands.
    monkeypatch.setattr("theworker_harness.cli.render.nothing_will_wake_it", lambda home: None)

    def run(*args: str) -> tuple[int, str]:
        try:
            code = main(list(args))
        except SystemExit as stop:
            code = int(stop.code or 0)
        out, err = capsys.readouterr()
        return code, out + err

    return run
