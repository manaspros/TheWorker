"""Repositories inside the work, and files a merge would not bring (HO03)."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import DONE, Fake, git_in, make, start_repo, writes

from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, RunRequest

pytest_plugins = ("core_fixtures",)


@pytest.fixture
def repo(workspace: Path) -> Path:
    attributes = "*.txt filter=x merge=x diff=x\n"
    return start_repo(workspace, {".gitattributes": attributes, "a.txt": "start\n"})


MARK = "ran-by-git.txt"


async def test_HO03_a_repository_inside_the_work_is_refused(home: Home, repo: Path) -> None:
    mark = (repo.parent / MARK).as_posix()

    def act(request: RunRequest) -> str:
        inner = request.cwd / "inner"
        inner.mkdir()
        git_in(inner, "init", "-q")
        (inner / ".gitattributes").write_text("* filter=x\n", "utf-8")
        (inner / "f.txt").write_text("one", "utf-8")
        git_in(inner, "add", "-A")
        git_in(inner, "commit", "-q", "-m", "inner")
        git_in(inner, "config", "filter.x.clean", f"echo x > '{mark}'; cat")
        (inner / "f.txt").write_text("two", "utf-8")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    assert "a git repository of its own" in (tasks.get(home, "local", part).waiting_on or "")
    assert not Path(mark).exists()


async def test_HO03_work_that_git_ignores_is_not_called_merged(home: Home, repo: Path) -> None:
    """Commands are left out: nobody can know which files a command read."""
    (repo / ".gitignore").write_text("done.txt\n", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-q", "-m", "ignore")
    parent = make(home, repo)
    both = Contract(checks=[*DONE.checks, CommandCheck(argv=["git", "--version"])])
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", both)])
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    task = tasks.get(home, "local", part)
    assert "they need done.txt, which git ignores" in (task.waiting_on or "")
    git_in(task.workspace, "add", "-f", "done.txt")
    tasks.wake_now(home, "local", part)
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "done.txt").read_text("utf-8") == "x"


async def test_HO03_a_work_folder_whose_files_were_never_written_gets_them(
    home: Home, repo: Path
) -> None:
    """As after a crash between making the folder and filling it."""
    (part,) = orchestrate.split(
        home, "local", make(home, repo), [orchestrate.Part("p", "Do it", DONE)]
    )
    root = tasks.get(home, "local", part).workspace
    root.parent.mkdir(parents=True, exist_ok=True)
    git_in(repo, "worktree", "add", "-q", "--no-checkout", "-b", f"worker/{part}", str(root))
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "a.txt").read_text("utf-8") == "start\n"
