"""Ways in which an undo, or a held command, lost something. Each failed before it was fixed."""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from core_support import Fake
from test_undo import _all_bytes, git, put_back, run, snapshot, write
from test_undo_runs import _allow, _full

from theworker_harness.core import approvals, pictures, tasks, tick, undo
from theworker_harness.core.controls import EngineControls
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import RunRequest, ToolContext

windows = pytest.mark.skipif(sys.platform != "win32", reason="an exclusive lock of Windows")
PERSON = b"the person's own work"


def _lock(path: Path) -> Callable[[], object]:
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    return lambda: kernel.CloseHandle(ctypes.c_void_p(handle))


def _undo(home: Home, folder: Path, **options: Any) -> undo.Result | None:
    """None when there was nothing that could be done without losing something."""
    with contextlib.suppress(Refused):
        return undo.apply(home, home.owner, undo.plan(home, folder=folder), **options)
    return None


@pytest.mark.parametrize(
    ("start", "act"),
    [
        ("button.tsx", lambda f: (f / "button.tsx").rename(f / "Button.tsx")),
        ("docs/a.md", lambda f: (f / "docs").rename(f / "Docs")),
        (
            "button.tsx",
            lambda f: (
                (f / "button.tsx").rename(f / "Button.tsx"),
                (f / "Button.tsx").write_bytes(b"new"),
            ),
        ),
    ],
)
def test_HG01_a_rename_that_changes_only_capitals_is_put_back(
    home: Home, workspace: Path, start: str, act: Callable[[Path], object]
) -> None:
    write(workspace, start, b"content")
    write(workspace, "x", b"x")
    before = snapshot(workspace)
    run(home, workspace, act)
    after = snapshot(workspace)
    put_back(home, workspace)
    assert snapshot(workspace) == before
    undo.apply(home, home.owner, undo.plan(home, folder=workspace, kind="redo"))
    assert sorted(snapshot(workspace).values()) == sorted(after.values())


def test_HG02_a_file_that_the_person_made_with_other_capitals_stays(
    home: Home, workspace: Path
) -> None:
    write(workspace, "Notes.txt", b"original")
    run(home, workspace, lambda f: (f / "Notes.txt").unlink())
    write(workspace, "notes.txt", PERSON)
    _undo(home, workspace)
    assert PERSON in snapshot(workspace).values()


def test_HG02_an_edit_after_a_rename_of_capitals_stays(home: Home, workspace: Path) -> None:
    write(workspace, "Notes.txt", b"original")
    run(home, workspace, lambda f: (f / "Notes.txt").rename(f / "notes.txt"))
    write(workspace, "notes.txt", PERSON)
    _undo(home, workspace)
    assert PERSON in snapshot(workspace).values()


@pytest.mark.parametrize("when", ["write a.txt", "write c.txt", "remove d.txt"])
def test_HG02_a_save_while_undo_works_is_not_lost(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    for name in ("a.txt", "b.txt", "c.txt"):
        write(workspace, name, b"original " + name.encode())

    def act(folder: Path) -> None:
        for name in ("a.txt", "b.txt", "c.txt", "d.txt"):
            write(folder, name, b"run " + name.encode())

    run(home, workspace, act)
    saved = "d.txt" if when == "remove d.txt" else "c.txt"

    def step(name: str) -> None:
        if name == when:
            write(workspace, saved, PERSON)

    monkeypatch.setattr(undo, "_step", step)
    result = _undo(home, workspace)
    assert (workspace / saved).read_bytes() == PERSON
    assert result is not None
    assert saved in result.left
    assert (workspace / "a.txt").read_bytes() == b"original a.txt"
    assert not list(workspace.glob(".worker-*"))


@windows
def test_HG01_a_file_locked_at_the_first_picture_is_not_removed(
    home: Home, workspace: Path
) -> None:
    write(workspace, "a.txt", b"a")
    write(workspace, "book.xlsx", PERSON)
    free = _lock(workspace / "book.xlsx")
    pictures.take(home, workspace, "run_1", "before", task="task_1")
    free()
    write(workspace, "a.txt", b"b")
    pictures.take(home, workspace, "run_1", "after", task="task_1")
    made = undo.plan(home, folder=workspace)
    assert "book.xlsx" in " ".join(made.notes)
    undo.apply(home, home.owner, made)
    assert (workspace / "book.xlsx").read_bytes() == PERSON


@windows
def test_HG01_a_file_locked_later_is_not_replaced_by_an_old_one(
    home: Home, workspace: Path
) -> None:
    write(workspace, "a.txt", b"a")
    write(workspace, "book.xlsx", b"old sheet")
    run(home, workspace, lambda f: write(f, "a.txt", b"1"))
    write(workspace, "book.xlsx", PERSON)
    free = _lock(workspace / "book.xlsx")
    pictures.take(home, workspace, "run_2", "before", task="task_2")
    free()
    write(workspace, "a.txt", b"2")
    pictures.take(home, workspace, "run_2", "after", task="task_2")
    _undo(home, workspace)
    assert (workspace / "book.xlsx").read_bytes() == PERSON


def _remove_tree(path: Path) -> None:
    def writable(function: Callable[[str], object], name: str, _error: BaseException) -> None:
        os.chmod(name, 0o700)
        function(name)

    shutil.rmtree(path, onexc=writable)


def test_HG09_files_of_a_repository_inside_stay_when_the_run_removes_its_git(
    home: Home, workspace: Path
) -> None:
    write(workspace, "a.txt", b"a")
    write(workspace, "lib/code.py", PERSON)
    git(workspace / "lib", "init", "-q")

    def act(folder: Path) -> None:
        _remove_tree(folder / "lib/.git")
        write(folder, "a.txt", b"b")

    run(home, workspace, act)
    _undo(home, workspace)
    assert (workspace / "lib/code.py").read_bytes() == PERSON


def test_HG01_a_folder_that_was_empty_before_stays(home: Home, workspace: Path) -> None:
    write(workspace, "a.txt", b"a")
    (workspace / "data" / "in").mkdir(parents=True)
    run(home, workspace, lambda f: write(f, "data/in/out.txt", b"x"))
    put_back(home, workspace)
    assert (workspace / "data" / "in").is_dir()
    assert not (workspace / "data" / "in" / "out.txt").exists()


def test_HG07_forget_after_an_undo_that_was_cut_off_leaves_no_byte(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(workspace, "a.txt", b"zebraword a")
    write(workspace, "b.txt", b"zebraword b")

    def act(folder: Path) -> None:
        write(folder, "a.txt", b"a run")
        write(folder, "b.txt", b"b run")

    run(home, workspace, act)

    class Crash(BaseException):
        pass

    def step(name: str) -> None:
        if name == "write b.txt":
            raise Crash

    monkeypatch.setattr(undo, "_step", step)
    with contextlib.suppress(Crash):
        put_back(home, workspace)
    monkeypatch.setattr(undo, "_step", lambda name: None)
    pictures.forget(home, ["task_1"])
    assert undo.recover(home) == []
    assert b"zebraword" not in _all_bytes(home.path)
    assert sorted(p.name for p in workspace.iterdir()) == ["a.txt", "b.txt"]


@pytest.mark.parametrize("name", [".env", ".env.staging", "deploy.pem", ".aws/config"])
@pytest.mark.parametrize("plain", [True, False])
def test_HG01_files_that_may_hold_keys_are_in_no_picture(
    home: Home, workspace: Path, name: str, plain: bool
) -> None:
    if not plain:
        git(workspace, "init", "-q")
    write(workspace, name, b"KEY=zebrasecret")
    write(workspace, "a.txt", b"a")
    run(home, workspace, lambda f: write(f, "a.txt", b"b"))
    assert b"zebrasecret" not in _all_bytes(home.path)
    assert name.split("/")[0] in " ".join(undo.plan(home, folder=workspace).notes)


@pytest.mark.parametrize("during", [False, True])
async def test_HG13_a_yes_leads_to_the_command_or_the_task_is_not_done(
    home: Home, workspace: Path, during: bool
) -> None:
    said: list[str | None] = []

    def act(request: RunRequest) -> str:
        (request.cwd / "done.txt").write_bytes(b"x")
        ctx = ToolContext(
            request.run_id, home.owner, request.cwd, "full", task_id=request.task_id, chat_id=None
        )
        said.append(EngineControls(home).held(ctx, ["npm", "publish"]))
        if during and len(said) == 1:
            _allow(home)  # the person says yes while the run still works
        return "done"

    engines = {"fake": Fake(act)}
    task = _full(home, workspace)
    await tick.tick(home, engines)
    _allow(home)
    await tick.tick(home, engines)
    if not during:
        _allow(home)
    done = tasks.get(home, home.owner, task).status == "done"
    assert not done or said[-1] is None, "done, and the allowed command never ran"
    await tick.tick(home, engines)
    assert said[-1] is None, "the allowed command never ran"
    assert tasks.get(home, home.owner, task).status == "done"


async def test_HG13_a_yes_that_the_run_does_not_use_is_said_and_the_task_is_not_done(
    home: Home, workspace: Path
) -> None:
    calls: list[int] = []

    def act(request: RunRequest) -> str:
        (request.cwd / "done.txt").write_bytes(b"x")
        calls.append(1)
        if len(calls) == 1:
            ctx = ToolContext(
                request.run_id,
                home.owner,
                request.cwd,
                "full",
                task_id=request.task_id,
                chat_id=None,
            )
            EngineControls(home).held(ctx, ["npm", "publish"])
        return "done"

    engines = {"fake": Fake(act)}
    task = _full(home, workspace)
    await tick.tick(home, engines)
    _allow(home)
    await tick.tick(home, engines)
    _allow(home)
    for _ in range(3):
        await tick.tick(home, engines)
    found = tasks.get(home, home.owner, task)
    assert (found.status, found.waiting_kind, len(calls)) == ("waiting_on", "person", 2)
    assert "did not run it" in str(found.waiting_on)


async def test_HG06_a_server_that_a_run_started_cannot_say_yes(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def act(request: RunRequest) -> str:
        ctx = ToolContext(
            request.run_id, home.owner, request.cwd, "full", task_id=request.task_id, chat_id=None
        )
        EngineControls(home).held(ctx, ["npm", "publish"])
        return "done"

    _full(home, workspace)
    engines = {"fake": Fake(act)}
    await tick.tick(home, engines)
    _allow(home)
    await tick.tick(home, engines)
    (asked,) = approvals.pending(home, home.owner)
    monkeypatch.setenv("WORKER_RUN_TOKEN", "t")
    with pytest.raises(Refused, match="Only a person"):
        approvals.decide(home, home.owner, asked.id, True)
