"""The limit on the memory of a program and all that it starts."""

from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from engine_support import collect, finish_of, pid_alive
from test_engines_adapters import Fake

from theworker_harness.core import tasks, tick
from theworker_harness.engines import memory, process, registry
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.engines.process import ChildProcess, clean_env
from theworker_harness.home import Home
from theworker_harness.types import Usage

pytest_plugins = ("test_engines_adapters",)

MB = 1024 * 1024
# Its child takes the memory and keeps it. The program itself stays small and would end well.
HOG = (
    "import pathlib, subprocess, sys, time\n"
    "take = 'import time; held = bytearray(b\"x\") * ({mb} << 20); time.sleep(60)'\n"
    "child = subprocess.Popen([sys.executable, '-c', take])\n"
    "pathlib.Path('pid').write_text(str(child.pid))\n"
    "print('ready', flush=True)\n"
    "time.sleep({wait})\n"
)


@pytest.fixture(autouse=True)
def limit(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(process, "_LOOK_S", 0.1)
    memory.set_limit(200)
    yield
    memory.set_limit(None)


async def start(code: str, folder: Path) -> ChildProcess:
    argv = [sys.executable, "-c", code]
    return await ChildProcess.start(argv, cwd=folder, env=clean_env(), timeout_s=40)


async def test_HF11_a_child_of_a_child_over_the_limit_ends_the_tree(tmp_path: Path) -> None:
    async with await start(HOG.format(mb=400, wait=30), tmp_path) as child:
        assert [line.text async for line in child.lines()] == ["ready"]
        assert await child.wait() != 0
        assert child.over_memory
        assert not child.timed_out
        assert child.peak_mb is not None
        assert child.peak_mb > 200
    pid = int((tmp_path / "pid").read_text())
    for _ in range(100):
        if not pid_alive(pid):
            return
        await asyncio.sleep(0.02)
    pytest.fail("the child of the child still runs")


async def test_a_program_under_the_limit_is_left_alone(tmp_path: Path) -> None:
    async with await start(HOG.format(mb=60, wait=1), tmp_path) as child:
        assert await child.wait() == 0
        assert not child.over_memory
        assert child.peak_mb is not None
        assert 60 < child.peak_mb < 200


async def test_HF11_what_the_engine_had_said_is_kept_and_it_is_no_good_run(fake: Fake) -> None:
    """The stream holds a good result with its usage. The program then goes over the limit."""
    fake.replay("claude_tools")
    async with asyncio.timeout(30):
        events = await collect(fake.engine("claude", "hog").run(fake.request()))
    finished = finish_of(events)
    assert finished.status == "error"
    assert finished.over_memory
    assert finished.error == "It used more memory than the limit of 200 MB and was stopped."
    assert finished.text == "BLUEBIRD-7"
    assert finished.usage == Usage(6 + 7344 + 14020, 14020, 364)
    assert finished.cost_microusd is not None
    assert (finished.peak_mb or 0) > 200
    assert len(events) > 5
    assert await fake.gone()


async def test_the_peak_of_a_good_run_is_kept_too(fake: Fake) -> None:
    fake.replay("claude_tools")
    finished = finish_of(await collect(fake.engine("claude", "slow").run(fake.request())))
    assert (finished.status, finished.over_memory) == ("ok", False)
    assert finished.peak_mb is not None


async def test_what_a_process_has_started_can_be_listed(tmp_path: Path) -> None:
    async with await start(HOG.format(mb=60, wait=30), tmp_path) as child:
        async for _ in child.lines():
            break
        for _ in range(100):
            found = [mb for name, mb in memory.trees(os.getpid()) if name.startswith("python")]
            if max(found, default=0) > 60:  # with the child of the child
                return
            await asyncio.sleep(0.05)
        pytest.fail(f"not found: {found}")


def test_a_stranger_under_an_id_that_is_used_again_is_not_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows keeps the id of a parent that has ended, and another process may get that id."""
    us = os.getpid()
    begun = {us: 100, 71: 100, 72: 150, 73: 50, 74: 120, 75: 90}
    monkeypatch.setattr(
        memory,
        "processes",
        lambda: [
            memory.One(us, 1, "worker"),
            memory.One(71, us, "at once"),
            memory.One(72, us, "later"),
            memory.One(73, us, "older than us"),
            memory.One(74, 72, "older than its parent"),
            memory.One(75, 71, "older too"),
            memory.One(76, us, "not for us to see"),
            memory.One(77, us, "ended meanwhile"),
        ],
    )

    def start_of(pid: int) -> int | None:
        if pid == 76:
            raise PermissionError
        return begun.get(pid)

    monkeypatch.setattr(memory, "start_of", start_of)
    monkeypatch.setattr(memory, "of_process", lambda pid, once=False: pid * MB)
    assert memory.trees(us) == [("at once", 71), ("later", 72)]


def test_the_start_of_a_process_tells_it_from_another() -> None:
    ours = memory.start_of(os.getpid())
    assert ours is not None
    assert memory.start_of(os.getpid()) == ours
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        begun = memory.start_of(child.pid)
        assert begun is not None
        assert begun > ours
    finally:
        child.communicate(b"\n")
    assert memory.start_of(child.pid) is None


def test_the_start_from_proc_and_from_ps(tmp_path: Path) -> None:
    after = " ".join(str(n) for n in range(4, 53))
    (tmp_path / "stat").write_text(f"7 (a) b) S {after}", "utf-8")
    assert memory.start_in(tmp_path / "stat") == 22
    (tmp_path / "stat").write_text(f"7 (a) b) Z {after}", "utf-8")
    assert memory.start_in(tmp_path / "stat") is None, "it has ended"
    assert memory.start_in(tmp_path / "gone") is None
    first = memory.start_said("S+   Sun Dec 27 00:08:55 2026\n")
    assert first is not None
    assert memory.start_said("S+   Sun Dec 27 00:09:55 2026\n") == first + 60
    assert memory.start_said("Z+   Sun Dec 27 00:08:55 2026\n") is None
    assert memory.start_said("") is None


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="elsewhere nothing goes by id")
def test_a_group_is_not_ended_when_its_id_belongs_to_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    child = subprocess.Popen(
        [sys.executable, "-c", "input()"], stdin=subprocess.PIPE, start_new_session=True
    )
    try:
        first, second = process._Tree(child.pid), process._Tree(child.pid)
        with monkeypatch.context() as patched:
            patched.setattr(memory, "start_of", lambda pid: 1)
            first.kill()
        with pytest.raises(subprocess.TimeoutExpired):
            child.wait(0.5)
        second.kill()
        assert child.wait(5) == -9
    finally:
        child.kill()
        child.communicate()


# --- the setting ----------------------------------------------------------------------------------


def test_the_first_value_is_the_smaller_of_8_gb_and_half(monkeypatch: pytest.MonkeyPatch) -> None:
    memory.set_limit(None)
    for total, wanted in [(64, 8192), (16, 8192), (12, 6144), (4, 2048)]:
        monkeypatch.setattr(memory, "total_mb", lambda total=total: total * 1024)
        assert memory.limit_mb() == wanted
    monkeypatch.setattr(memory, "total_mb", lambda: None)  # it cannot be found out
    assert memory.limit_mb() == 8192


def test_the_person_sets_it_in_the_config(home: Home) -> None:
    home.config_file.write_text("[limits]\nmemory_gb = 1.5\n", "utf-8")
    registry.load(home)
    assert memory.limit_mb() == 1536
    home.config_file.write_text("", "utf-8")
    registry.load(home)
    assert memory.limit_mb() == memory.default_mb()
    for wrong in ('memory_gb = "much"', "memory_gb = 0.1", "memory_gb = true", "memory = 4"):
        home.config_file.write_text(f"[limits]\n{wrong}\n", "utf-8")
        with pytest.raises(registry.ConfigError, match="limits"):
            registry.load(home)


# --- the readers, each as far as this computer allows ---------------------------------------------


def test_the_size_of_a_known_process() -> None:
    before = memory.of_process(os.getpid()) // MB
    held = bytearray(b"x") * (80 * MB)
    after = memory.of_process(os.getpid()) // MB
    assert 70 <= after - before <= 120
    del held


async def test_HF11_each_ended_run_gives_freed_memory_back(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert memory.give_back() is (sys.platform == "win32")  # elsewhere there is nothing to call
    called: list[int] = []
    monkeypatch.setattr(memory, "give_back", lambda: called.append(1))
    await tick.tick(home, {})
    assert called == []
    tasks.create(home, home.owner, "Do it", workspace, engine="say")
    say = CommandEngine("say", CommandSpec(argv=(sys.executable, "-c", "print('done')")))
    await tick.tick(home, {"say": say})
    assert called


def test_a_process_group_from_proc(tmp_path: Path) -> None:
    """The folder is made here, so that this is tried on every system."""

    def one(pid: int, group: int, status: str, name: str = "node") -> None:
        folder = tmp_path / str(pid)
        folder.mkdir()
        (folder / "stat").write_text(f"{pid} ({name}) S 1 {group} {group} 0 -1 4194304", "utf-8")
        (folder / "status").write_text(status, "utf-8")

    one(10, 10, "Name:\tnode\nVmRSS:\t 900 kB\nRssAnon:\t  500 kB\nVmSwap:\t 20 kB\n")
    one(11, 10, "Name:\tx\nVmRSS:\t  300 kB\n", name="a) S 1 99 (b")
    one(12, 12, "Name:\tother\nRssAnon:\t  7000 kB\n")
    (tmp_path / "13").mkdir()  # it ended while we looked
    (tmp_path / "self").mkdir()
    assert memory.from_proc(tmp_path, 10) == (520 + 300) * 1024
    assert memory.from_proc(tmp_path, 99) == 0


def test_HF11_memory_that_forks_share_counts_once(tmp_path: Path) -> None:
    """Forks that do nothing. `status` shows all that they share for each of them."""

    def one(pid: int, status: int, rollup: str | None) -> None:
        folder = tmp_path / str(pid)
        folder.mkdir()
        (folder / "stat").write_text(f"{pid} (node) S 1 10 10 0 -1 4194304", "utf-8")
        (folder / "status").write_text(f"RssAnon:\t {status} kB\nVmSwap:\t 40 kB\n", "utf-8")
        if rollup is not None:
            (folder / "smaps_rollup").write_text(rollup, "utf-8")

    said = (
        "5583-7ffd ---p 00000000 00:00 0 [rollup]\nPss: 900 kB\nPss_Anon: 100 kB\nSwapPss: 10 kB\n"
    )
    for pid in (10, 11, 12):
        one(pid, 300, said)
    assert memory.from_proc(tmp_path, 10) == 3 * 340 * 1024
    assert memory.from_proc(tmp_path, 10, once=True) == 3 * 110 * 1024
    one(13, 700, None)  # an old kernel, or we may not read it: then all of it counts
    one(14, 500, "Pss: 900 kB\n")
    assert memory.from_proc(tmp_path, 10, once=True) == (3 * 110 + 740 + 540) * 1024


@pytest.mark.parametrize(("really", "ended"), [(100, False), (300, True)])
async def test_HF11_over_the_limit_it_is_counted_again_before_anything_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, really: int, ended: bool
) -> None:
    async with await start("import time; time.sleep(1)", tmp_path) as child:
        sizes = {False: 2760 * MB, True: really * MB}
        monkeypatch.setattr(child._tree, "memory", lambda once=False: sizes[once])
        monkeypatch.setattr(child._tree, "peak", lambda: 0)
        assert (await child.wait() != 0) is ended
        assert child.over_memory is ended
        assert child.peak_mb == really


def test_a_process_group_from_ps() -> None:
    said = "  PGID    RSS\n   10   500\n   10  1500\n   12  9000\n garbage\n"
    assert memory.from_ps(said, 10) == 2000 * 1024
    assert memory.from_ps("", 10) == 0


def test_processes_from_ps_without_ended_ones_and_without_itself() -> None:
    said = (
        "    1     0 Ss   /sbin/launchd\n  447     1 S+   python3\n  511   447 Z+   sleep\n"
        "  512   447 R    /bin/ps\n  513     1 R    ps\n  600   447 S    My App\n garbage\n"
    )
    assert memory.listed(said, 447) == [
        memory.One(1, 0, "launchd"),
        memory.One(447, 1, "python3"),
        memory.One(513, 1, "ps"),
        memory.One(600, 447, "My App"),
    ]


@pytest.mark.skipif(sys.platform == "win32", reason="a process group is not a Windows thing")
def test_a_real_process_group() -> None:
    code = "import time; held = bytearray(b'x') * (80 << 20); print(1, flush=True); time.sleep(30)"
    child = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, start_new_session=True
    )
    try:
        assert child.stdout is not None
        child.stdout.readline()
        assert 80 * MB < memory.of_group(child.pid) < 200 * MB
    finally:
        with contextlib.suppress(ProcessLookupError):
            child.kill()
        child.wait()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="only Linux can tell")
def test_HF11_real_forks_that_do_nothing_count_once() -> None:
    code = (
        "import os, time\nheld = bytearray(b'x') * (100 << 20)\n"
        "for _ in range(5):\n    if not os.fork():\n        time.sleep(30)\n        os._exit(0)\n"
        "print(1, flush=True); time.sleep(30)"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, start_new_session=True
    )
    try:
        assert child.stdout is not None
        child.stdout.readline()
        assert memory.of_group(child.pid) > 600 * MB
        assert 100 * MB < memory.of_group(child.pid, once=True) < 160 * MB
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, 9)  # type: ignore[attr-defined,unused-ignore]
        child.wait()
