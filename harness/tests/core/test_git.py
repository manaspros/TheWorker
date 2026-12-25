"""Git must not start what files in a folder name (HO03, HA03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from core_support import DONE, Fake, make, writes

from theworker_harness.core import git, orchestrate, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, RunRequest

pytest_plugins = ("core_fixtures",)

MARK = "ran-by-git.txt"


def sh(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(workspace: Path) -> Path:
    sh(workspace, "init", "-q", "-b", "main")
    (workspace / ".gitattributes").write_text("*.txt filter=x merge=x diff=x\n", "utf-8")
    (workspace / "a.txt").write_text("start\n", "utf-8")
    sh(workspace, "add", "-A")
    sh(workspace, "commit", "-q", "-m", "start")
    return workspace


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
    sh(repo, "config", "--file", str(outside), key, f"echo x > {MARK}")
    sh(repo, "config", "include.path", str(outside))  # also when it is in an included file
    with pytest.raises(Refused, match="name a program to start"):
        orchestrate.split(home, "local", parent, part)
    sh(repo, "config", "--unset", "include.path")
    assert orchestrate.split(home, "local", parent, part)


async def test_HO03_what_an_engine_puts_in_the_settings_does_not_run(
    home: Home, repo: Path
) -> None:
    """Everything here is switched off or refused. The marker would show that something ran."""
    mark = (repo.parent / MARK).as_posix()
    program = f"echo x > '{mark}'; false"

    def act(request: RunRequest) -> str:
        for key in ("core.fsmonitor", "core.sshCommand", "gpg.program", "diff.x.textconv"):
            sh(request.cwd, "config", key, program)
        sh(request.cwd, "config", "commit.gpgsign", "true")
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
        sh(request.cwd, "config", "filter.x.clean", f"echo x > '{mark}'; cat")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    task = tasks.get(home, "local", part)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert "filter.x.clean" in (task.waiting_on or "")
    assert not Path(mark).exists()
    sh(repo, "config", "--unset", "filter.x.clean")
    tasks.wake_now(home, "local", part)
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", part).status == "done"


async def test_HO03_a_repository_inside_the_work_is_refused(home: Home, repo: Path) -> None:
    mark = (repo.parent / MARK).as_posix()

    def act(request: RunRequest) -> str:
        inner = request.cwd / "inner"
        inner.mkdir()
        sh(inner, "init", "-q")
        (inner / ".gitattributes").write_text("* filter=x\n", "utf-8")
        (inner / "f.txt").write_text("one", "utf-8")
        sh(inner, "add", "-A")
        sh(inner, "commit", "-q", "-m", "inner")
        sh(inner, "config", "filter.x.clean", f"echo x > '{mark}'; cat")
        (inner / "f.txt").write_text("two", "utf-8")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    assert "a git repository of its own" in (tasks.get(home, "local", part).waiting_on or "")
    assert not Path(mark).exists()


@pytest.mark.parametrize("how", ["leads to another place", "is damaged"])
async def test_HO03_a_work_folder_that_leads_to_another_repository_is_refused(
    home: Home, repo: Path, tmp_path: Path, how: str
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    sh(other, "init", "-q")

    def act(request: RunRequest) -> str:
        (request.cwd / ".git").unlink()  # hidden on Windows, so it cannot be written over
        if how == "is damaged":
            sh(request.cwd, "init", "-q")
        else:
            (request.cwd / ".git").write_text(f"gitdir: {other / '.git'}\n", "utf-8")
        return writes("done.txt")(request)  # type: ignore[return-value]

    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    await tick.tick(home, {"fake": Fake(act)})
    assert how in (tasks.get(home, "local", part).waiting_on or "")
    assert sh(other, "status", "--porcelain") == ""


def test_HO03_a_git_folder_that_leads_elsewhere_is_refused(repo: Path, tmp_path: Path) -> None:
    assert git.find(repo / "missing" / "deeper") == git.Repo(
        repo.resolve(), repo.resolve() / ".git"
    )
    sh(repo, "config", "core.worktree", str(tmp_path))
    with pytest.raises(git.Unsafe, match="leads to another place"):
        git.find(repo)


def test_a_submodule_and_a_linked_worktree_are_fine(repo: Path, tmp_path: Path) -> None:
    linked = tmp_path / "linked"
    sh(repo, "worktree", "add", "-q", str(linked))
    found = git.find(linked)
    assert found == git.Repo(linked.resolve(), (repo / ".git").resolve())
    outer = tmp_path / "outer"
    outer.mkdir()
    sh(outer, "init", "-q")
    sh(outer, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(repo), "sub")
    inner = git.find(outer / "sub")
    assert inner is not None
    assert inner.top == (outer / "sub").resolve()


async def test_HO03_work_that_git_ignores_is_not_called_merged(home: Home, repo: Path) -> None:
    """Commands are left out: nobody can know which files a command read."""
    (repo / ".gitignore").write_text("done.txt\n", "utf-8")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "ignore")
    parent = make(home, repo)
    both = Contract(checks=[*DONE.checks, CommandCheck(argv=["git", "--version"])])
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", both)])
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    task = tasks.get(home, "local", part)
    assert "they need done.txt, which git ignores" in (task.waiting_on or "")
    sh(task.workspace, "add", "-f", "done.txt")
    tasks.wake_now(home, "local", part)
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "done.txt").read_text("utf-8") == "x"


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


@pytest.mark.parametrize("how", ["changed", "committed", "planted filter", "clean"])
async def test_HO03_what_was_changed_in_a_submodule_is_not_called_merged(
    home: Home, repo: Path, tmp_path: Path, how: str
) -> None:
    library = tmp_path / "library"
    library.mkdir()
    sh(library, "init", "-q")
    (library / "lib.txt").write_text("lib", "utf-8")
    sh(library, "add", "-A")
    sh(library, "commit", "-q", "-m", "lib")
    allow = ("-c", "protocol.file.allow=always")
    sh(repo, *allow, "submodule", "add", "-q", library.as_posix(), "lib")
    sh(repo, "commit", "-q", "-m", "submodule")
    mark = (tmp_path / MARK).as_posix()

    def act(request: RunRequest) -> str:
        sh(request.cwd, *allow, "submodule", "update", "--init", "-q")
        inner = request.cwd / "lib"
        if how in ("changed", "committed"):
            (inner / "lib.txt").write_text("other", "utf-8")
        if how == "committed":
            sh(inner, "commit", "-q", "-a", "-m", "only here")
            sh(request.cwd, "add", "-A")
            sh(request.cwd, "commit", "-q", "-m", "points to it")
        if how == "planted filter":
            sh(inner, "config", "filter.x.clean", f"echo x > '{mark}'; cat")
        return writes("done.txt")(request)  # type: ignore[return-value]

    (part,) = orchestrate.split(
        home, "local", make(home, repo), [orchestrate.Part("p", "Do it", DONE)]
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


async def test_HO03_a_work_folder_whose_files_were_never_written_gets_them(
    home: Home, repo: Path
) -> None:
    """As after a crash between making the folder and filling it."""
    (part,) = orchestrate.split(
        home, "local", make(home, repo), [orchestrate.Part("p", "Do it", DONE)]
    )
    root = tasks.get(home, "local", part).workspace
    root.parent.mkdir(parents=True, exist_ok=True)
    sh(repo, "worktree", "add", "-q", "--no-checkout", "-b", f"worker/{part}", str(root))
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "a.txt").read_text("utf-8") == "start\n"
