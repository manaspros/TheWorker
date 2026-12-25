from __future__ import annotations

import plistlib
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from theworker_harness import autostart
from theworker_harness.autostart import Job, linux, macos, windows

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def _job(tmp_path: Path) -> Job:
    return Job(tmp_path / "data folder & more", "/opt/py/bin/python", "abc12345")


class Recorded:
    """Stands in for schtasks, launchctl and systemctl: remembers what was asked."""

    def __init__(self, returncode: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, self.returncode, "", "no")


def test_HL07_windows_task_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USERDOMAIN", "BOX")
    monkeypatch.setenv("USERNAME", "sam")
    job = _job(tmp_path)

    root = ElementTree.fromstring(windows.render(job)["task.xml"].split("?>", 1)[1])

    def text(path: str) -> str:
        found = root.find(path, NS)
        assert found is not None, path
        return found.text or ""

    assert text("t:Triggers/t:LogonTrigger/t:UserId") == "BOX\\sam"
    assert text("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval") == "PT1M"
    assert text("t:Principals/t:Principal/t:RunLevel") == "LeastPrivilege"
    assert text("t:Principals/t:Principal/t:LogonType") == "InteractiveToken"
    assert text("t:Settings/t:StartWhenAvailable") == "true"
    assert text("t:Settings/t:MultipleInstancesPolicy") == "IgnoreNew"
    assert text("t:Settings/t:DisallowStartIfOnBatteries") == "false"
    assert text("t:Settings/t:ExecutionTimeLimit") == "PT0S"
    assert text("t:Actions/t:Exec/t:Command").endswith("pythonw.exe")
    arguments = text("t:Actions/t:Exec/t:Arguments")
    assert arguments == subprocess.list2cmdline(
        ["-m", "theworker_harness.autostart.quiet", str(job.home)]
    )


def test_HL07_macos_agent_text(tmp_path: Path) -> None:
    job = _job(tmp_path)

    (text,) = macos.render(job).values()
    agent = plistlib.loads(text.encode())

    assert agent["Label"] == "local.theworker.tick.abc12345"
    assert agent["ProgramArguments"] == job.argv()
    assert agent["RunAtLoad"] is True
    assert [entry["Minute"] for entry in agent["StartCalendarInterval"]] == list(range(60))


def test_HL07_systemd_units_text(tmp_path: Path) -> None:
    job = Job(Path("/home/sam/50% $data"), "/opt/py/bin/python", "")

    units = linux.render(job)

    service = units["theworker-tick.service"]
    assert "Type=oneshot" in service
    assert '50%% $$data" "tick"' in service
    timer = units["theworker-tick.timer"]
    for line in ("OnCalendar=minutely", "Persistent=true", "WantedBy=timers.target"):
        assert line in timer


def test_HL07_systemd_on_and_off_write_and_remove_the_units(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    job, run = _job(tmp_path), Recorded()

    linux.on(job, run)

    assert sorted(p.name for p in linux.folder().iterdir()) == sorted(linux.render(job))
    assert run.calls[-1][-2:] == ["--now", "theworker-tick-abc12345.timer"]

    assert linux.off(job, run) is True
    assert list(linux.folder().iterdir()) == []
    assert linux.off(job, run) is False


def test_HL07_a_refusal_from_the_system_is_reported(tmp_path: Path) -> None:
    python = tmp_path / "python.exe"
    python.with_name("pythonw.exe").write_bytes(b"")
    job = Job(tmp_path, str(python), "")

    with pytest.raises(autostart.AutostartError, match="refused"):
        windows.on(job, Recorded(returncode=1))


def test_each_other_data_folder_gets_its_own_entry(tmp_path: Path) -> None:
    one = autostart.job_for(tmp_path / "one")
    two = autostart.job_for(tmp_path / "two")

    assert one.suffix
    assert one.suffix != two.suffix
    assert one.suffix == autostart.job_for(tmp_path / "one").suffix


@pytest.mark.live
@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows Task Scheduler")
def test_HL07_task_scheduler_registers_runs_and_removes_a_real_task(tmp_path: Path) -> None:
    home = tmp_path / "home"

    def worker(*args: str) -> str:
        done = subprocess.run(
            [sys.executable, "-m", "theworker_harness.cli", "--home", str(home), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    name = windows.name(autostart.job_for(home))
    assert name != "TheWorker tick"
    assert not windows.status(autostart.job_for(home)).installed
    log = home / "tick.log"
    try:
        worker("autostart", "on")
        assert worker("autostart", "status").startswith("on:")
        subprocess.run(["schtasks", "/run", "/tn", name], check=True, capture_output=True)
        # A busy machine can take most of a minute to start Python from a scheduled task.
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and not (log.exists() and b"ran 0" in log.read_bytes()):
            time.sleep(0.5)  # the Task Scheduler gives no event to wait on
        assert log.exists(), "the task never started a tick"
        assert "ran 0 task(s)" in log.read_text("utf-8", "replace")
        assert "Last looked for due work: never" not in worker("autostart", "status")
    finally:
        worker("autostart", "off")

    assert worker("autostart", "status").startswith("off:")
    query = subprocess.run(["schtasks", "/query", "/tn", name], capture_output=True)
    assert query.returncode != 0
