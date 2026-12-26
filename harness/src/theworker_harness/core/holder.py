"""The name under which a worker holds a task, and whether that worker is certainly dead.

A lease ends 90 s after its last renewal. That is the only rule everywhere, with one exception: on
Windows a worker whose process has ended for sure loses its tasks at once. There the programs that
it started are in a job object, which ends them with it, and the system can say who started what.
Every doubt means "not dead": then the lease decides, as on macOS and Linux.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import uuid

from ..engines import memory

_NAME = re.compile(r"(?P<computer>[0-9a-f]{12})-(?P<pid>\d+)-(?P<started>\d+)-[0-9a-f]{8}")
SERVER = "server"  # the setting with the name of the last process that started to serve
_log = logging.getLogger(__name__)


def new_name() -> str:
    """For one worker in this process. It says which process that is, on which computer."""
    ours = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    if sys.platform != "win32":
        return ours
    try:
        start = _start_of(os.getpid())
        return f"{_computer()}-{os.getpid()}-{start}-{ours.partition('-')[2]}"
    except OSError:
        return ours


def pid_of(name: str) -> int | None:
    """The process that has this name and still runs, as far as can be told."""
    if (found := _NAME.fullmatch(name)) is None:
        pid = int(name.partition("-")[0]) if name.partition("-")[0].isdigit() else 0
        running = pid and any(p.pid == pid for p in memory.processes())
        return pid if running else None
    if found["computer"] != _computer() or _start_of(int(found["pid"])) != int(found["started"]):
        return None
    return int(found["pid"])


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
            now_there is None or (_start_of(child) or 0) < now_there for child in _children(pid)
        )
    except OSError as error:
        _log.debug("cannot tell whether worker %s still runs: %s", name, error)
        return False


if sys.platform == "win32":
    import ctypes
    import winreg
    from ctypes import wintypes

    _QUERY_LIMITED, _SYNCHRONIZE = 0x1000, 0x00100000
    _NO_SUCH_PROCESS = 87  # ERROR_INVALID_PARAMETER
    _ENDED, _RUNS = 0, 0x102  # what WaitForSingleObject says

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    def _failed() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    def _start_of(pid: int) -> int | None:
        """When the process that has this id now was started. None if none runs."""
        handle = _kernel.OpenProcess(_QUERY_LIMITED | _SYNCHRONIZE, False, pid)
        if not handle:
            if ctypes.get_last_error() == _NO_SUCH_PROCESS:
                return None
            raise _failed()
        try:
            # An ended process stays visible for as long as somebody holds a handle to it.
            said = _kernel.WaitForSingleObject(handle, 0)
            if said == _ENDED:
                return None
            made, *others = (wintypes.FILETIME() for _ in range(4))
            if said != _RUNS or not _kernel.GetProcessTimes(
                handle, ctypes.byref(made), *map(ctypes.byref, others)
            ):
                raise _failed()
            return int(made.dwHighDateTime) << 32 | int(made.dwLowDateTime)
        finally:
            _kernel.CloseHandle(handle)

    def _children(pid: int) -> list[int]:
        """Processes that run now and were started by one with this id."""
        return [p.pid for p in memory.processes() if p.parent == pid and p.pid != pid]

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

    def _start_of(pid: int) -> int | None:
        raise NotImplementedError

    def _children(pid: int) -> list[int]:
        raise NotImplementedError

    def _computer() -> str:
        raise NotImplementedError
