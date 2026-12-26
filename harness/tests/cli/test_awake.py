"""Staying awake, with a stand-in for the operating system, and the PATH of a running server."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

from theworker_harness.autostart import awake, paths


class FakeHold:
    def __init__(self, problem: str = "") -> None:
        self.problem = problem
        self.gone: str | None = None
        self.did: list[str] = []

    def take(self) -> None:
        if self.problem:
            raise OSError(self.problem)
        self.did.append("take")

    def ended(self) -> str | None:
        return self.gone

    def release(self) -> None:
        self.did.append("release")


def test_it_holds_exactly_while_it_is_needed() -> None:
    needed, hold = [False], FakeHold()
    keeper = awake.Keeper(lambda: needed[0], hold)
    for wanted in (False, True, True, False, False, True):
        needed[0] = wanted
        keeper.check()
        assert keeper.on == wanted
    assert hold.did == ["take", "release", "take"]


def test_it_never_asks_the_system_while_it_is_not_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(awake, "current", lambda: pytest.fail("nobody wanted this"))
    awake.Keeper(lambda: False).check()


async def test_it_lets_go_when_the_server_ends_and_survives_a_failing_look() -> None:
    hold, looks = FakeHold(), 0

    def needed() -> bool:
        nonlocal looks
        looks += 1
        if looks == 2:
            raise ValueError("the database is busy")
        return True

    keeper = awake.Keeper(needed, hold)
    job = asyncio.create_task(keeper.keep(0.01))
    while looks < 4:
        await asyncio.sleep(0.01)
    job.cancel()
    await asyncio.gather(job, return_exceptions=True)
    assert hold.did == ["take", "release"]
    assert not keeper.on


def test_a_computer_that_cannot_be_asked_is_said_and_tried_again() -> None:
    hold = FakeHold("not installed")
    keeper = awake.Keeper(lambda: True, hold)
    keeper.check()
    assert (keeper.on, keeper.problem) == (False, "not installed")
    hold.problem = ""
    keeper.check()
    assert keeper.on
    keeper.check()
    assert (keeper.on, keeper.problem) == (True, None)


def test_a_hold_that_ends_by_itself_is_said_until_a_new_one_lasts() -> None:
    hold = FakeHold()
    keeper = awake.Keeper(lambda: True, hold)
    keeper.check()
    assert keeper.holding
    hold.gone = "it is not allowed"
    assert not keeper.holding
    keeper.check()
    assert (keeper.on, keeper.problem) == (False, "it is not allowed")
    keeper.check()  # it is tried again, and ends again at once
    assert (keeper.holding, keeper.problem) == (False, "it is not allowed")
    keeper.check()
    hold.gone = None
    keeper.check()
    keeper.check()
    assert (keeper.holding, keeper.problem) == (True, None)
    assert hold.did.count("take") - hold.did.count("release") == 1


def test_a_program_that_holds_ends_with_us() -> None:
    """As caffeinate and systemd-inhibit are used: it ends when we let go, or are gone."""
    code = "import sys; sys.stdin.read()"
    hold = awake.Program([sys.executable, "-c", code])
    hold.take()
    running = hold._running
    assert running is not None
    assert running.poll() is None
    hold.release()
    assert running.returncode is not None
    hold.release()
    with pytest.raises(OSError, match="not installed"):
        awake.Program(["there-is-no-such-program"]).take()


def test_the_program_gets_none_of_our_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-never-this")
    monkeypatch.setenv("MY_OWN_SECRET", "nor-this")
    file = tmp_path / "env.txt"
    code = "import os, sys; open(sys.argv[1], 'w').write(repr(dict(os.environ))); sys.stdin.read()"
    hold = awake.Program([sys.executable, "-c", code, str(file)])
    hold.take()
    try:
        for _ in range(500):
            if file.exists() and file.read_text().endswith("}"):
                break
            time.sleep(0.02)
        seen = file.read_text()
    finally:
        hold.release()
    assert "PATH" in seen
    assert "never-this" not in seen
    assert "nor-this" not in seen


def test_what_macos_and_linux_are_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    assert awake.current().argv == ["caffeinate", "-i", "-w", str(os.getpid())]  # type: ignore[attr-defined]
    monkeypatch.setattr(sys, "platform", "linux")
    argv = awake.current().argv  # type: ignore[attr-defined]
    assert argv[:2] == ["systemd-inhibit", "--what=idle"]
    assert argv[-1] == "cat"


def test_a_program_installed_later_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new, old = tmp_path / "new", tmp_path / "old"
    new.mkdir()
    old.mkdir()
    monkeypatch.setenv("PATH", str(old))
    monkeypatch.setattr(
        paths, "_registered", lambda: [str(new), str(old), "relative", str(tmp_path / "gone")]
    )
    monkeypatch.setattr(paths, "_usual", lambda: [str(new)])
    paths.refresh()
    paths.refresh()
    assert os.environ["PATH"].split(os.pathsep) == [str(old), str(new)]


@pytest.mark.skipif(sys.platform != "win32", reason="the registry of Windows")
def test_windows_knows_the_path_of_a_new_login() -> None:
    root = os.environ["SYSTEMROOT"].lower()
    assert any(folder.lower().startswith(root) for folder in paths._registered())
    assert not [folder for folder in paths._registered() if "%SystemRoot%" in folder]
