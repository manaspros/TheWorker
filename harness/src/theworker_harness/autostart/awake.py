"""Ask the operating system not to fall asleep by itself while there is work.

Each way ends with this process, also when it is killed, and changes no setting. The screen may
still go off. Closing the lid, choosing "Sleep" and an empty battery win over it.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Protocol

from ..engines.process import clean_env, resolve_program

REASON = "TheWorker has work to do."
CHECK_S = 15.0
_log = logging.getLogger(__name__)


class Hold(Protocol):
    def take(self) -> None:
        """Raises OSError if this computer cannot be asked."""

    def ended(self) -> str | None:
        """Why it holds no longer, although nobody released it."""

    def release(self) -> None: ...


class Program:
    """macOS and Linux: a program holds it for as long as it runs."""

    def __init__(self, argv: list[str]) -> None:
        self.argv = argv
        self._running: subprocess.Popen[bytes] | None = None

    def take(self) -> None:
        env = clean_env()  # it needs none of our keys
        self._running = subprocess.Popen(
            [*resolve_program(self.argv[0], env), *self.argv[1:]],
            env=env,
            stdin=subprocess.PIPE,  # its end tells the program that this process is gone
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # Ctrl+C is for us, and we end it then
        )

    def ended(self) -> str | None:
        if self._running is None or (code := self._running.poll()) is None:
            return None
        return f"{self.argv[0]} ended by itself with code {code}, so nothing keeps it awake."

    def release(self) -> None:
        if self._running is None:
            return
        if self._running.stdin:
            self._running.stdin.close()
        self._running.terminate()
        self._running.wait()
        self._running = None


if sys.platform == "win32":
    from ctypes import wintypes

    _SIMPLE_TEXT = 1
    _SYSTEM_REQUIRED = 1  # PowerRequestSystemRequired
    _INVALID = ctypes.c_void_p(-1).value

    class _Reason(ctypes.Structure):
        # REASON_CONTEXT. The other form of its union is larger, so there is room for it.
        _fields_ = (
            ("version", wintypes.ULONG),
            ("flags", wintypes.DWORD),
            ("text", wintypes.LPWSTR),
            ("room", ctypes.c_void_p * 3),
        )

    class Windows:
        """A power request. Windows drops it when the process ends."""

        def __init__(self) -> None:
            self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self._kernel.PowerCreateRequest.argtypes = [ctypes.POINTER(_Reason)]
            self._kernel.PowerCreateRequest.restype = wintypes.HANDLE
            for call in (self._kernel.PowerSetRequest, self._kernel.PowerClearRequest):
                call.argtypes = [wintypes.HANDLE, ctypes.c_int]
                call.restype = wintypes.BOOL
            self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            self._held: int | None = None

        def take(self) -> None:
            reason = _Reason(0, _SIMPLE_TEXT, REASON)
            handle = self._kernel.PowerCreateRequest(ctypes.byref(reason))
            if handle in (None, _INVALID):
                raise ctypes.WinError(ctypes.get_last_error())
            if not self._kernel.PowerSetRequest(handle, _SYSTEM_REQUIRED):
                error = ctypes.WinError(ctypes.get_last_error())
                self._kernel.CloseHandle(handle)
                raise error
            self._held = handle

        def ended(self) -> str | None:
            return None  # only this process can end it

        def release(self) -> None:
            if self._held is not None:
                self._kernel.PowerClearRequest(self._held, _SYSTEM_REQUIRED)
                self._kernel.CloseHandle(self._held)
                self._held = None


def current() -> Hold:
    if sys.platform == "win32":
        return Windows()
    if sys.platform == "darwin":
        return Program(["caffeinate", "-i", "-w", str(os.getpid())])
    # `cat` ends when its input does, and with it the lock.
    lock = ["systemd-inhibit", "--what=idle", "--mode=block", "--who=TheWorker", f"--why={REASON}"]
    return Program([*lock, "cat"])


class Keeper:
    """Holds while `needed` says so."""

    def __init__(self, needed: Callable[[], bool], hold: Hold | None = None) -> None:
        self.needed = needed
        self.on = False
        self.problem: str | None = None  # why this computer cannot be asked
        self._hold = hold

    @property
    def holding(self) -> bool:
        """Right now, and not only when it was last looked at."""
        return self.on and self._hold is not None and self._hold.ended() is None

    def check(self) -> None:
        wanted = self.needed()
        if self.on and self._hold is not None:
            ended = self._hold.ended()
            if wanted and ended is None:
                self.problem = None  # it lasted since the last look, so it works
                return
            self._hold.release()
            self.on = False
            if ended is not None:
                self._cannot(ended)
        elif wanted:
            self._hold = self._hold or current()
            try:
                self._hold.take()
                self.on = True
            except OSError as error:
                self._cannot(str(error))

    def _cannot(self, why: str) -> None:
        if self.problem is None:
            _log.warning("cannot keep this computer awake: %s", why)
        self.problem = why

    async def keep(self, every_s: float = CHECK_S) -> None:
        """Until it is cancelled."""
        try:
            while True:
                try:
                    self.check()
                except Exception:  # work must not end because of this
                    _log.exception("could not look whether to stay awake")
                await asyncio.sleep(every_s)
        finally:
            if self.on and self._hold is not None:
                self._hold.release()
                self.on = False
