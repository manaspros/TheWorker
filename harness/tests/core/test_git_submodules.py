"""Submodules: a merge brings the number of a commit, not the commit (HO03)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from core_support import DONE, Fake, git_in, make, start_repo, writes

from theworker_harness.core import git, orchestrate, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import RunRequest

pytest_plugins = ("core_fixtures",)


MARK = "ran-by-git.txt"


ALLOW = ("-c", "protocol.file.allow=always")
START = {".gitattributes": "*.txt filter=x merge=x diff=x\n", "a.txt": "start\n"}


@pytest.fixture
def repo(workspace: Path) -> Path:
    return start_repo(workspace, START)


def test_a_submodule_and_a_linked_worktree_are_fine(repo: Path, tmp_path: Path) -> None:
    linked = tmp_path / "linked"
    git_in(repo, "worktree", "add", "-q", str(linked))
    found = git.find(linked)
    assert found == git.Repo(linked.resolve(), (repo / ".git").resolve())
    outer = tmp_path / "outer"
    outer.mkdir()
    git_in(outer, "init", "-q")
    git_in(outer, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(repo), "sub")
    inner = git.find(outer / "sub")
    assert inner is not None
    assert inner.top == (outer / "sub").resolve()


@pytest.fixture(scope="module")
def made_once(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`git submodule add` takes seconds on Windows, so the tests share one and copy it."""
    folder = tmp_path_factory.mktemp("made")
    library = start_repo(folder / "library", {"lib.txt": "lib"})
    repo = start_repo(folder / "repo", START)
    git_in(repo, *ALLOW, "submodule", "add", "-q", library.as_posix(), "lib")
    git_in(repo, "commit", "-q", "-m", "submodule")
    return folder


@pytest.fixture
def with_library(made_once: Path, tmp_path: Path) -> Path:
    return Path(shutil.copytree(made_once / "repo", tmp_path / "with-library"))


@pytest.mark.parametrize("how", ["changed", "committed", "planted filter", "clean"])
async def test_HO03_what_was_changed_in_a_submodule_is_not_called_merged(
    home: Home, with_library: Path, tmp_path: Path, how: str
) -> None:
    mark = (tmp_path / MARK).as_posix()

    def act(request: RunRequest) -> str:
        git_in(request.cwd, *ALLOW, "submodule", "update", "--init", "-q")
        inner = request.cwd / "lib"
        if how in ("changed", "committed"):
            (inner / "lib.txt").write_text("other", "utf-8")
        if how == "committed":
            git_in(inner, "commit", "-q", "-a", "-m", "only here")
            git_in(request.cwd, "add", "-A")
            git_in(request.cwd, "commit", "-q", "-m", "points to it")
        if how == "planted filter":
            git_in(inner, "config", "filter.x.clean", f"echo x > '{mark}'; cat")
        return writes("done.txt")(request)  # type: ignore[return-value]

    (part,) = orchestrate.split(
        home, "local", make(home, with_library), [orchestrate.Part("p", "Do it", DONE)]
    )
    await tick.tick(home, {"fake": Fake(act)})
    task = tasks.get(home, "local", part)
    assert not Path(mark).exists()
    if how == "clean":
        assert task.status == "done", task.waiting_on
        await orchestrate.tidy(home)
        assert not task.workspace.exists()
    else:
        wanted = "filter.x.clean" if "filter" in how else "would not bring them"
        assert wanted in (task.waiting_on or "")
