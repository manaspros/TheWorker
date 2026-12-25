"""Second review: git in a folder an engine wrote to, and ordinary repositories (HO03, HA03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from core_support import DONE, Fake, make, writes

from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import RunRequest


def sh(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(folder: Path, name: str, text: str) -> None:
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, "utf-8")
    sh(folder, "add", "-A")
    sh(folder, "commit", "-q", "-m", name)


@pytest.fixture
def repo(workspace: Path) -> Path:
    sh(workspace, "init", "-q", "-b", "main")
    commit(workspace, "a.txt", "start\n")
    return workspace


def split(home: Home, parent: str) -> str:
    (part,) = orchestrate.split(home, "local", parent, [orchestrate.Part("p", "Do it", DONE)])
    return part


@pytest.mark.parametrize("when", ["onbranch:worker/**", "gitdir:**/worktrees/**"])
async def test_HA03_settings_that_count_only_in_the_work_folder_start_no_program(
    home: Home, repo: Path, when: str
) -> None:
    """`find` reads the settings in the parent's folder. Git reads them again in the new one, where
    `includeIf` can add a filter, and `worktree add` writes the files at once."""
    mark = repo.parent / "ran-by-git.txt"
    commit(repo, ".gitattributes", "*.txt filter=x\n")
    more = repo / ".git" / "more"
    more.write_text(f'[filter "x"]\n\tsmudge = "echo x > \'{mark.as_posix()}\'; cat"\n', "utf-8")
    sh(repo, "config", f"includeIf.{when}.path", str(more))
    split(home, make(home, repo))
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert not mark.exists(), "git ran a command that the folder's own files name"


async def test_HO03_a_submodule_the_engine_checked_out_is_no_obstacle(
    home: Home, repo: Path, tmp_path: Path
) -> None:
    """The build needs the submodule. The person is told to remove its .git, which breaks it."""
    library = tmp_path / "library"
    library.mkdir()
    sh(library, "init", "-q", "-b", "main")
    commit(library, "lib.txt", "lib\n")
    allow = ("-c", "protocol.file.allow=always")
    sh(repo, *allow, "submodule", "add", "-q", library.as_posix(), "lib")
    sh(repo, "commit", "-q", "-m", "submodule")

    def act(request: RunRequest) -> str:
        sh(request.cwd, *allow, "submodule", "update", "--init", "-q")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        return "done"

    part = split(home, make(home, repo))
    await tick.tick(home, {"fake": Fake(act)})
    task = tasks.get(home, "local", part)
    assert task.status == "done", task.waiting_on
