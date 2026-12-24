"""Operating system facts about a process that somebody else started.

A handle taken while the process lives still answers after it has gone, so the exit code comes from
the system and not from the program under test.
"""

from __future__ import annotations

import ctypes
import os
import signal
import sys
import time
from types import TracebackType

if sys.platform == "win32":
    from ctypes import wintypes

    _SYNCHRONIZE, _QUERY, _SUSPEND = 0x00100000, 0x1000, 0x0800
    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")
    _k.OpenProcess.restype = wintypes.HANDLE
    _k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k.CloseHandle.argtypes = (wintypes.HANDLE,)
    _nt.NtSuspendProcess.argtypes = (wintypes.HANDLE,)
    _nt.NtResumeProcess.argtypes = (wintypes.HANDLE,)


class Watched:
    """One process, watched from the outside."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self._handle: int | None = None
        if sys.platform == "win32":
            self._handle = _k.OpenProcess(_SYNCHRONIZE | _QUERY | _SUSPEND, False, pid)
            if not self._handle:
                raise ProcessLookupError(f"no process {pid} to watch")
        else:
            os.kill(pid, 0)

    def alive(self) -> bool:
        if sys.platform == "win32":
            return bool(_k.WaitForSingleObject(self._handle, 0) != 0)
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        return True

    def wait_gone(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while self.alive():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.02)
        return True

    def exit_code(self) -> int | None:
        """None while it runs, and on systems that only tell the parent."""
        if sys.platform == "win32" and not self.alive():
            code = wintypes.DWORD()
            _k.GetExitCodeProcess(self._handle, ctypes.byref(code))
            return int(code.value)
        return None

    def suspend(self) -> None:
        """Stops every thread, as a long pause or a sleeping laptop would. Nothing is told."""
        if sys.platform == "win32":
            _nt.NtSuspendProcess(self._handle)
        else:
            os.kill(self.pid, signal.SIGSTOP)

    def resume(self) -> None:
        if sys.platform == "win32":
            _nt.NtResumeProcess(self._handle)
        else:
            os.kill(self.pid, signal.SIGCONT)

    def close(self) -> None:
        if sys.platform == "win32" and self._handle:
            _k.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> Watched:
        return self

    def __exit__(
        self, _: type[BaseException] | None, __: BaseException | None, ___: TracebackType | None
    ) -> None:
        self.close()
