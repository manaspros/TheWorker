"""Ask the operating system to run `worker tick` at login and every minute.

The OS holds no schedule of its own: all times are in the database, and a tick
that finds nothing due does nothing.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from platformdirs import user_data_path

from ..engines.process import without_secret_keys

LIMITS = (
    "A computer that is asleep, switched off or logged out runs nothing. "
    "Work that fell due meanwhile runs once when it is next on."
)


class AutostartError(RuntimeError):
    pass


@dataclass(frozen=True)
class Job:
    home: Path
    python: str
    suffix: str  # empty for the usual data folder, so that each other folder gets its own entry

    def argv(self) -> list[str]:
        return [self.python, "-m", "theworker_harness.cli", "--home", str(self.home), "tick"]

    @property
    def log(self) -> Path:
        return self.home / "tick.log"


@dataclass(frozen=True)
class Status:
    installed: bool
    name: str
    detail: str


Runner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        return subprocess.run(
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            creationflags=flags,
            env=without_secret_keys(),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AutostartError(f"Could not run {argv[0]}: {error}") from error


def job_for(home: Path) -> Job:
    usual = user_data_path("worker", False).resolve()
    resolved = home.resolve()
    suffix = ""
    if os.path.normcase(resolved) != os.path.normcase(usual):
        suffix = hashlib.sha256(os.path.normcase(resolved).encode()).hexdigest()[:8]
    return Job(resolved, sys.executable, suffix)


def current() -> ModuleType:
    if sys.platform == "win32":
        from . import windows

        return windows
    if sys.platform == "darwin":
        from . import macos

        return macos
    from . import linux

    return linux
