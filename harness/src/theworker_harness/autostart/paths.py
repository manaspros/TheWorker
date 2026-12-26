"""Programs that were installed after this process started.

A process keeps the PATH it was started with. An installer changes the one that later processes
get, so a new Claude Code or Codex would only be found after a restart.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def refresh() -> None:
    """Add what is new to this process's PATH, at the end, so that nothing found before changes."""
    known = os.environ.get("PATH", "").split(os.pathsep)
    have = {os.path.normcase(folder.rstrip("\\/")) for folder in known}
    for folder in [*_registered(), *_usual()]:
        name = os.path.normcase(folder.rstrip("\\/"))
        if os.path.isabs(folder) and name not in have and os.path.isdir(folder):
            have.add(name)
            known.append(folder)
    os.environ["PATH"] = os.pathsep.join(known)


def _usual() -> list[str]:
    """Where installers put programs. A click on an app does not get a shell's PATH on macOS."""
    found = [str(Path.home() / ".local" / "bin")]
    if sys.platform != "win32":
        found += ["/opt/homebrew/bin", "/usr/local/bin"]
    return found


def _registered() -> list[str]:
    """On Windows, what a new login would get. Only read."""
    if sys.platform != "win32":
        return []
    import winreg

    found: list[str] = []
    for root, key in (
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        ),
        (winreg.HKEY_CURRENT_USER, "Environment"),
    ):
        try:
            with winreg.OpenKey(root, key) as opened:
                value, _ = winreg.QueryValueEx(opened, "Path")
        except OSError:
            continue
        found += [os.path.expandvars(part.strip().strip('"')) for part in str(value).split(";")]
    return found
