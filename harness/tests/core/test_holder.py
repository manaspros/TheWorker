"""HL02: whether the worker that holds a task has certainly ended. Real processes throughout."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest

from theworker_harness.core import holder

windows = pytest.mark.skipif(sys.platform != "win32", reason="elsewhere only the lease decides")

SAY = "import sys; from theworker_harness.core import holder; print(holder.new_name(), flush=True);"
STAY = f"{SAY} sys.stdin.read()"
# Its child does not end with it, as `git` would not.
WITH_CHILD = (
    f"{SAY} import subprocess;"
    " c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
    " print(c.pid, flush=True); sys.stdin.read()"
)


@contextmanager
def process(code: str) -> Iterator[subprocess.Popen[str]]:
    # Without the launcher of a virtual environment, which would be the one that is killed.
    program = getattr(sys, "_base_executable", sys.executable)
    made = subprocess.Popen(
        [program, "-c", code],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
    )  # fmt: skip
    try:
        yield made
    finally:
        made.kill()
        made.communicate()


def line(made: subprocess.Popen[str]) -> str:
    assert made.stdout is not None
    return made.stdout.readline().strip()


def soon(check: Callable[[], bool]) -> bool:
    end = time.monotonic() + 5
    while not (found := check()) and time.monotonic() < end:
        time.sleep(0.02)
    return found


@windows
def test_HL02_a_living_worker_is_never_dead_and_a_killed_one_is_soon() -> None:
    assert not holder.is_dead(holder.new_name()), "this very process"
    with process(STAY) as made:
        name = line(made)
        assert name.split("-")[1] == str(made.pid)
        for _ in range(20):
            assert not holder.is_dead(name)
        made.kill()
        # `made` still holds a handle, so Windows still knows the id of the ended process.
        assert soon(lambda: holder.is_dead(name))


@windows
def test_HL02_an_id_that_is_used_again_is_another_process() -> None:
    with process(STAY) as made:
        computer, pid, started, rest = line(made).split("-")
        before = f"{computer}-{pid}-{int(started) - 1}-{rest}"
        assert holder.is_dead(before), "the one that had this id before"
        assert not holder.is_dead(f"{computer}-{pid}-{started}-{rest}")


@windows
def test_HL02_what_a_dead_worker_started_must_have_ended_too() -> None:
    with process(WITH_CHILD) as made:
        name, child = line(made), int(line(made))
        made.kill()
        made.wait()
        try:
            for _ in range(20):
                assert not holder.is_dead(name)
                time.sleep(0.01)
        finally:
            os.kill(child, 9)
        # The launcher of a virtual environment may stand between: then its child is ending too.
        assert soon(lambda: holder.is_dead(name))


@windows
def test_HL02_children_of_the_process_that_has_the_id_now_do_not_count() -> None:
    with process(WITH_CHILD) as made:
        computer, pid, started, rest = line(made).split("-")
        child = int(line(made))
        try:
            assert holder.is_dead(f"{computer}-{pid}-{int(started) - 1}-{rest}")
        finally:
            os.kill(child, 9)


@windows
def test_HL02_every_doubt_means_that_the_lease_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    with process(STAY) as made:
        name = line(made)
    assert soon(lambda: holder.is_dead(name))
    computer, _, rest = name.partition("-")
    assert not holder.is_dead(f"{'0' * len(computer)}-{rest}"), "from another computer"
    for unknown in ("", "transition", f"{made.pid}-0123abcd", f"{name}x", "w"):
        assert not holder.is_dead(unknown), unknown

    def refused(*_: object) -> None:
        raise PermissionError("Access is denied")

    for look in ("_start_of", "_children", "_computer"):
        with monkeypatch.context() as patched:
            patched.setattr(holder, look, refused)
            assert not holder.is_dead(name), look
    with monkeypatch.context() as patched:
        patched.setattr(holder, "_start_of", refused)
        assert not holder.is_dead(holder.new_name()), "a name that says less is still a name"


def test_only_the_process_that_was_named_is_found_again(monkeypatch: pytest.MonkeyPatch) -> None:
    name = holder.new_name()
    assert holder.pid_of(name) == os.getpid()
    *front, started, rest = name.split("-")
    assert holder.pid_of("-".join([*front, str(int(started) - 1), rest])) is None
    assert holder.pid_of(f"{os.getpid()}-0123abcd") is None, "it does not say which one had the id"

    def refused(*_: object) -> None:
        raise PermissionError("Access is denied")  # so it is somebody else's

    monkeypatch.setattr(holder, "_start_of", refused)
    assert holder.pid_of(name) is None


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_HL02_elsewhere_only_the_lease_decides(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    dead = "0123456789ab-4000000-1-0123abcd"
    monkeypatch.setattr(sys, "platform", platform)
    name = holder.new_name()
    assert name.startswith(f"{os.getpid()}-")
    assert len(name.split("-")) == 3, "with its start, so that the id alone is never enough"
    assert holder.pid_of(name) == os.getpid()
    assert holder.pid_of(dead) is None, "a data folder that came from a Windows computer"
    assert not holder.is_dead(name)
    assert not holder.is_dead(dead)
