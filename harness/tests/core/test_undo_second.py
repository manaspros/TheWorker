"""What a second look found. Each failed before it was fixed."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest
from test_undo import _all_bytes, git, run, snapshot, write
from test_undo_attack import _lock, windows

from theworker_harness.connect import broker
from theworker_harness.connect.model import Refused as CallRefused
from theworker_harness.core import approvals, pictures, tasks, undo
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home


def _take(home: Home, folder: Path, name: str, phase: str) -> None:
    pictures.take(home, folder, name, phase, task=f"task_{name}")


def _write(folder: Path, name: str, data: bytes) -> None:
    """A file old enough that a later picture may take its size and time as they are."""
    write(folder, name, data)
    os.utime(folder / name, (1_700_000_000, 1_700_000_000 + len(data)))


def _undo(home: Home, ident: str) -> None:
    undo.apply(home, home.owner, undo.plan(home, ident=ident))


def _with_ignored(folder: Path) -> None:
    git(folder, "init", "-q")
    _write(folder, ".gitignore", b"*.dat\n")
    _write(folder, "old.dat", b"PRECIOUS")


@pytest.mark.parametrize("phases", [("A", "B"), ("B", "A")], ids=["own after", "other first"])
def test_HG01_an_ignored_file_is_not_removed_after_another_run_took_its_picture(
    home: Home, workspace: Path, phases: tuple[str, str]
) -> None:
    _with_ignored(workspace)
    _take(home, workspace, "A", "before")
    _write(workspace, ".gitignore", b"# none\n")
    _take(home, workspace, "B", "before")
    _take(home, workspace, "A", "after")
    _undo(home, "A")
    assert (workspace / "old.dat").read_bytes() == b"PRECIOUS"


def test_HG01_damage_by_the_next_run_is_seen_after_a_run_stopped_ignoring(
    home: Home, workspace: Path
) -> None:
    _with_ignored(workspace)
    _take(home, workspace, "r1", "before")
    _write(workspace, ".gitignore", b"# none\n")
    _take(home, workspace, "r1", "after")
    _take(home, workspace, "r2", "before")
    _write(workspace, "old.dat", b"damaged")
    _take(home, workspace, "r2", "after")
    _undo(home, "r2")
    assert (workspace / "old.dat").read_bytes() == b"PRECIOUS"


@pytest.mark.parametrize("how", ["open handle", "hard link"])
def test_HG02_a_save_that_the_listing_does_not_show_is_not_put_back_over(
    home: Home, workspace: Path, tmp_path: Path, how: str
) -> None:
    _write(workspace, "db", b"1" * 100)
    _write(workspace, "a", b"a")
    if how == "hard link":
        os.link(workspace / "db", tmp_path / "other")

    def act(f: Path) -> None:
        write(f, "a", b"a-one")

    run(home, workspace, act, "r1")
    handle = None
    if how == "hard link":
        (tmp_path / "other").write_bytes(b"PERSON" * 50)
    else:
        handle = (workspace / "db").open("r+b", buffering=0)
        handle.write(b"PERSON" * 50)
    _take(home, workspace, "r2", "before")
    write(workspace, "a", b"a-two!!")
    if handle:
        handle.close()
    else:
        (workspace / "db").open("rb").close()  # the listing learns of it
    _take(home, workspace, "r2", "after")
    undo.apply(home, home.owner, undo.plan(home, folder=workspace))
    assert (workspace / "db").read_bytes() == b"PERSON" * 50


def _three(home: Home, folder: Path) -> None:
    names = ("a.txt", "b.txt", "c.txt")
    for name in names:
        write(folder, name, b"orig " + name.encode())

    def act(f: Path) -> None:
        for name in names:
            write(f, name, b"run " + name.encode())

    run(home, folder, act)


@windows
@pytest.mark.parametrize("then", ["locked", "saved"])
@pytest.mark.parametrize("kind", ["undo", "redo"])
def test_HG05_a_failed_undo_never_loses_work_and_never_says_nothing_changed(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, then: str, kind: str
) -> None:
    _three(home, workspace)
    if kind == "redo":
        undo.apply(home, home.owner, undo.plan(home, folder=workspace))
    write(workspace, "a.txt", b"PERSON WORK")
    free: list[Callable[[], object]] = []

    def step(name: str) -> None:
        if name != "write c.txt":
            return
        if then == "locked":
            free.append(_lock(workspace / "a.txt"))
        else:
            write(workspace, "a.txt", b"SAVED LATER")
        free.append((workspace / "c.txt").open("rb").close)

    monkeypatch.setattr(undo, "_step", step)
    made = undo.plan(home, folder=workspace, kind=kind)  # type: ignore[arg-type]
    with pytest.raises(Refused) as said:
        undo.apply(home, home.owner, made, also_changed=True)
    for one in free:
        one()
    monkeypatch.setattr(undo, "_step", lambda name: None)
    undo.recover(home)
    assert "Nothing was changed" not in str(said.value)
    assert "a.txt" in str(said.value)
    here = snapshot(workspace)
    assert b"PERSON WORK" in here.values(), "the person finds it in the folder"


@windows
def test_HG05_recovery_of_a_locked_file_says_so_and_finishes_later(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _three(home, workspace)

    class Crash(BaseException):
        pass

    def step(name: str) -> None:
        if name == "write b.txt":
            raise Crash

    monkeypatch.setattr(undo, "_step", step)
    with pytest.raises(Crash):
        undo.apply(home, home.owner, undo.plan(home, folder=workspace))
    monkeypatch.setattr(undo, "_step", lambda name: None)
    # b.txt was moved aside or not yet touched; lock whichever is there.
    (target,) = [p for p in workspace.iterdir() if p.name == "b.txt"]
    free = _lock(target)
    (said,) = undo.recover(home)
    free()
    assert "locked" in said
    assert "was finished" not in said
    assert "changed since" not in said
    (later,) = undo.recover(home)
    assert "was finished" in later
    assert snapshot(workspace)["b.txt"] == b"orig b.txt"
    assert not _all_bytes(workspace).count(b"run b.txt")


@pytest.mark.parametrize("action", ["run_command", "full_access", "send"])
@pytest.mark.parametrize("yes", [True, False])
def test_HG06_a_process_of_a_run_answers_no_approval(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, action: str, yes: bool
) -> None:
    task = tasks.create(home, home.owner, "x", workspace)
    asked = approvals.ask(home, task, action, {"command": "git push"})
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    with pytest.raises(Refused, match="Only a person"):
        approvals.decide(home, home.owner, asked, yes)
    assert approvals.pending(home, home.owner)


@pytest.mark.parametrize("yes", [True, False])
def test_HG06_a_process_of_a_run_answers_no_call_of_a_connection(
    home: Home, monkeypatch: pytest.MonkeyPatch, yes: bool
) -> None:
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    with pytest.raises(CallRefused, match="Only a person"):
        broker.decide(home, home.owner, "call_1", yes)


def test_HG15_a_process_of_a_run_does_not_speak_for_the_person(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = tasks.create(home, home.owner, "x", workspace)
    before = tasks.get(home, home.owner, task)
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    with pytest.raises(Refused, match="Only a person"):
        tasks.confirm_done(home, home.owner, task, True)
    with pytest.raises(Refused, match="Only a person"):
        tasks.accept_protected(home, home.owner, task, before.contract)
    with pytest.raises(Refused, match="Only a person"):
        tasks.raise_limits(home, home.owner, task, max_attempts=99)
    assert tasks.get(home, home.owner, task) == before
