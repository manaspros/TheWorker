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

import calendar
import contextlib
import os
import subprocess
import sys
import time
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
    named: dict[int, list[One]] = {}
    for one in processes():
        if one.pid != one.parent:
            named.setdefault(one.parent, []).append(one)

    def below(parent: int, since: int) -> list[tuple[One, int]]:
        """Windows keeps the id of a parent that has ended. Another process that gets this id did
        not start what is older than itself."""
        found = []
        for one in named.get(parent, ()):
            with contextlib.suppress(OSError):  # one that we may not look at is not ours
                began = start_of(one.pid)
                if began is not None and began >= since:
                    found.append((one, began))
        return found

    def used(root: int, since: int) -> int:
        # Each is at least as old as what it started, and has one parent, so this ends.
        return of_process(root, once=True) + sum(used(o.pid, b) for o, b in below(root, since))

    first = start_of(pid)
    if first is None:
        return []
    return [(one.name, used(one.pid, began) // _MB) for one, began in below(pid, first)]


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


def start_in(stat: Path) -> int | None:
    """When the process of this /proc/<pid>/stat was started, in ticks since the computer was."""
    try:
        after = stat.read_text("utf-8", "replace").rpartition(")")[2].split()
        return None if after[0] == "Z" else int(after[19])
    except (FileNotFoundError, ProcessLookupError, IndexError, ValueError):
        return None


def start_said(said: str) -> int | None:
    """The same from `ps -o stat=,lstart=`, in seconds."""
    state, _, when = said.strip().partition(" ")
    if not when or state.startswith("Z"):
        return None
    with contextlib.suppress(ValueError):
        return calendar.timegm(time.strptime(when.strip(), "%a %b %d %H:%M:%S %Y"))
    return None


# --- Each system ----------------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _QUERY_LIMITED, _SYNCHRONIZE = 0x1000, 0x00100000
    _NO_SUCH_PROCESS = 87  # ERROR_INVALID_PARAMETER
    _ENDED, _RUNS = 0, 0x102  # what WaitForSingleObject says
    _NO_MORE = 18
    _ALL_PROCESSES = 0x2
    _INVALID = ctypes.c_void_p(-1).value
    _QUERY, _READ = 0x400, 0x10
    _PARTIAL = 299  # ERROR_PARTIAL_COPY: its list of modules is not set up yet
    _STUCK = 5 * 10_000_000  # 5 s in the units of a file time
    _TO_1970 = 116_444_736_000_000_000
    _TICKS = 500_000  # 50 ms: Windows may book a clock tick or two for making a process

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
    _kernel.WaitForSingleObject.restype = wintypes.DWORD
    _kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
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
    _kernel.K32EnumProcessModules.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.HMODULE),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    )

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

    def start_of(pid: int) -> int | None:
        """When the process that has this id now was started. None if none runs. An id is used
        again, and only both together say which process is meant."""
        handle = _kernel.OpenProcess(_QUERY_LIMITED | _SYNCHRONIZE, False, pid)
        if not handle:
            if ctypes.get_last_error() == _NO_SUCH_PROCESS:
                return None
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            # An ended process stays visible for as long as somebody holds a handle to it.
            said = _kernel.WaitForSingleObject(handle, 0)
            if said == _ENDED:
                return None
            made, *others = (wintypes.FILETIME() for _ in range(4))
            if said != _RUNS or not _kernel.GetProcessTimes(
                handle, ctypes.byref(made), *map(ctypes.byref, others)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return int(made.dwHighDateTime) << 32 | int(made.dwLowDateTime)
        finally:
            _kernel.CloseHandle(handle)

    def never_ran(pid: int) -> bool:
        """A process that Windows made and nobody started: whoever makes one starts it a moment
        later, and if it died in that moment, the process stays paused for ever. It is certain
        only of one that is some seconds old, has run no code of its own and has loaded nothing."""
        if sys.maxsize < 2**32:
            return False  # a 32-bit program cannot list a 64-bit one and gets the same answer
        handle = _kernel.OpenProcess(_QUERY | _READ, False, pid)
        if not handle:
            return False
        try:
            made, ended, system, user = (wintypes.FILETIME() for _ in range(4))
            times = map(ctypes.byref, (made, ended, system, user))
            if not _kernel.GetProcessTimes(handle, *times):
                return False
            used = [int(t.dwHighDateTime) << 32 | int(t.dwLowDateTime) for t in (user, system)]
            if used[0] or used[1] > _TICKS:
                return False
            born = int(made.dwHighDateTime) << 32 | int(made.dwLowDateTime)
            if time.time_ns() // 100 + _TO_1970 - born < _STUCK:
                return False
            module, needed = wintypes.HMODULE(), wintypes.DWORD()
            size = ctypes.sizeof(module)
            if _kernel.K32EnumProcessModules(
                handle, ctypes.byref(module), size, ctypes.byref(needed)
            ):
                return False
            return ctypes.get_last_error() == _PARTIAL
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

    def start_of(pid: int) -> int | None:
        """When the process that has this id now was started. None if none runs. An id is used
        again, and only both together say which process is meant."""
        if sys.platform.startswith("linux"):
            return start_in(Path(f"/proc/{pid}/stat"))
        return start_said(_ps("-o", "stat=,lstart=", "-p", str(pid)))

    def processes() -> list[One]:
        return listed(_ps("-A", "-o", "pid=,ppid=,stat=,comm="), os.getpid())
