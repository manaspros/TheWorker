"""A launchd agent for this user."""

from __future__ import annotations

import os
import plistlib
from pathlib import Path

from . import AutostartError, Job, Runner, Status, run


def name(job: Job) -> str:
    return f"local.theworker.tick{'.' + job.suffix if job.suffix else ''}"


def path(job: Job) -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{name(job)}.plist"


def render(job: Job) -> dict[str, str]:
    agent = {
        "Label": name(job),
        "ProgramArguments": job.argv(),
        "RunAtLoad": True,
        # Calendar entries run once after sleep; StartInterval firings during sleep are lost.
        "StartCalendarInterval": [{"Minute": minute} for minute in range(60)],
        "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        "StandardOutPath": str(job.log),
        "StandardErrorPath": str(job.log),
    }
    return {f"{name(job)}.plist": plistlib.dumps(agent).decode()}


def _domain() -> str:
    getuid = getattr(os, "getuid", None)
    return f"gui/{getuid() if getuid else 0}"


def on(job: Job, runner: Runner = run) -> str:
    target = path(job)
    target.parent.mkdir(parents=True, exist_ok=True)
    job.home.mkdir(parents=True, exist_ok=True)
    target.write_text(render(job)[target.name], encoding="utf-8")
    runner(["launchctl", "bootout", f"{_domain()}/{name(job)}"])
    done = runner(["launchctl", "bootstrap", _domain(), str(target)])
    if done.returncode != 0:
        raise AutostartError(f"launchd refused the agent: {done.stderr.strip()}")
    return name(job)


def off(job: Job, runner: Runner = run) -> bool:
    target = path(job)
    loaded = runner(["launchctl", "bootout", f"{_domain()}/{name(job)}"]).returncode == 0
    existed = target.exists()
    target.unlink(missing_ok=True)
    return loaded or existed


def status(job: Job, runner: Runner = run) -> Status:
    if runner(["launchctl", "print", f"{_domain()}/{name(job)}"]).returncode != 0:
        return Status(False, name(job), "No launchd agent is loaded.")
    return Status(True, name(job), "launchd starts due work at login and every minute.")
