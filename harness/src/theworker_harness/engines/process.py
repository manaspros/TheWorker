"""Child processes: no shell, a clean environment, and a kill that takes the whole tree.

On Windows the child starts suspended, joins a Job Object with kill-on-close, then runs, so
nothing it starts can escape, and the tree also dies if this process dies. That job has no name:
whoever opened it would keep the tree alive. A second job around it does nothing but carry a name,
by which a process can tell that it is in one (`in_a_run`). On POSIX the child leads a new process
group. A POSIX descendant that starts its own session escapes the group.

Every two seconds the memory of the whole tree is added up. Over the limit (memory.py) it is
counted again, with what forks share taken once, and then the tree is ended like one that took too
long. What is taken and given back between two looks goes unnoticed.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from . import memory

LINE_LIMIT = 4_000_000
STDERR_TAIL = 8_000
_CHUNK = 65_536
_POLL_S = 0.05
_LOOK_S = 2.0  # how often the memory is looked at
_DRAIN_S = 2.0

# What a program needs to start, find its user's files and reach the network. Anything not
# listed or asked for is dropped, including keys and the variables of a surrounding agent.
_SYSTEM_VARS = (  # noqa: SIM905 - the words read better than a list
    "PATH PATHEXT SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC TEMP TMP TMPDIR HOME USERPROFILE"
    " HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA PROGRAMFILES PROGRAMFILES(X86)"
    " PROGRAMW6432 COMMONPROGRAMFILES ALLUSERSPROFILE PUBLIC COMPUTERNAME USERNAME"
    " USERDOMAIN USER LOGNAME SHELL LANG LANGUAGE LC_* TERM TZ OS NUMBER_OF_PROCESSORS"
    " PROCESSOR_ARCHITECTURE XDG_* DBUS_SESSION_BUS_ADDRESS SSL_CERT_FILE SSL_CERT_DIR"
    " NODE_EXTRA_CA_CERTS HTTP_PROXY HTTPS_PROXY NO_PROXY ALL_PROXY"
).split()

# They open the stored sign-ins. No child process gets them, whatever it is allowed otherwise.
SECRET_KEY_VARS = ("WORKER_SECRET_KEY", "WORKER_SECRET_KEY_OLD")

_SHIM_TARGET = re.compile(r'"%(?:~dp0|dp0%)\\?([^"%]+\.(?:js|cjs|mjs|exe))"', re.IGNORECASE)


def clean_env(
    allow: Iterable[str] = (),
    extra: Mapping[str, str] | None = None,
    source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The system variables, the names in `allow` (patterns allowed), and `extra`."""
    patterns = [name.upper() for name in (*_SYSTEM_VARS, *allow)]
    kept = {
        name: value
        for name, value in (os.environ if source is None else source).items()
        if any(fnmatchcase(name.upper(), pattern) for pattern in patterns)
    }
    kept.update(extra or {})
    return without_secret_keys(kept)


def without_secret_keys(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """`env`, or this process's own, for a child that needs more than `clean_env` gives."""
    given = os.environ if env is None else env
    return {name: value for name, value in given.items() if name.upper() not in SECRET_KEY_VARS}


def resolve_program(name: str, env: Mapping[str, str]) -> list[str]:
    """The argv prefix that starts `name` without a shell.

    Only absolute PATH entries are searched, so a program planted in the current folder is not
    picked up. A Windows .cmd shim is replaced by what it launches: cmd.exe would re-parse the
    arguments.
    """
    if os.path.dirname(name):
        found = shutil.which(os.path.abspath(name))
    else:
        folders = env.get("PATH", env.get("Path", "")).split(os.pathsep)
        found = next(
            (
                hit
                for folder in folders
                if os.path.isabs(folder) and (hit := shutil.which(os.path.join(folder, name)))
            ),
            None,
        )
    if found is None:
        raise FileNotFoundError(f"{name} is not installed or not on PATH")
    if not found.lower().endswith((".cmd", ".bat")):
        return [found]
    folder = Path(found).parent
    text = Path(found).read_text("utf-8", errors="replace")
    for match in reversed(_SHIM_TARGET.findall(text)):
        target = folder / match.replace("\\", "/")
        if target.name.lower() == "node.exe" or not target.is_file():
            continue
        if target.suffix.lower() == ".exe":
            return [str(target)]
        local_node = folder / "node.exe"
        node = [str(local_node)] if local_node.is_file() else resolve_program("node", env)
        return [*node, str(target)]
    raise FileNotFoundError(
        f"{found} is a batch file we cannot start safely. Set the command to the program it runs."
    )


@dataclass(frozen=True)
class Line:
    text: str
    truncated: bool = False


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x4
    _CREATE_NO_WINDOW = 0x08000000
    _KILL_ON_JOB_CLOSE = 0x2000
    _PROCESS_IDS = 3
    _EXTENDED_LIMITS = 9
    _MORE_DATA = 234
    _PROCESS_ACCESS = 0x0001 | 0x0100 | 0x0800  # terminate, set quota, suspend and resume
    _JOB_QUERY = 0x0004
    _ALREADY_EXISTS = 183
    _MOST_PROCESSES = 65_536

    class _BasicLimits(ctypes.Structure):
        _fields_ = (
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        )

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = (
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_ulonglong * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        )

    class _Pids(ctypes.Structure):
        # JOBOBJECT_BASIC_PROCESS_ID_LIST, with room for more processes than any run should have
        _fields_ = (
            ("assigned", wintypes.DWORD),
            ("listed", wintypes.DWORD),
            ("pids", ctypes.c_size_t * 4096),
        )

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _kernel.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    _kernel.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    _kernel.QueryInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    )
    _kernel.OpenProcess.restype = wintypes.HANDLE
    _kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel.OpenJobObjectW.restype = wintypes.HANDLE
    _kernel.OpenJobObjectW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel.IsProcessInJob.argtypes = (
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.BOOL),
    )
    _kernel.K32EnumProcesses.argtypes = (
        ctypes.POINTER(wintypes.DWORD),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    )
    _ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)

    _SPAWN_FLAGS = _CREATE_SUSPENDED | _CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP

    def _job_name(root: int) -> str:
        return rf"Local\TheWorker.tree.{root}"

    def in_a_run() -> bool:
        """Whether TheWorker started this process, or something above it, through this module.
        A process cannot leave its job, so this also holds when those between have ended. It does
        not hold for one that another program starts on request, such as the task scheduler."""
        pids = (wintypes.DWORD * _MOST_PROCESSES)()
        size = wintypes.DWORD()
        if not _kernel.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(size)):
            return False
        return any(map(_in_tree_of, pids[: size.value // ctypes.sizeof(wintypes.DWORD)]))

    def _in_tree_of(root: int) -> bool:
        job = _kernel.OpenJobObjectW(_JOB_QUERY, False, _job_name(root))
        if not job:
            return False
        try:
            inside = wintypes.BOOL()
            asked = _kernel.IsProcessInJob(_kernel.GetCurrentProcess(), job, ctypes.byref(inside))
            return bool(asked and inside.value)
        finally:
            _kernel.CloseHandle(job)

    class _Tree:
        def __init__(self, pid: int) -> None:
            self._job = _kernel.CreateJobObjectW(None, None)
            ctypes.set_last_error(0)
            self._named = _kernel.CreateJobObjectW(None, _job_name(pid))
            if self._named and ctypes.get_last_error() == _ALREADY_EXISTS:
                # Somebody else's, who could end what is in it.
                _kernel.CloseHandle(self._named)
                self._named = None
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
            process = _kernel.OpenProcess(_PROCESS_ACCESS, False, pid)
            try:
                if self._named and process:
                    # Before the other one, which has to be the inner one. Runs go on without it.
                    _kernel.AssignProcessToJobObject(self._named, process)
                joined = (
                    self._job
                    and process
                    and _kernel.SetInformationJobObject(
                        self._job,
                        _EXTENDED_LIMITS,
                        ctypes.byref(limits),
                        ctypes.sizeof(limits),
                    )
                    and _kernel.AssignProcessToJobObject(self._job, process)
                )
                if not joined or _ntdll.NtResumeProcess(process) != 0:
                    error = ctypes.get_last_error()
                    self.kill()
                    raise OSError(f"could not put the process in a job (Windows error {error})")
            finally:
                if process:
                    _kernel.CloseHandle(process)

        def memory(self, once: bool = False) -> int:
            """Bytes that the whole tree has for itself now. Private bytes are never shared."""
            found = _Pids()
            if not self._job or not (
                self._ask(_PROCESS_IDS, found) or ctypes.get_last_error() == _MORE_DATA
            ):
                return 0
            return sum(map(memory.of_process, found.pids[: found.listed]))

        def peak(self) -> int:
            """The most that the tree had at once, which Windows notes by itself."""
            found = _ExtendedLimits()
            if self._job and self._ask(_EXTENDED_LIMITS, found):
                return int(found.PeakJobMemoryUsed)
            return 0

        def _ask(self, what: int, into: ctypes.Structure) -> bool:
            size = ctypes.sizeof(into)
            return bool(
                _kernel.QueryInformationJobObject(self._job, what, ctypes.byref(into), size, None)
            )

        def kill(self) -> None:
            if self._job:
                _kernel.TerminateJobObject(self._job, 1)
                _kernel.CloseHandle(self._job)
                self._job = None
            if self._named:
                _kernel.CloseHandle(self._named)
                self._named = None

else:
    _SPAWN_FLAGS = 0

    def in_a_run() -> bool:
        """Only Windows can tell."""
        return False

    class _Tree:
        def __init__(self, pid: int) -> None:
            self._group: int | None = pid
            self._start = self._begun()

        def memory(self, once: bool = False) -> int:
            return memory.of_group(self._group, once=once) if self._group is not None else 0

        def peak(self) -> int:
            return 0  # only what was seen

        def kill(self) -> None:
            if self._group is not None and self._begun() in (None, self._start):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(self._group, signal.SIGKILL)
            self._group = None

        def _begun(self) -> int | None:
            """The start of the process that has the id of the group. Linux gives that id to no
            other while anything in the group runs. So another start means that all has ended, and
            that the group with this id now is not ours. macOS would need a program for each look,
            so there it is not compared."""
            if self._group is None or not sys.platform.startswith("linux"):
                return None
            with contextlib.suppress(OSError):
                return memory.start_of(self._group)
            return None


def _pipe[T](stream: T | None) -> T:
    if stream is None:
        raise RuntimeError("the process was started without this pipe")
    return stream


class ChildProcess:
    """One program and everything it starts. Use `async with await ChildProcess.start(...)`."""

    def __init__(
        self,
        process: asyncio.subprocess.Process,
        tree: _Tree,
        prompt: str | None,
        timeout_s: float,
        line_limit: int,
    ) -> None:
        self._process = process
        self._tree = tree
        self._limit = line_limit
        self._stderr = bytearray()
        self.timed_out = False
        self.over_memory = False
        self.limit_mb = memory.limit_mb()
        self.peak_mb: int | None = None  # None if it ended before the first look
        self._watcher = asyncio.create_task(self._watch(timeout_s))
        self._errors = asyncio.create_task(self._drain_errors())
        self._writer = asyncio.create_task(self._write(prompt))

    @classmethod
    async def start(
        cls,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        prompt: str | None = None,
        timeout_s: float,
        line_limit: int = LINE_LIMIT,
    ) -> ChildProcess:
        """`argv[0]` is looked up on the PATH of `env`. The prompt goes to stdin as UTF-8."""
        command = [*resolve_program(argv[0], env), *argv[1:]]
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=cwd,
            env=dict(env),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=_SPAWN_FLAGS,
            start_new_session=sys.platform != "win32",
        )
        try:
            tree = _Tree(process.pid)
        except OSError:
            process.kill()
            raise
        return cls(process, tree, prompt, timeout_s, line_limit)

    @property
    def returncode(self) -> int | None:
        return self._process.returncode

    @property
    def stderr_tail(self) -> str:
        return self._stderr.decode("utf-8", errors="replace").strip()

    def kill(self) -> None:
        self._note_memory(self._tree.peak())
        self._tree.kill()

    def _note_memory(self, used: int) -> None:
        if used:
            self.peak_mb = max(self.peak_mb or 0, used // 2**20)

    async def _used(self, once: bool = False) -> int:
        if sys.platform == "win32":
            return self._tree.memory(once)  # well under a millisecond
        return await asyncio.to_thread(self._tree.memory, once)

    async def _look(self) -> None:
        try:
            used = await self._used()
            if used // 2**20 > self.limit_mb:
                used = await self._used(once=True)
        except (OSError, subprocess.SubprocessError):
            return
        self._note_memory(used)
        if used // 2**20 > self.limit_mb and not self.timed_out:
            self.over_memory = True
            self.kill()

    async def lines(self) -> AsyncIterator[Line]:
        """Stdout, line by line. A line over the limit is cut and marked, and its rest dropped."""
        pending = bytearray()
        dropping = False
        while chunk := await self._read():
            *complete, rest = chunk.split(b"\n")
            for part in complete:
                if not dropping:
                    pending += part
                    yield self._line(pending)
                pending.clear()
                dropping = False
            if not dropping:
                pending += rest
                if len(pending) > self._limit:
                    yield self._line(pending)
                    pending.clear()
                    dropping = True
        if pending and not dropping:
            yield self._line(pending)

    def _line(self, raw: bytearray) -> Line:
        text = bytes(raw[: self._limit]).decode("utf-8", errors="replace").rstrip("\r")
        return Line(text, len(raw) > self._limit)

    async def _read(self) -> bytes:
        read = asyncio.ensure_future(_pipe(self._process.stdout).read(_CHUNK))
        try:
            await asyncio.wait({read, self._watcher}, return_when=asyncio.FIRST_COMPLETED)
            # After the tree is dead, only something that escaped it can hold the pipe open.
            return await asyncio.wait_for(read, _DRAIN_S)
        except TimeoutError:
            return b""
        finally:
            read.cancel()

    async def wait(self) -> int:
        """Wait for the exit (or a limit), kill what is left, and collect stderr."""
        await asyncio.shield(self._watcher)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(self._errors), _DRAIN_S)
        code = self._process.returncode
        return code if code is not None else -1

    async def close(self) -> None:
        self.kill()
        try:
            while await self._read():
                pass
            await self.wait()
        finally:
            for task in (self._watcher, self._errors, self._writer):
                task.cancel()

    async def __aenter__(self) -> ChildProcess:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def _watch(self, timeout_s: float) -> None:
        # Process.wait() also waits for the pipes, which a leftover grandchild keeps open.
        loop = asyncio.get_running_loop()
        deadline, look = loop.time() + timeout_s, loop.time() + _LOOK_S
        while self._process.returncode is None:
            if loop.time() >= deadline and not (self.timed_out or self.over_memory):
                self.timed_out = True
                self.kill()
            if loop.time() >= look and not (self.timed_out or self.over_memory):
                await self._look()
                look = loop.time() + _LOOK_S
            await asyncio.sleep(_POLL_S)
        self.kill()

    async def _drain_errors(self) -> None:
        stderr = _pipe(self._process.stderr)
        while chunk := await stderr.read(_CHUNK):
            self._stderr += chunk
            del self._stderr[:-STDERR_TAIL]

    async def _write(self, prompt: str | None) -> None:
        stdin = _pipe(self._process.stdin)
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            if prompt:
                stdin.write(prompt.encode("utf-8", errors="replace"))
                await stdin.drain()
            stdin.close()


async def ask(
    argv: Sequence[str], env: Mapping[str, str], timeout_s: float = 30
) -> tuple[int, str]:
    """Exit code and combined output of a short command such as `--version`. After the time limit
    it raises `TimeoutExpired`, also when something that the command started still runs."""
    async with await ChildProcess.start(
        argv, cwd=Path.cwd(), env=env, timeout_s=timeout_s
    ) as child:
        said = [line.text async for line in child.lines()]
        code = await child.wait()
        if child.timed_out:
            raise subprocess.TimeoutExpired(list(argv), timeout_s)
        if child.over_memory:
            raise OSError(memory.over(child.limit_mb))
        return code, "\n".join([*said, child.stderr_tail]).strip()


def output_of(
    argv: Sequence[str], env: Mapping[str, str], timeout_s: float = 30
) -> tuple[int, str]:
    """`ask` for a caller that waits. It may be inside an event loop, so this gets its own."""
    with ThreadPoolExecutor(1, "ask") as pool:
        return pool.submit(asyncio.run, ask(argv, env, timeout_s)).result()
