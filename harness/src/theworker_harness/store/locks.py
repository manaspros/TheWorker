"""A lock between processes that the operating system releases when its holder dies."""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

_RETRY_S = 0.05

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _AT_ONCE = 0x1  # it fails, and does not wait

    class _Start(ctypes.Structure):  # OVERLAPPED: all zeros, for the first byte
        _fields_ = (
            ("internal", ctypes.c_void_p),
            ("internal_high", ctypes.c_void_p),
            ("offset", wintypes.DWORD),
            ("offset_high", wintypes.DWORD),
            ("event", wintypes.HANDLE),
        )

    _kernel.LockFileEx.argtypes = [
        wintypes.HANDLE,
        *[wintypes.DWORD] * 4,
        ctypes.POINTER(_Start),
    ]
    _kernel.LockFileEx.restype = wintypes.BOOL

    def _try(file: IO[bytes], shared: bool) -> None:
        file.seek(0)
        if not shared:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            return
        handle = msvcrt.get_osfhandle(file.fileno())
        if not _kernel.LockFileEx(handle, _AT_ONCE, 0, 1, 0, ctypes.byref(_Start())):
            raise ctypes.WinError(ctypes.get_last_error())

    def _release(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try(file: IO[bytes], shared: bool) -> None:
        fcntl.flock(file, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)

    def _release(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)


@contextmanager
def held(path: Path, timeout_s: float = 300, *, shared: bool = False) -> Iterator[None]:
    """Blocks the calling thread until the lock is free. Several can hold a `shared` one at once,
    and nobody can hold it alone then."""
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    with path.open("ab") as file:
        while True:
            try:
                _try(file, shared)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{path.name} has been locked for too long") from None
                time.sleep(_RETRY_S)
        try:
            yield
        finally:
            _release(file)
