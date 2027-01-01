"""A picture is used again when nothing changed, and only then (HG01)."""

from __future__ import annotations

import os
import stat
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.core import pictures
from theworker_harness.home import Home

_OLD = time.time() - 3600


def _write(path: Path, data: bytes, when: float = _OLD) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (when, when))


def _git(folder: Path, *args: str) -> None:
    who = ("-c", "user.name=a", "-c", "user.email=a@example.org")
    subprocess.run(["git", "-C", str(folder), *who, *args], check=True, capture_output=True)


def _folder(folder: Path, git: bool) -> None:
    _write(folder / "a.txt", b"one")
    _write(folder / "sub" / "b.txt", b"two")
    _write(folder / ".gitignore", b"*.log\nbuild/\n")
    _write(folder / "x.log", b"ignored")
    _write(folder / "build" / "kept.txt", b"tracked though ignored")
    (folder / "bare").mkdir()
    if git:
        _git(folder, "init", "-q")
        _git(folder, "add", "-A")
        _git(folder, "add", "-f", "build/kept.txt")
        _git(folder, "commit", "-qm", "start")


def _held(home: Home, folder: Path, ident: str) -> tuple[Any, ...]:
    picture = pictures.read(pictures.repo_of(home, folder), ident, "before")
    assert picture is not None
    lists = ("readonly", "empty", "links", "nested", "head")
    found = pictures.tree(pictures.repo_of(home, folder), picture.tree)
    return (found, *(picture.meta[name] for name in lists))


def _readonly(path: Path) -> None:
    os.chmod(path, stat.S_IREAD)


CHANGES: dict[str, Callable[[Path], object]] = {
    "nothing": lambda f: None,
    "same size": lambda f: _write(f / "a.txt", b"ONE", _OLD + 60),
    "just now": lambda f: (f / "a.txt").write_bytes(b"ONE"),
    "new file": lambda f: _write(f / "sub" / "new.txt", b"x"),
    "removed": lambda f: (f / "sub" / "b.txt").unlink(),
    "renamed": lambda f: (f / "a.txt").rename(f / "z.txt"),
    "new folder": lambda f: (f / "made").mkdir(),
    "folder gone": lambda f: (f / "bare").rmdir(),
    "read only": lambda f: _readonly(f / "a.txt"),
    "ignore rules": lambda f: _write(f / ".gitignore", b"build/\n", _OLD + 60),
    "a repository appears": lambda f: _write(f / "sub" / ".git" / "HEAD", b"x"),
    "tracked in an ignored folder": lambda f: _write(f / "build" / "kept.txt", b"new", _OLD + 60),
}
OF_GIT: dict[str, Callable[[Path], object]] = {
    "added by force": lambda f: _git(f, "add", "-f", "x.log"),
    "a commit": lambda f: _git(f, "commit", "-qm", "more", "--allow-empty"),
    "excluded": lambda f: _write(f / ".git" / "info" / "exclude", b"a.txt\n"),
}
CASES = [(git, name) for git in (False, True) for name in CHANGES]
CASES += [(True, name) for name in OF_GIT]


@pytest.mark.parametrize(("git", "change"), CASES)
def test_HG01_a_picture_used_again_holds_what_a_new_one_would(
    home: Home, workspace: Path, tmp_path: Path, git: bool, change: str
) -> None:
    _folder(workspace, git)
    pictures.take(home, workspace, "run_1", "before")
    pictures.take(home, workspace, "run_1", "after")
    (CHANGES | OF_GIT)[change](workspace)
    pictures.take(home, workspace, "run_2", "before")
    fresh = Home.open(tmp_path / "fresh")
    try:
        pictures.take(fresh, workspace, "run_2", "before")
        assert _held(home, workspace, "run_2") == _held(fresh, workspace, "run_2")
    finally:
        fresh.db.close()
        if (workspace / "a.txt").exists():
            os.chmod(workspace / "a.txt", stat.S_IWRITE | stat.S_IREAD)


@pytest.mark.parametrize("git", [False, True])
def test_HG01_a_run_that_changes_nothing_starts_git_a_few_times_only(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, git: bool
) -> None:
    _folder(workspace, git)
    pictures.take(home, workspace, "run_1", "before")
    pictures.take(home, workspace, "run_1", "after")
    started: list[object] = []
    real = subprocess.Popen

    class Counted(real):  # type: ignore[type-arg,valid-type,misc]
        def __init__(self, argv: Any, *args: Any, **kwargs: Any) -> None:
            started.append(argv)
            super().__init__(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", Counted)
    pictures.take(home, workspace, "run_2", "before")
    pictures.take(home, workspace, "run_2", "after")
    assert len(started) <= 3
    monkeypatch.setattr(subprocess, "Popen", real)
    entry = pictures.entries(pictures.repo_of(home, workspace))[-1]
    assert entry.id == "run_2"
    assert entry.after is not None
    assert entry.after.tree == entry.before.tree
