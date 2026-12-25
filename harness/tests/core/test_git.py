"""Git must not start what files in a folder name (HO03, HA03)."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import DONE, Fake, git_in, make, start_repo, writes

from theworker_harness.core import git, orchestrate, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import RunRequest

pytest_plugins = ("core_fixtures",)


@pytest.fixture
def repo(workspace: Path) -> Path:
    attributes = "*.txt filter=x merge=x diff=x\n"
    return start_repo(workspace, {".gitattributes": attributes, "a.txt": "start\n"})


MARK = "ran-by-git.txt"


@pytest.mark.parametrize(
    "key",
    [
        "filter.x.clean",
        "filter.x.smudge",
        "filter.x.process",
        "merge.x.driver",
        "lfs.customtransfer.x.path",
        "hook.x.command",
    ],
)
def test_HO03_a_setting_that_names_a_program_is_refused(
    home: Home, repo: Path, tmp_path: Path, key: str
) -> None:
    parent = make(home, repo)
    part = [orchestrate.Part("p", "Do it", DONE)]
    outside = tmp_path / "more.config"
    git_in(repo, "config", "--file", str(outside), key, f"echo x > {MARK}")
    git_in(repo, "config", "include.path", str(outside))  # also when it is in an included file
    with pytest.raises(Refused, match="name a program to start"):
        orchestrate.split(home, "local", parent, part)
    git_in(repo, "config", "--unset", "include.path")
    assert orchestrate.split(home, "local", parent, part)


async def test_HO03_what_an_engine_puts_in_the_settings_does_not_run(
    home: Home, repo: Path
) -> None:
    """Everything here is switched off or refused. The marker would show that something ran."""
    mark = (repo.parent / MARK).as_posix()
    program = f"echo x > '{mark}'; false"

    def act(request: RunRequest) -> str:
        for key in ("core.fsmonitor", "core.sshCommand", "gpg.program", "diff.x.textconv"):
            git_in(request.cwd, "config", key, program)
        git_in(request.cwd, "config", "commit.gpgsign", "true")
        hooks = repo / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        for name in ("pre-commit", "post-merge", "post-checkout", "reference-transaction"):
            (hooks / name).write_text(f"#!/bin/sh\necho x > '{mark}'\n", "utf-8", newline="\n")
            (hooks / name).chmod(0o755)
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "done.txt").exists()
    assert not Path(mark).exists()


async def test_HO03_a_filter_added_during_the_work_stops_the_merge(home: Home, repo: Path) -> None:
    mark = (repo.parent / MARK).as_posix()

    def act(request: RunRequest) -> str:
        git_in(request.cwd, "config", "filter.x.clean", f"echo x > '{mark}'; cat")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    task = tasks.get(home, "local", part)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert "filter.x.clean" in (task.waiting_on or "")
    assert not Path(mark).exists()
    git_in(repo, "config", "--unset", "filter.x.clean")
    tasks.wake_now(home, "local", part)
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", part).status == "done"


@pytest.mark.parametrize("how", ["leads to another place", "is damaged"])
async def test_HO03_a_work_folder_that_leads_to_another_repository_is_refused(
    home: Home, repo: Path, tmp_path: Path, how: str
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    git_in(other, "init", "-q")

    def act(request: RunRequest) -> str:
        (request.cwd / ".git").unlink()  # hidden on Windows, so it cannot be written over
        if how == "is damaged":
            git_in(request.cwd, "init", "-q")
        else:
            (request.cwd / ".git").write_text(f"gitdir: {other / '.git'}\n", "utf-8")
        return writes("done.txt")(request)  # type: ignore[return-value]

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    assert how in (tasks.get(home, "local", part).waiting_on or "")
    assert git_in(other, "status", "--porcelain") == ""


def test_HO03_a_git_folder_that_leads_elsewhere_is_refused(repo: Path, tmp_path: Path) -> None:
    assert git.find(repo / "missing" / "deeper") == git.Repo(
        repo.resolve(), repo.resolve() / ".git"
    )
    git_in(repo, "config", "core.worktree", str(tmp_path))
    with pytest.raises(git.Unsafe, match="leads to another place"):
        git.find(repo)


async def test_R3_the_harnesss_own_folder_is_not_for_writing(home: Home, workspace: Path) -> None:
    inner = home.path / "skills"
    inner.mkdir(exist_ok=True)
    for folder in (home.path, home.path.parent, inner):
        with pytest.raises(Refused, match="keeps its own data"):
            make(home, folder)
    make(home, home.path.parent, access="read_only")
    for allowed in ("workspaces", "worktrees"):
        own = home.path / allowed / "asha"
        own.mkdir(parents=True)
        make(home, own)
