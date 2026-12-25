"""A systemd user service and timer."""

from __future__ import annotations

import os
import shlex
import shutil
from pathlib import Path

from . import AutostartError, Job, Runner, Status, run


def name(job: Job) -> str:
    return f"theworker-tick{'-' + job.suffix if job.suffix else ''}"


def folder() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "systemd" / "user"


def _quote(text: str) -> str:
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{text}"'


def render(job: Job) -> dict[str, str]:
    command = " ".join(_quote(a).replace("$", "$$") for a in job.argv())
    path = _quote(f"PATH={os.environ.get('PATH', '/usr/bin:/bin')}")
    service = f"""[Unit]
Description=Continue waiting worker tasks

[Service]
Type=oneshot
Environment={path}
ExecStart={command}
"""
    timer = """[Unit]
Description=Run worker tick every minute

[Timer]
OnStartupSec=10s
OnCalendar=minutely
AccuracySec=1s
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {f"{name(job)}.service": service, f"{name(job)}.timer": timer}


def _require_systemd(job: Job) -> None:
    if shutil.which("systemctl") is None:
        raise AutostartError(
            "This system has no systemd. Add this line with `crontab -e` instead: "
            f"* * * * * {shlex.join(job.argv())}"
        )


def on(job: Job, runner: Runner = run) -> str:
    _require_systemd(job)
    folder().mkdir(parents=True, exist_ok=True)
    for file, text in render(job).items():
        (folder() / file).write_text(text, encoding="utf-8")
    for argv in (["daemon-reload"], ["enable", "--now", f"{name(job)}.timer"]):
        done = runner(["systemctl", "--user", *argv])
        if done.returncode != 0:
            raise AutostartError(f"systemd refused the timer: {done.stderr.strip()}")
    return name(job)


def off(job: Job, runner: Runner = run) -> bool:
    files = [folder() / file for file in render(job)]
    if not any(f.exists() for f in files):
        return False
    _require_systemd(job)
    runner(["systemctl", "--user", "disable", "--now", f"{name(job)}.timer"])
    for file in files:
        file.unlink(missing_ok=True)
    runner(["systemctl", "--user", "daemon-reload"])
    return True


def status(job: Job, runner: Runner = run) -> Status:
    if shutil.which("systemctl") is None:
        return Status(False, name(job), "This system has no systemd.")
    done = runner(["systemctl", "--user", "is-enabled", f"{name(job)}.timer"])
    if done.returncode != 0:
        return Status(False, name(job), "No systemd user timer is enabled.")
    return Status(
        True,
        name(job),
        "systemd starts due work every minute while you are logged in. "
        "`loginctl enable-linger` keeps it running after you log out.",
    )
