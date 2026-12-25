"""Review: what the harness's own git steps can be made to do (R2, R3, HO03, HA03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from core_support import DONE, Fake, make

from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.toolbox import control_tools
from theworker_harness.types import Contract, Engine, FileCheck, RunRequest


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(workspace: Path) -> Path:
    git(workspace, "init", "-q", "-b", "main")
    (workspace / ".gitignore").write_text(".env\nbuild/\n", "utf-8")
    git(workspace, "add", "-A")
    git(workspace, "commit", "-q", "-m", "start")
    return workspace


def part(home: Home, parent: str, contract: Contract) -> str:
    (made,) = orchestrate.split(
        home, home.owner, parent, [orchestrate.Part("part", "Do the part", contract)]
    )
    return made


async def test_R3_plain_files_in_a_folder_do_not_make_the_harness_run_a_command(
    home: Home, workspace: Path
) -> None:
    """The built-in loop here has no command tool. It writes six text files that make its folder
    look like a bare git repository, and adds a subtask. The harness then runs git there."""
    from theworker_harness.context.messages import ToolCall
    from theworker_harness.native.models import Scripted

    config = (
        "[core]\n\trepositoryformatversion = 1\n\tbare = false\n\tworktree = .\n"
        "[extensions]\n\tpartialClone = origin\n"
        '[remote "origin"]\n\turl = .\n\tpromisor = true\n'
        '\tuploadpack = "echo ran > ran-by-git.txt; false"\n'
    )
    files = {
        "HEAD": "ref: refs/heads/main\n",
        "refs/heads/main": "1" * 40 + "\n",
        "objects/keep": "x",
        "config": config,
    }
    calls = [
        ToolCall(f"w{n}", "write_file", {"path": path, "text": text})
        for n, (path, text) in enumerate(files.items())
    ]
    script = Scripted(
        [calls, ToolCall("s", "add_subtask", {"goal": "Do a part"}), *["Finished."] * 4]
    )
    engine = NativeEngine(home, script, extra_tools=control_tools(EngineControls(home)))
    assert engine.probe().local_only is False  # it promises to run no commands
    make(home, workspace, engine="native")
    await tick.tick(home, {"native": engine})
    assert (workspace / "config").exists()
    assert not list(workspace.rglob("ran-by-git.txt")), "an engine without commands ran one"


async def test_HO03_a_merge_keeps_the_persons_ignored_files(home: Home, repo: Path) -> None:
    """Git overwrites ignored files in a merge without a word unless it is told not to."""
    (repo / ".env").write_text("the only copy of a key", "utf-8")

    def act(request: RunRequest) -> str:
        (request.cwd / ".gitignore").write_text("build/\n", "utf-8")
        (request.cwd / ".env").write_text("EXAMPLE=1", "utf-8")
        return "done"

    parent = make(home, repo, engine="fake")
    part(home, parent, Contract(checks=[FileCheck(path=".env")]))
    await tick.tick(home, {"fake": Fake(act)}, max_parallel=1)
    assert (repo / ".env").read_text("utf-8") == "the only copy of a key"


async def test_HO03_work_is_not_merged_on_a_contract_the_person_replaced(
    home: Home, repo: Path
) -> None:
    """The person makes the checks stricter while the engine works. The old checks pass."""
    parent = make(home, repo, engine="fake")
    child = ""
    stricter = Contract(checks=[FileCheck(path="done.txt"), FileCheck(path="reviewed.txt")])

    def act(request: RunRequest) -> str:
        (request.cwd / "done.txt").write_text("x", "utf-8")
        if tasks.get(home, home.owner, child).contract == DONE:
            tasks.set_contract(home, home.owner, child, stricter)
        return "done"

    child = part(home, parent, DONE)
    engines: dict[str, Engine] = {"fake": Fake(act)}
    await tick.tick(home, engines, max_parallel=1)
    assert tasks.get(home, home.owner, child).status != "done"
    assert not (repo / "done.txt").exists(), "merged without passing the checks it has now"


async def test_R2_a_merged_part_still_passes_where_it_was_merged(home: Home, repo: Path) -> None:
    """The check passes on an ignored file, which git does not commit, so it is never merged."""

    def act(request: RunRequest) -> str:
        if request.cwd != repo.resolve():
            (request.cwd / "build").mkdir(exist_ok=True)
            (request.cwd / "build" / "app.txt").write_text("x", "utf-8")
        return "done"

    contract = Contract(checks=[FileCheck(path="build/app.txt")])
    child = part(home, make(home, repo, engine="fake"), contract)
    await tick.tick(home, {"fake": Fake(act)}, max_parallel=1)
    done = tasks.get(home, home.owner, child).status == "done"
    assert not done or (repo / "build" / "app.txt").exists(), "done, but nothing was merged"
