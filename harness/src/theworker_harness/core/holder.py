"""The name under which a worker holds a task, and whether that worker is certainly dead.

A lease ends 90 s after its last renewal. That is the only rule everywhere, with one exception: on
Windows a worker whose process has ended for sure loses its tasks at once. There the programs that
it started are in a job object, which ends them with it, and the system can say who started what.
Every doubt means "not dead": then the lease decides, as on macOS and Linux.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import subprocess
import sys
import uuid

from ..engines import memory

_NAME = re.compile(r"(?P<computer>[0-9a-f]{12})-(?P<pid>\d+)-(?P<started>\d+)-[0-9a-f]{8}")
_ELSEWHERE = re.compile(r"(?P<pid>\d+)-(?P<started>\d+)-[0-9a-f]{8}")  # macOS and Linux
SERVER = "server"  # the setting with the name of the last process that started to serve
_log = logging.getLogger(__name__)


def new_name() -> str:
    """For one worker in this process. It says which process that is, on which computer."""
    us, mark = os.getpid(), uuid.uuid4().hex[:8]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if start := _start_of(us):
            computer = f"{_computer()}-" if sys.platform == "win32" else ""
            return f"{computer}{us}-{start}-{mark}"
    return f"{us}-{mark}"


def pid_of(name: str) -> int | None:
    """The process that has this name and still runs. None if it cannot be told from another one
    that got its id later."""
    if (found := _NAME.fullmatch(name) or _ELSEWHERE.fullmatch(name)) is None:
        return None
    pid = int(found["pid"])
    try:
        if found.re is _NAME and (sys.platform != "win32" or found["computer"] != _computer()):
            return None  # from another computer
        return pid if _start_of(pid) == int(found["started"]) else None
    except PermissionError:
        return None  # somebody else's


def is_dead(name: str) -> bool:
    """Whether its process and all that this process started have ended. Only if that is certain."""
    if sys.platform != "win32" or (found := _NAME.fullmatch(name)) is None:
        return False
    try:
        if found["computer"] != _computer():
            return False
        pid = int(found["pid"])
        now_there = _start_of(pid)
        if now_there == int(found["started"]):
            return False
        # An id is used again. What the process that has it now started is not from ours.
        return not any(
            (now_there is None or (_start_of(child) or 0) < now_there) and not _never_ran(child)
            for child in _children(pid)
        )
    except OSError as error:
        _log.debug("cannot tell whether worker %s still runs: %s", name, error)
        return False


def _start_of(pid: int) -> int | None:
    return memory.start_of(pid)


def _never_ran(pid: int) -> bool:
    return sys.platform == "win32" and memory.never_ran(pid)


def _children(pid: int) -> list[int]:
    """Processes that run now and were started by one with this id."""
    return [p.pid for p in memory.processes() if p.parent == pid and p.pid != pid]


if sys.platform == "win32":
    import winreg

    def _computer() -> str:
        """The data folder can be on a drive that another computer uses too."""
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as key:
            guid = winreg.QueryValueEx(key, "MachineGuid")[0]
        name = os.environ.get("COMPUTERNAME", "")
        return hashlib.sha256(f"{guid}\n{name}".encode()).hexdigest()[:12]

else:

    def _computer() -> str:
        raise NotImplementedError
