"""Does TheWorker itself grow when it runs for a long time?

The real loop (`serve`) works through many tasks in this process. The programs it starts are
stand-ins: no model is called, nothing is paid and nothing leaves this computer. A third of the runs
are Claude Code's adapter with a tool call that returns 1 MB, a third a command that prints 1 MB,
and a third the built-in loop with a scripted model that writes and reads a file. Every fourth run
breaks: half way, or with an error at the end.

After each run the private memory of this process is noted. What counts is the median of runs 950
to 1,000 against that of runs 50 to 100. At the end no program may be left that we or one of
them started, also when its own parent has ended, and the number of open handles must be back to
what it was after the first runs.

`uv run python -m bench.steady` takes several minutes. `--trace` says which lines hold more memory
at the end than at run 100; it makes the run slow, and its sizes do not count.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import tracemalloc
from collections.abc import AsyncGenerator, Sequence
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from statistics import median

from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.core import tasks, tick
from theworker_harness.engines import memory, process
from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Reply
from theworker_harness.types import Contract, Engine, FileCheck, TextDelta, ToolSpec, Usage

ENGINES = ("claude", "print", "native")
BREAKS = 4  # one run of so many
AT_ONCE = 4  # runs
OPEN = 8  # tasks
ALLOWED = 0.10

_CLAUDE = """
import json, pathlib, sys
if sys.argv[1:2] == ["auth"]:
    sys.exit(print('{"loggedIn": true}'))
if "--version" in sys.argv:
    sys.exit(print("2.1.358 (stand-in)"))
goal = sys.stdin.buffer.read().decode()
def say(kind, **rest):
    print(json.dumps({"type": kind, "session_id": "s", **rest}), flush=True)
def told(role, *content):
    say(role, message={"id": "m", "role": role, "content": list(content)})
say("system", subtype="init", model="stand-in")
told("assistant", {"type": "tool_use", "id": "t", "name": "Read", "input": {"file_path": "big"}})
told("user", {"type": "tool_result", "tool_use_id": "t", "content": "0123456789abcde " * 65536})
if "break" in goal:
    sys.stderr.write("broken " * 20000)
    sys.exit(3)
pathlib.Path("done.txt").write_text("x")
told("assistant", {"type": "text", "text": "I wrote it."})
say("result", subtype="success", is_error=False, result="I wrote it.", total_cost_usd=0.001,
    usage={"input_tokens": 100, "output_tokens": 10})
"""
_PRINT = """
import pathlib, sys
goal = sys.stdin.buffer.read().decode()
for _ in range(1024):
    print("0123456789abcde " * 64)
if "break" in goal:
    sys.exit("broken")
pathlib.Path("done.txt").write_text("x")
"""


class Model:
    """Writes a file of 100 kB, reads it, and says that it is done. Or it breaks half way."""

    name = "scripted"
    priced = True

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        turn = sum(m.role == "agent" for m in messages)
        used = Usage(100, 0, 10)
        if turn == 2 and "break" in messages[0].text:
            raise RuntimeError("broken")
        if turn == 0:
            args = {"path": "done.txt", "text": "0123456789abcde\n" * 6400}
            call = ToolCall("w", "write_file", args)
        elif turn == 1:
            call = ToolCall("r", "read_file", {"path": "done.txt"})
        else:
            yield TextDelta("I wrote it.")
            yield Reply(Message("agent", "I wrote it."), "end", used, 100)
            return
        yield Reply(Message("agent", calls=(call,)), "tools", used, 100)


@dataclass
class Found:
    """What was measured. Sizes are private bytes in MB."""

    runs: int
    early_mb: float
    late_mb: float
    growth: float
    handles: tuple[int, int]
    children_left: int
    ended: dict[str, int] = field(default_factory=dict)
    every_50: list[float] = field(default_factory=list)
    system: str = ""

    @property
    def holds(self) -> bool:
        return self.growth <= ALLOWED and self.children_left == 0 and self.handles_back

    @property
    def handles_back(self) -> bool:
        return self.handles[1] <= self.handles[0] * 1.1 + 5


def handles() -> int:
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.GetProcessHandleCount.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        count = ctypes.c_ulong()
        if not kernel.GetProcessHandleCount(kernel.GetCurrentProcess(), ctypes.byref(count)):
            raise ctypes.WinError(ctypes.get_last_error())
        return count.value
    return len(os.listdir("/dev/fd"))


if sys.platform == "win32":

    @cache
    def _family() -> int:
        """A job around this process. What it starts from now on is in it, whoever has ended."""
        kernel = process._kernel
        job = kernel.CreateJobObjectW(None, None)
        if not job or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(job)

    def started() -> set[int]:
        """The programs that this process and those below it have started and that still run."""
        found = process._Pids()
        if not process._kernel.QueryInformationJobObject(
            _family(), process._PROCESS_IDS, ctypes.byref(found), ctypes.sizeof(found), None
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return set(found.pids[: found.listed]) - {os.getpid()}

else:

    @cache
    def _family() -> None:
        """Linux gives us the programs whose parent has ended. macOS cannot, so there they are
        missed."""
        if sys.platform.startswith("linux"):
            adopt = 36  # PR_SET_CHILD_SUBREAPER
            if ctypes.CDLL(None, use_errno=True).prctl(adopt, 1, 0, 0, 0):
                raise OSError(ctypes.get_errno(), "prctl")

    def started() -> set[int]:
        """The programs that this process and those below it have started and that still run."""
        _family()
        ours, every = {os.getpid()}, memory.processes()
        while more := {p.pid for p in every if p.parent in ours} - ours:
            ours |= more
        return ours - {os.getpid()}


async def _left(before: set[int]) -> int:
    """How many still run. A program that was just ended may take a moment."""
    for _ in range(50):
        if not started() - before:
            break
        await asyncio.sleep(0.1)
    return len(started() - before)


def _engines(home: Home, folder: Path) -> dict[str, Engine]:
    argv = {}
    for name, code in (("claude", _CLAUDE), ("print", _PRINT)):
        path = folder / f"{name}.py"
        path.write_text(code, "utf-8")
        # Not the program of the virtual environment, which on Windows only starts this one.
        argv[name] = (getattr(sys, "_base_executable", sys.executable), "-I", "-S", str(path))
    return {
        "claude": ClaudeEngine(home, command=argv["claude"]),
        "print": CommandEngine("print", CommandSpec(argv=argv["print"])),
        "native": NativeEngine(home, Model()),
    }


def _add(home: Home, folder: Path, number: int) -> tuple[str, Path]:
    place = folder / "work" / str(number)
    place.mkdir(parents=True)
    goal = f"{'break' if number % BREAKS == 3 else 'write'} number {number}"
    contract = Contract(checks=[FileCheck(path="done.txt")])
    engine = ENGINES[number % len(ENGINES)]
    task_id = tasks.create(
        home, home.owner, goal, place, contract=contract, access="workspace_write", engine=engine
    )
    return task_id, place


def _no_waiting_for_the_disk(home: Home) -> None:
    """Each commit waits until the disk has it, which is most of the time of a run here. It has
    nothing to do with memory."""
    connection = home.db._connection

    def quick() -> sqlite3.Connection:
        conn = connection()
        if not conn.in_transaction:
            conn.execute("PRAGMA synchronous=OFF")
        return conn

    home.db._connection = quick  # type: ignore[method-assign]


async def measure(folder: Path, runs: int, *, trace: bool = False, quiet: bool = False) -> Found:
    before = started()
    home = Home.open(folder / "home")
    _no_waiting_for_the_disk(home)
    engines = _engines(home, folder)
    stop = asyncio.Event()
    serving = asyncio.create_task(tick.serve(home, engines, stop, AT_ONCE))
    sizes: list[float] = []
    waiting: dict[str, Path] = {}
    added, first_handles = 0, 0
    snapshot = None
    settled = min(50, runs // 2)
    try:
        while len(sizes) < runs:
            while len(waiting) < OPEN and added < runs:
                task_id, place = _add(home, folder, added)
                waiting[task_id] = place
                added += 1
            await asyncio.sleep(0.02)
            if serving.done():
                serving.result()
                raise RuntimeError("the loop ended early")
            for task_id, place in list(waiting.items()):
                row = home.db.read().execute(
                    "SELECT status FROM runs WHERE task_id = ? AND ended_at IS NOT NULL", (task_id,)
                )
                task = tasks.get(home, home.owner, task_id)
                if row.fetchone() is None:
                    if task.status == "waiting_on":
                        raise RuntimeError(f"nothing starts it: {task.waiting_on}")
                    continue
                if task.status == "running":
                    continue
                if task.open:  # it broke, and would be tried again later
                    tasks.cancel(home, home.owner, task_id)
                del waiting[task_id]
                shutil.rmtree(place, ignore_errors=True)
                sizes.append(memory.of_process(os.getpid()) / 2**20)
                if len(sizes) == settled:
                    first_handles = handles()
                if trace and len(sizes) == 100:
                    tracemalloc.start(8)
                    snapshot = tracemalloc.take_snapshot()
                if not quiet and len(sizes) % 50 == 0:
                    size = median(sizes[-50:])
                    print(f"{len(sizes):5} runs  {size:7.1f} MB  {handles()} handles", flush=True)
    finally:
        if snapshot is not None:
            for line in tracemalloc.take_snapshot().compare_to(snapshot, "traceback")[:12]:
                print(line, *line.traceback.format(), sep="\n")
        stop.set()
        await serving
    ended = {
        r["status"]: r["n"]
        for r in home.db.read().execute("SELECT status, count(*) AS n FROM runs GROUP BY status")
    }
    early, late = median(sizes[settled : settled * 2]), median(sizes[-settled:])
    return Found(
        runs=len(sizes),
        early_mb=round(early, 1),
        late_mb=round(late, 1),
        growth=round(late / early - 1, 4),
        handles=(first_handles, handles()),
        children_left=await _left(before),
        ended=ended,
        every_50=[round(median(sizes[at : at + 50]), 1) for at in range(0, len(sizes), 50)],
        system=f"{platform.system()} {platform.release()}, Python {platform.python_version()}",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=1000)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--store", type=Path, help="write what was found to this file")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        found = asyncio.run(measure(Path(folder), args.runs, trace=args.trace))
    text = json.dumps(asdict(found) | {"holds": found.holds}, indent=1)
    print(text)
    if args.store:
        args.store.write_text(text + "\n", "utf-8", newline="\n")
    return 0 if found.holds else 1


if __name__ == "__main__":
    sys.exit(main())
