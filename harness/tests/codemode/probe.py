"""Looks into the processes of a running worker, as an attacker who took one over would find it."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any

assert sys.platform == "win32"

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_base = ctypes.WinDLL("kernelbase")
_nt = ctypes.WinDLL("ntdll")
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_kernel.GetCurrentProcess.restype = wintypes.HANDLE
_kernel.DuplicateHandle.argtypes = (
    wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE),
    wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
)  # fmt: skip
_kernel.ReadProcessMemory.argtypes = (
    wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
)  # fmt: skip
_kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
_base.CompareObjectHandles.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
_nt.NtQueryInformationProcess.argtypes = (
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p,
)  # fmt: skip


class _Entry(ctypes.Structure):
    _fields_ = (
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t),
        ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD),
        ("priority", wintypes.LONG),
        ("flags", wintypes.DWORD),
        ("name", wintypes.WCHAR * 260),
    )


def tree(pid: int) -> dict[int, str]:
    """`pid` and everything below it, with each program's name."""
    snapshot = _kernel.CreateToolhelp32Snapshot(2, 0)
    entry = _Entry()
    entry.size = ctypes.sizeof(entry)
    seen: list[tuple[int, int, str]] = []
    more = _kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        seen.append((entry.pid, entry.parent, entry.name.lower()))
        more = _kernel.Process32NextW(snapshot, ctypes.byref(entry))
    _kernel.CloseHandle(snapshot)
    found = {p: n for p, _, n in seen if p == pid}
    for _ in range(4):
        found |= {p: n for p, parent, n in seen if parent in found}
    return found


def environment(pid: int) -> list[str]:
    process = _open(pid)
    info = (ctypes.c_void_p * 6)()
    _nt.NtQueryInformationProcess(process, 0, info, ctypes.sizeof(info), None)
    parameters = _number(process, (info[1] or 0) + 0x20)
    at, size = _number(process, parameters + 0x80), _number(process, parameters + 0x3F0)
    raw = _read(process, at, size).decode("utf-16-le", "replace")
    _kernel.CloseHandle(process)
    return [line for line in raw.split("\0\0")[0].split("\0") if line]


def holds(pid: int, handle: int) -> bool:
    """Whether the process has, under the same number, the same object as our `handle`."""
    process = _open(pid)
    copy = wintypes.HANDLE()
    same = False
    if _kernel.DuplicateHandle(
        process, handle, _kernel.GetCurrentProcess(), ctypes.byref(copy), 0, False, 2
    ):
        same = bool(_base.CompareObjectHandles(copy, handle))
        _kernel.CloseHandle(copy)
    _kernel.CloseHandle(process)
    return same


def _open(pid: int) -> Any:
    process = _kernel.OpenProcess(0x0400 | 0x0010 | 0x0040, False, pid)
    assert process, ctypes.get_last_error()
    return process


def _read(process: Any, at: int, size: int) -> bytes:
    buffer = ctypes.create_string_buffer(size)
    assert _kernel.ReadProcessMemory(process, at, buffer, size, None)
    return buffer.raw


def _number(process: Any, at: int) -> int:
    return int.from_bytes(_read(process, at, 8), "little")
