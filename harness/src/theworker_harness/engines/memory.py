"""How much memory programs use, and how much they may.

What counts is the memory that a process has for itself, also when it is written to disk: private
bytes on Windows, anonymous memory and swap on Linux. There a process and its forks share what none
of them has changed, and the quick count takes it once for each. `once=True` counts it one time.
That takes longer, so for a run it is asked for only over the limit, before anything is ended. macOS
says only what is in memory now, with what is shared, and we have no second count that we could try
out: there the sum of a tree with many forks is too high, and it may be ended too early.

There is no hard limit of the operating system above ours. Windows would only refuse the next piece
of memory. A program can swallow that and end with code 0, and nothing would tell us that its work
is not whole.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

FIRST_MB = 8 * 1024
LEAST_MB = 256
_MB = 1024 * 1024

_set: int | None = None


def set_limit(mb: int | None) -> None:
    """What the person chose in config.toml, for this process. None is the first value."""
    global _set
    _set = mb


def limit_mb() -> int:
    """For one program with all that it starts."""
    return default_mb() if _set is None else _set


def default_mb() -> int:
    total = total_mb()
    return FIRST_MB if total is None else min(FIRST_MB, total // 2)


@dataclass(frozen=True)
class One:
    """A process that runs now."""

    pid: int
    parent: int
    name: str


def trees(pid: int) -> list[tuple[str, int]]:
    """What a process has started that still runs: each name, with the MB of it and of all below
    it. A process whose parent has ended is not found."""
    below: dict[int, list[One]] = {}
    for one in processes():
        if one.pid != one.parent:
            below.setdefault(one.parent, []).append(one)

    def used(root: One, seen: set[int]) -> int:
        if root.pid in seen:
            return 0
        seen.add(root.pid)
        return of_process(root.pid, once=True) + sum(used(o, seen) for o in below.get(root.pid, ()))

    return [(one.name, used(one, {pid}) // _MB) for one in below.get(pid, ())]


def in_words(mb: int) -> str:
    return f"{mb} MB" if mb < 1024 else f"{mb / 1024:.1f}".removesuffix(".0") + " GB"


def over(mb: int) -> str:
    """The reason of a run that was ended for this. `core.stream` lets these words through."""
    return f"It used more memory than the limit of {in_words(mb)} and was stopped."


# --- Linux and macOS ------------------------------------------------------------------------------


def of_group(group: int, *, once: bool = False) -> int:
    """Bytes of all processes in a process group. One that left the group is not seen."""
    if sys.platform.startswith("linux"):
        return from_proc(Path("/proc"), group, once=once)
    return from_ps(_ps("-A", "-o", "pgid=,rss="), group)


def _ps(*args: str) -> str:
    return subprocess.run(
        ["/bin/ps", *args],
        env={"LC_ALL": "C"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    ).stdout


def from_proc(proc: Path, group: int, *, once: bool = False) -> int:
    total = 0
    for folder in proc.iterdir():
        if not folder.name.isdigit():
            continue
        try:
            # The name stands in brackets and may hold anything. After it: state, parent, group.
            after = (folder / "stat").read_text("utf-8", "replace").rpartition(")")[2].split()
            if int(after[2]) == group:
                total += _own_kb(folder, once=once) * 1024
        except (OSError, ValueError, IndexError):
            continue  # it has ended
    return total


def _own_kb(folder: Path, *, once: bool) -> int:
    if once:
        with contextlib.suppress(OSError):  # an old kernel, or we may not read it
            parts = _values(folder / "smaps_rollup", "Pss_Anon", "SwapPss")
            if "Pss_Anon" in parts:
                return sum(parts.values())
    values = _values(folder / "status", "RssAnon", "VmRSS", "VmSwap")
    return values.get("RssAnon", values.get("VmRSS", 0)) + values.get("VmSwap", 0)


def _values(file: Path, *names: str) -> dict[str, int]:
    lines = (line.partition(":") for line in file.read_text("utf-8", "replace").splitlines())
    return {name: int(rest.split()[0]) for name, _, rest in lines if name in names}


def from_ps(said: str, group: int) -> int:
    rows = (line.split() for line in said.splitlines())
    return 1024 * sum(
        int(r[1]) for r in rows if len(r) == 2 and r[1].isdigit() and r[0] == str(group)
    )


def listed(said: str, us: int) -> list[One]:
    """Without the `ps` that said it, and without those that have ended and wait for their parent
    to ask how."""
    rows = [r for r in (line.split(None, 3) for line in said.splitlines()) if len(r) == 4]
    every = [One(int(r[0]), int(r[1]), Path(r[3]).name) for r in rows if not r[2].startswith("Z")]
    return [one for one in every if (one.name, one.parent) != ("ps", us)]


# --- Each system ----------------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _QUERY_LIMITED = 0x1000
    _NO_MORE = 18
    _ALL_PROCESSES = 0x2
    _INVALID = ctypes.c_void_p(-1).value

    class _Entry(ctypes.Structure):
        # PROCESSENTRY32W
        _fields_ = (
            ("size", wintypes.DWORD),
            ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD),
            ("heap", ctypes.c_void_p),
            ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD),
            ("priority", wintypes.LONG),
            ("flags", wintypes.DWORD),
            ("file", wintypes.WCHAR * 260),
        )

    class _Counters(ctypes.Structure):
        # PROCESS_MEMORY_COUNTERS_EX
        _fields_ = (
            ("size", wintypes.DWORD),
            ("faults", wintypes.DWORD),
            ("peak_working_set", ctypes.c_size_t),
            ("working_set", ctypes.c_size_t),
            ("pools", ctypes.c_size_t * 4),
            ("pagefile", ctypes.c_size_t),
            ("peak_pagefile", ctypes.c_size_t),
            ("private", ctypes.c_size_t),
        )

    class _Status(ctypes.Structure):
        # MEMORYSTATUSEX
        _fields_ = (
            ("size", wintypes.DWORD),
            ("load", wintypes.DWORD),
            ("total", ctypes.c_ulonglong),
            ("others", ctypes.c_ulonglong * 6),
        )

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _kernel.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    _kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    _kernel.K32GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(_Counters),
        wintypes.DWORD,
    )
    _kernel.GlobalMemoryStatusEx.argtypes = (ctypes.POINTER(_Status),)

    class _Optimize(ctypes.Structure):
        # HEAP_OPTIMIZE_RESOURCES_INFORMATION
        _fields_ = (("version", wintypes.DWORD), ("flags", wintypes.DWORD))

    _OPTIMIZE_RESOURCES = 3
    _kernel.HeapSetInformation.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_size_t,
    )

    def give_back() -> bool:
        """Hand freed memory back to Windows, which keeps more and more of it in reserve for our
        many threads, although we hold no more than before. It takes a few milliseconds, and is
        needed after each run: once in half a minute did not help."""
        how = _Optimize(1, 0)
        size = ctypes.sizeof(how)
        # None: all heaps of this process.
        done = _kernel.HeapSetInformation(None, _OPTIMIZE_RESOURCES, ctypes.byref(how), size)
        return bool(done)

    def total_mb() -> int | None:
        """The memory of this computer, or None if it cannot be found out."""
        status = _Status()
        status.size = ctypes.sizeof(status)
        done = _kernel.GlobalMemoryStatusEx(ctypes.byref(status))
        return int(status.total) // _MB if done else None

    def of_process(pid: int, *, once: bool = False) -> int:
        """Private bytes, never shared. 0 for one that has ended or that we may not look at."""
        handle = _kernel.OpenProcess(_QUERY_LIMITED, False, pid)
        if not handle:
            return 0
        try:
            found = _Counters()
            found.size = ctypes.sizeof(found)
            done = _kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(found), found.size)
            return int(found.private) if done else 0
        finally:
            _kernel.CloseHandle(handle)

    def processes() -> list[One]:
        snapshot = _kernel.CreateToolhelp32Snapshot(_ALL_PROCESSES, 0)
        if snapshot in (None, _INVALID):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = _Entry()
            entry.size = ctypes.sizeof(entry)
            found = []
            more = _kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                found.append(One(int(entry.pid), int(entry.parent), entry.file))
                more = _kernel.Process32NextW(snapshot, ctypes.byref(entry))
            if ctypes.get_last_error() != _NO_MORE:
                raise ctypes.WinError(ctypes.get_last_error())
            return found
        finally:
            _kernel.CloseHandle(snapshot)

else:

    def give_back() -> bool:
        return False

    def total_mb() -> int | None:
        try:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // _MB
        except (ValueError, OSError):
            return None

    def of_process(pid: int, *, once: bool = False) -> int:
        """Bytes that it has for itself. 0 for one that has ended."""
        try:
            if sys.platform.startswith("linux"):
                return _own_kb(Path(f"/proc/{pid}"), once=once) * 1024
            return int(_ps("-o", "rss=", "-p", str(pid)) or 0) * 1024
        except (OSError, ValueError, subprocess.SubprocessError):
            return 0

    def processes() -> list[One]:
        return listed(_ps("-A", "-o", "pid=,ppid=,stat=,comm="), os.getpid())
