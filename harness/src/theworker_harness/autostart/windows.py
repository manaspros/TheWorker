"""Windows Task Scheduler, for this user, without administrator rights."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import AutostartError, Job, Runner, Status, run


def name(job: Job) -> str:
    return f"TheWorker tick {job.suffix}".rstrip()


def user() -> str:
    domain = os.environ.get("USERDOMAIN", "")
    account = os.environ.get("USERNAME", "")
    return f"{domain}\\{account}" if domain else account


def render(job: Job) -> dict[str, str]:
    launcher = Path(job.python).with_name("pythonw.exe")
    arguments = subprocess.list2cmdline(["-m", "theworker_harness.autostart.quiet", str(job.home)])
    who = escape(user())
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Runs "worker tick" so that waiting work continues.</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <UserId>{who}</UserId>
    </LogonTrigger>
    <TimeTrigger>
      <Repetition>
        <Interval>PT1M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>2020-01-01T00:00:00</StartBoundary>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{who}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(launcher))}</Command>
      <Arguments>{escape(arguments)}</Arguments>
    </Exec>
  </Actions>
</Task>
"""
    return {"task.xml": xml}


def on(job: Job, runner: Runner = run) -> str:
    launcher = Path(job.python).with_name("pythonw.exe")
    if not launcher.exists():
        raise AutostartError(f"{launcher} is missing. Reinstall the harness with a full Python.")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(render(job)["task.xml"], encoding="utf-16")
        done = runner(["schtasks", "/create", "/tn", name(job), "/xml", str(path), "/f"])
    if done.returncode != 0:
        raise AutostartError(
            f"Task Scheduler refused the task: {done.stderr.strip() or done.stdout.strip()}"
        )
    return name(job)


def off(job: Job, runner: Runner = run) -> bool:
    if not status(job, runner).installed:
        return False
    done = runner(["schtasks", "/delete", "/tn", name(job), "/f"])
    if done.returncode != 0:
        raise AutostartError(f"Could not remove the task: {done.stderr.strip()}")
    return True


def status(job: Job, runner: Runner = run) -> Status:
    done = runner(["schtasks", "/query", "/tn", name(job)])
    if done.returncode != 0:
        return Status(False, name(job), "No task in Task Scheduler.")
    return Status(True, name(job), "Task Scheduler starts due work at login and every minute.")
