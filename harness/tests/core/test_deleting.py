"""Deleting a folder of ours, while another process puts links into it."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

import pytest

from theworker_harness.core import deleting
from theworker_harness.home import Home

SWAPS = """
import os, sys, time
from pathlib import Path
folder, name, to, aside = Path(sys.argv[1]), *sys.argv[2:4], Path(sys.argv[4])
print("ready", flush=True)
end = time.time() + 30
def swap(tree):
    os.rename(tree / "z", aside)
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(to, str(tree / "z"))
    else:
        os.symlink(to, tree / "z")
while time.time() < end:
    for tree in folder.glob("*" + name + "*"):
        if not (tree / "a" / "0.txt").exists() and (tree / "z").exists():
            try:
                swap(tree); print("swapped", flush=True); sys.exit()
            except OSError as error:
                print("failed", error, flush=True); sys.exit()
"""


def link(at: Path, to: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


@pytest.fixture
def precious(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "precious"
    (folder / "deep").mkdir(parents=True)
    (folder / "deep" / "work.txt").write_text("years of work", "utf-8")
    (folder / "x").write_text("years of work", "utf-8")
    yield folder
    assert (folder / "deep" / "work.txt").read_text("utf-8") == "years of work"
    assert (folder / "x").read_text("utf-8") == "years of work"


@pytest.fixture
def tree(home: Home) -> Path:
    root = home.path / "worktrees" / "task_1"
    (root / "a").mkdir(parents=True)
    (root / "z").mkdir()
    (root / "z" / "x").write_text("x", "utf-8")
    for n in range(400):
        (root / "a" / f"{n}.txt").write_text("x", "utf-8")
    return root


def left(home: Home) -> list[str]:
    return [p.name for p in (home.path / "worktrees").iterdir()]


@pytest.mark.parametrize("turn", range(3))
def test_HF12_a_folder_that_becomes_a_link_while_we_delete_loses_nothing_outside(
    home: Home, tree: Path, precious: Path, tmp_path: Path, turn: int
) -> None:
    """Another process, which waits until we are in the middle of it."""
    given = (str(tree.parent), tree.name, str(precious), str(tmp_path / "aside"))
    argv = [sys.executable, "-c", SWAPS, *given]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as other:
        assert other.stdout is not None
        assert other.stdout.readline().strip() == "ready"
        try:
            deleting.delete(home.path, tree)
        finally:
            other.kill()
        assert "swapped" in other.stdout.read()
    assert left(home) == []


@pytest.mark.skipif(sys.platform != "win32", reason="there it is done with file descriptors")
@pytest.mark.parametrize("how", ["another folder in its place", "the same folder made a link"])
def test_HF12_what_is_reached_through_a_new_link_is_left(
    home: Home,
    tree: Path,
    precious: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    """The worst moment: after the names in a folder were read, and before the first is opened."""
    whole: Callable[[str], list[str]] = deleting._names
    done: list[str] = []

    def names(folder: str) -> list[str]:
        found = whole(folder)
        if folder.endswith("\\z") and not done:
            done.append(folder)
            if how.startswith("another"):
                with pytest.raises(PermissionError):  # we hold it
                    os.rename(folder, tmp_path / "aside")
            else:
                for name in found:
                    os.unlink(f"{folder}\\{name}")
                make_a_link(folder, str(precious))
        return found

    monkeypatch.setattr(deleting, "_names", names)
    if how.startswith("another"):
        deleting.delete(home.path, tree)
        assert left(home) == []
    else:
        with pytest.raises(deleting.NotOurs):
            deleting.delete(home.path, tree)
        monkeypatch.undo()
        deleting.delete(home.path, tree)  # the link itself goes, now that it is one
        assert left(home) == []
    assert done


def make_a_link(folder: str, to: str) -> None:
    """Turns an empty folder into a junction, without another name for it in between."""
    if sys.platform != "win32":
        return
    import ctypes
    import struct

    target = f"\\??\\{to}".encode("utf-16-le")
    names = struct.pack("<HHHH", 0, len(target), len(target) + 2, 0) + target + b"\0\0\0\0"
    data = struct.pack("<IHH", 0xA0000003, len(names), 0) + names
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.CreateFileW(folder, 0x40000000, 7, None, 3, 0x02200000, None))
    got = ctypes.c_ulong()
    done = kernel.DeviceIoControl(
        handle, 0x000900A4, data, len(data), None, 0, ctypes.byref(got), None
    )
    error = ctypes.get_last_error()
    kernel.CloseHandle(handle)
    assert done, error


def test_HF12_links_go_and_what_they_lead_to_stays(home: Home, tree: Path, precious: Path) -> None:
    link(tree / "a" / "data", precious)
    os.link(precious / "x", tree / "z" / "second name")
    (precious / "x").chmod(0o444)
    (tree / "z" / "x").chmod(0o444)
    deleting.delete(home.path, tree)
    assert left(home) == []
    assert not os.stat(precious / "x").st_mode & 0o200  # read-only as before
    (precious / "x").chmod(0o644)
    link(tree, precious)
    deleting.delete(home.path, tree)
    assert left(home) == []


@pytest.mark.parametrize("what", ["its folder", "elsewhere", "itself"])
def test_HF12_what_is_not_provably_ours_is_left(
    home: Home, tree: Path, precious: Path, tmp_path: Path, what: str
) -> None:
    if what == "its folder":
        os.rename(tree.parent, tmp_path / "moved")
        link(home.path / "worktrees", tmp_path / "moved")
        path = tree
    else:
        path = precious if what == "elsewhere" else home.path / "worktrees" / ".."
    with pytest.raises(deleting.NotOurs):
        deleting.delete(home.path, path)
    if what == "its folder":
        assert (tmp_path / "moved" / "task_1" / "z" / "x").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="there an open file can be deleted")
def test_HF12_a_file_in_it_that_is_open_for_a_moment_does_not_stop_it(
    home: Home, tree: Path
) -> None:
    """As a virus scanner has it. Windows says "access is denied" of the folder then."""
    scanned = (tree / "a" / "0.txt").open("rb")
    timer = threading.Timer(0.15, scanned.close)
    timer.start()
    deleting.patiently(partial(deleting.delete, home.path, tree))
    timer.join()
    assert left(home) == []


@pytest.mark.skipif(sys.platform != "win32", reason="there an open file can be deleted")
def test_HF12_a_folder_in_use_is_left_whole_and_goes_later(home: Home, tree: Path) -> None:
    with (tree / "z" / "x").open("rb"):
        with pytest.raises(PermissionError):
            deleting.delete(home.path, tree)
        assert len(list(tree.rglob("*"))) == 403
    deleting.delete(home.path, tree)
    assert left(home) == []


def test_HF12_what_a_crash_left_under_its_new_name_goes_with_the_next_try(
    home: Home, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as cut:
        cut.setattr(deleting, "_delete_tree", lambda *_: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            deleting.delete(home.path, tree)
    (name,) = left(home)
    assert name != tree.name
    assert deleting.is_there(home.path, tree)
    deleting.delete(home.path, tree)
    assert left(home) == []
    assert not deleting.is_there(home.path, tree)


def test_a_file_inside_goes_with_the_folders_that_are_empty_then(
    home: Home, tree: Path, precious: Path
) -> None:
    (tree / "b" / "c").mkdir(parents=True)
    (tree / "b" / "c" / "x").write_text("x", "utf-8")
    deleting.delete_inside(home.path, tree, "b/c/x")
    assert not (tree / "b").exists()
    deleting.delete_inside(home.path, tree, "b/c/x")  # it is gone already
    deleting.delete_inside(home.path, tree, "a/0.txt")
    assert len(list((tree / "a").iterdir())) == 399
    link(tree / "b", precious)
    for name in ("b/x", "b/deep/work.txt", "../task_1/z/x", ""):
        with pytest.raises(deleting.NotOurs):
            deleting.delete_inside(home.path, tree, name)
    assert (tree / "z" / "x").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="there it is done with file descriptors")
def test_a_folder_on_the_way_cannot_be_swapped_while_a_file_inside_goes(
    home: Home, tree: Path, precious: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = deleting._delete_file

    def now(folder: str, name: str) -> None:
        for held in (tree / "z", tree, tree.parent):
            with pytest.raises(PermissionError):
                os.rename(held, tmp_path / "aside")
        real(folder, name)

    monkeypatch.setattr(deleting, "_delete_file", now)
    deleting.delete_inside(home.path, tree, "z/x")
    assert not (tree / "z" / "x").exists()


def test_what_was_begun_is_finished_by_the_sweep(home: Home, tree: Path) -> None:
    tree.rename(tree.with_name(".gone-task_1-1a2b3c4d"))
    kept = tree.with_name("task_2")
    kept.mkdir()
    deleting.finish(home.path, "worktrees")
    assert left(home) == ["task_2"]
    deleting.finish(home.path, "programs")
