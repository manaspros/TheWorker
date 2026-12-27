"""What git keeps about a work folder goes without a git command that could delete a folder."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from core_support import git_in, start_repo

import theworker_harness
from theworker_harness.core import deleting, forget, git, orchestrate, tasks
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home

# What an agent left running: when its folder goes, it makes it anew, with a link in it.
MAKES_AGAIN = """
import os, sys, time
from pathlib import Path
tree, precious = Path(sys.argv[1]), sys.argv[2]
mark = (tree / ".git").read_text("utf-8")
print("ready", flush=True)
end = time.monotonic() + 60
while tree.exists() and time.monotonic() < end:
    pass
os.mkdir(tree)
(tree / ".git").write_text(mark, "utf-8")
if sys.platform == "win32":
    import _winapi
    _winapi.CreateJunction(precious, str(tree / "d"))
else:
    os.symlink(precious, tree / "d")
print("made again", flush=True)
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return start_repo(tmp_path / "repo", {"a.txt": "one\n"})


@pytest.fixture
def top(home: Home, repo: Path) -> str:
    return tasks.create(home, "local", "Build the big thing", repo)


@pytest.fixture
def tree(home: Home, repo: Path, top: str) -> Path:
    """The work folder of a subtask, with files that take a moment to delete."""
    sub = tasks.create(home, "local", "A part of the thing", repo, parent_id=top)
    root = home.path / "worktrees" / sub
    root.parent.mkdir(exist_ok=True)
    git_in(repo, "worktree", "add", "-q", "-b", f"worker/{sub}", str(root))
    (root / "a").mkdir()
    for n in range(300):
        (root / "a" / f"{n}.txt").write_text("x", "utf-8")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "work")
    git_in(repo, "merge", "-q", "--ff-only", f"worker/{sub}")
    return root


@pytest.fixture
def precious(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "precious"
    (folder / "deep").mkdir(parents=True)
    (folder / "deep" / "work.txt").write_text("years of work", "utf-8")
    yield folder
    assert (folder / "deep" / "work.txt").read_text("utf-8") == "years of work"


@contextmanager
def made_again(tree: Path, precious: Path) -> Iterator[None]:
    argv = [sys.executable, "-c", MAKES_AGAIN, str(tree), str(precious)]
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) as other:
        assert other.stdout is not None
        assert other.stdout.readline().strip() == "ready"
        yield
        assert "made again" in other.stdout.read()


def names(repo: Path) -> list[str]:
    folder = repo / ".git" / "worktrees"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


@pytest.mark.parametrize("turn", range(3))
def test_HF12_a_work_folder_made_again_while_it_is_forgotten_loses_nothing_outside(
    home: Home, repo: Path, top: str, tree: Path, precious: Path, turn: int
) -> None:
    with made_again(tree, precious):
        done = forget.forget(home, "task", top)
    assert (tree / "d" / "deep" / "work.txt").exists()
    assert names(repo) == []
    assert done.unfinished == []
    if done.left:  # else it was made after we had looked
        assert "made it again" in str(done.left)
        assert forget.finish(home) == []  # and it stays left
        assert tree.exists()


@pytest.mark.parametrize("turn", range(3))
def test_a_work_folder_made_again_after_a_merge_loses_nothing_outside(
    home: Home, repo: Path, tree: Path, precious: Path, turn: int
) -> None:
    with made_again(tree, precious):
        kept = orchestrate._remove(tree, repo, f"worker/{tree.name}")
    assert (precious / "deep" / "work.txt").exists()
    assert (tree / "d" / "deep" / "work.txt").exists()
    assert kept is None or "made it again" in kept
    assert names(repo) == []


def makes_it_at_the_worst_moment(
    monkeypatch: pytest.MonkeyPatch, tree: Path, precious: Path
) -> None:
    """Right after our walk, so that nothing depends on who is faster."""
    really = deleting.delete

    def delete(home: Path, path: Path) -> None:
        mark = (tree / ".git").read_text("utf-8") if tree.exists() else None
        really(home, path)
        if path == tree and mark is not None:
            tree.mkdir()
            (tree / ".git").write_text(mark, "utf-8")
            link(tree / "d", precious)

    monkeypatch.setattr(deleting, "delete", delete)


def link(at: Path, to: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


def test_HF12_what_stands_there_again_is_left_and_said(
    home: Home,
    repo: Path,
    top: str,
    tree: Path,
    precious: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    makes_it_at_the_worst_moment(monkeypatch, tree, precious)
    assert any("made it again" in why for why in forget.forget(home, "task", top).left)
    assert (tree / "d" / "deep" / "work.txt").exists()
    assert names(repo) == []


def test_after_a_merge_too(
    home: Home, repo: Path, tree: Path, precious: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    makes_it_at_the_worst_moment(monkeypatch, tree, precious)
    kept = orchestrate._remove(tree, repo, f"worker/{tree.name}")
    assert kept is not None
    assert "made it again" in kept
    assert (tree / "d" / "deep" / "work.txt").exists()
    assert names(repo) == []


def test_only_the_entry_of_our_folder_goes(
    home: Home, repo: Path, top: str, tree: Path, tmp_path: Path
) -> None:
    """The person's own work folder, whose drive is not connected now, stays in git's list."""
    theirs = tmp_path / "theirs"
    git_in(repo, "worktree", "add", "-q", "-b", "mine", str(theirs))
    theirs.rename(tmp_path / "not connected")
    assert names(repo) == sorted(["theirs", tree.name])
    common = repo / ".git"
    for name in ("theirs", "..", "", "../worktrees/theirs"):
        with pytest.raises(deleting.NotOurs):
            deleting.delete_entry(common, name, tree)
    assert forget.forget(home, "task", top).unfinished == []
    assert names(repo) == ["theirs"]
    assert (common / "worktrees" / "theirs" / "HEAD").is_file()


def test_the_branch_of_a_folder_that_is_gone_is_used_again(
    home: Home, repo: Path, tree: Path, tmp_path: Path
) -> None:
    theirs = tmp_path / "theirs"
    git_in(repo, "worktree", "add", "-q", "-b", "mine", str(theirs))
    theirs.rename(tmp_path / "not connected")
    deleting.delete(home.path, tree)
    assert orchestrate._prepare(home, tree, repo, f"worker/{tree.name}") is None
    assert (tree / "a" / "0.txt").is_file()
    assert names(repo) == sorted(["theirs", tree.name])


def test_a_link_in_the_entry_or_in_its_place_leads_nowhere(
    home: Home, repo: Path, tree: Path, precious: Path
) -> None:
    entry = repo / ".git" / "worktrees" / tree.name
    link(entry / "d", precious)
    deleting.delete_entry(repo / ".git", tree.name, tree)
    assert not entry.exists()
    (precious / "gitdir").write_text(f"{(tree / '.git').as_posix()}\n", "utf-8")
    link(entry, precious)
    with pytest.raises(deleting.NotOurs):
        deleting.delete_entry(repo / ".git", tree.name, tree)


def test_a_locked_work_folder_is_not_forgotten(
    home: Home, repo: Path, top: str, tree: Path
) -> None:
    git_in(repo, "worktree", "lock", str(tree))
    with pytest.raises(Refused, match="locked with `git worktree lock`"):
        forget.forget(home, "task", top)
    assert (tree / "a" / "0.txt").is_file()
    assert names(repo) == [tree.name]
    git_in(repo, "worktree", "unlock", str(tree))
    assert forget.forget(home, "task", top).unfinished == []
    assert names(repo) == []
    assert git.run(repo, "worktree", "list")[1].count("\n") == 0


def test_no_git_command_that_deletes_a_folder_is_in_the_code() -> None:
    root = Path(theworker_harness.__file__).parent
    calls = re.compile(
        r'"(?:prune|clean|stash|checkout|switch|restore|rm|gc)"|"worktree", "remove"'
    )
    for name in ("core/orchestrate.py", "core/forget.py", "core/git.py", "core/deleting.py"):
        assert calls.findall((root / name).read_text("utf-8")) == [], name


def made_anew(tree: Path) -> None:
    """Another program's folder at the old place."""
    tree.mkdir()
    (tree / "new.txt").write_text("new work", "utf-8")


def stays_new(tree: Path) -> bool:
    return (tree / "new.txt").read_text("utf-8") == "new work"


def test_HF12_what_was_left_is_not_deleted_by_the_next_finish(
    home: Home, top: str, tree: Path, precious: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    makes_it_at_the_worst_moment(monkeypatch, tree, precious)
    done = forget.forget(home, "task", top)
    assert any("made it again" in why for why in done.left)
    assert done.unfinished == []
    (tree / "new.txt").write_text("new work", "utf-8")
    assert forget.finish(home) == []
    assert stays_new(tree)


def test_HF12_after_a_crash_a_folder_that_somebody_else_made_stays(
    home: Home, repo: Path, top: str, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as cut:
        cut.setattr(forget, "finish", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            forget.forget(home, "task", top)
    tree.rename(tree.with_name("moved away"))
    made_anew(tree)
    forget.finish(home)
    assert stays_new(tree)
    assert forget.finish(home) == []
    assert stays_new(tree)


def test_HF12_a_folder_made_again_while_git_could_not_be_told_stays(
    home: Home, repo: Path, top: str, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(*_: object) -> None:
        raise OSError("in use")

    with monkeypatch.context() as cut:
        cut.setattr(orchestrate, "strike", busy)
        assert forget.forget(home, "task", top).unfinished
    made_anew(tree)
    forget.finish(home)
    assert stays_new(tree)
    assert forget.finish(home) == []
    assert stays_new(tree)


def test_HF12_a_work_folder_that_somebody_adds_there_keeps_its_entry(
    home: Home, repo: Path, top: str, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    really = deleting.delete

    def delete(home: Path, path: Path) -> None:
        really(home, path)
        if path == tree:
            git_in(repo, "worktree", "add", "-q", "-f", "-b", "mine", str(tree))

    monkeypatch.setattr(deleting, "delete", delete)
    done = forget.forget(home, "task", top)
    assert done.unfinished == []
    assert forget.finish(home) == []
    assert git_in(tree, "rev-parse", "--abbrev-ref", "HEAD").strip() == "mine"
    assert (tree / "a.txt").is_file()


def forged(repo: Path, tree: Path, tmp_path: Path) -> Path:
    """A work folder of the person, whose entry was changed to name ours. Returns that entry."""
    theirs = tmp_path / "theirs"
    git_in(repo, "worktree", "add", "-q", "-b", "mine", str(theirs))
    (theirs / "staged.txt").write_text("not committed", "utf-8")
    git_in(theirs, "add", "staged.txt")
    entry = repo / ".git" / "worktrees" / "theirs"
    (entry / "gitdir").write_text(f"{(tree / '.git').as_posix()}\n", "utf-8")
    return entry


def test_HF12_an_entry_of_another_work_folder_that_names_ours_stays_and_is_said(
    home: Home, repo: Path, top: str, tree: Path, tmp_path: Path
) -> None:
    entry = forged(repo, tree, tmp_path)
    index = (entry / "index").read_bytes()
    done = forget.forget(home, "task", top)
    assert done.unfinished == []
    assert (entry / "index").read_bytes() == index
    assert names(repo) == ["theirs"]
    assert any("theirs" in where and "left" in where for where in done.left)


def test_after_a_merge_an_entry_that_is_not_ours_stays_too(
    repo: Path, tree: Path, tmp_path: Path
) -> None:
    entry = forged(repo, tree, tmp_path)
    kept = orchestrate._remove(tree, repo, f"worker/{tree.name}")
    assert entry.is_dir()
    assert names(repo) == ["theirs"]
    assert kept is not None
    assert "theirs" in kept


def test_HF12_a_branch_that_the_person_adds_again_there_keeps_its_entry(
    home: Home, repo: Path, top: str, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git's entry could not be removed, and then the same branch was checked out there again."""

    def busy(*_: object) -> None:
        raise OSError("in use")

    with monkeypatch.context() as cut:
        cut.setattr(orchestrate, "strike", busy)
        assert forget.forget(home, "task", top).unfinished
    git_in(repo, "worktree", "add", "-q", "-f", str(tree), f"worker/{tree.name}")
    (tree / "staged.txt").write_text("mine", "utf-8")
    git_in(tree, "add", "staged.txt")
    done = forget.finish(home)
    assert names(repo) == [tree.name]
    assert (tree / "staged.txt").exists()
    assert "git also lists" in str(done.left)  # type: ignore[attr-defined]


def adds_it_again(repo: Path, tree: Path) -> None:
    """The person removes the folder and checks the same branch out there again."""
    shutil.rmtree(tree)
    git_in(repo, "worktree", "add", "-q", "-f", str(tree), f"worker/{tree.name}")
    (tree / "staged.txt").write_text("mine", "utf-8")
    git_in(tree, "add", "staged.txt")


def test_HF12_after_a_crash_before_the_first_try_a_branch_added_again_stays(
    home: Home, repo: Path, top: str, tree: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as cut:
        cut.setattr(forget, "finish", lambda home: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            forget.forget(home, "task", top)
    adds_it_again(repo, tree)
    done = forget.finish(home)
    assert names(repo) == [tree.name]
    assert (tree / "staged.txt").exists()
    assert f"{tree} was left" in " ".join(done.left)  # type: ignore[attr-defined]


def test_HF12_a_row_of_the_version_before_deletes_nothing_without_proof(
    home: Home, repo: Path, tree: Path
) -> None:
    """Version 10 noted the path and the repository, and not which folder stood there."""
    adds_it_again(repo, tree)
    with home.db.tx() as tx:
        add = "INSERT INTO forget_todo(what, path, repo) VALUES ('file', ?, ?)"
        tx.execute(add, (str(tree), str(repo)))
    done = forget.finish(home)
    assert names(repo) == [tree.name]
    assert (tree / "staged.txt").exists()
    assert f"{tree} was left" in " ".join(done.left)  # type: ignore[attr-defined]
    assert forget.finish(home) == []
