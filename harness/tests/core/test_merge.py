"""What a subtask made comes back to the parent folder only when it is proven (HO03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from core_support import PERSON, Clock, Fake, git_in, has, make, python, start_repo, writes

from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.types import (
    Contract,
    RunRequest,
)

pytest_plugins = ("core_fixtures",)


@pytest.fixture
def repo(workspace: Path) -> Path:
    return start_repo(workspace, {"readme.txt": "start\n"})


async def test_HO03_unproven_work_is_not_merged(home: Home, repo: Path, clock: Clock) -> None:
    start = git_in(repo, "rev-parse", "HEAD")
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", has("right"))])
    await tick.tick(home, {"fake": Fake(writes("wrong"))})
    assert tasks.get(home, "local", part).status == "waiting_wake"
    assert git_in(repo, "rev-parse", "HEAD") == start
    assert not (repo / "wrong").exists()
    # Work of a cancelled part stays on its branch.
    tasks.cancel(home, "local", part)
    await orchestrate.tidy(home)
    assert "wrong" in git_in(repo, "show", "--stat", f"worker/{part}")


async def test_HO03_uncommitted_changes_are_never_merged_over(
    home: Home, repo: Path, clock: Clock
) -> None:
    start = git_in(repo, "rev-parse", "HEAD")
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", has("a"))])

    def act(request: RunRequest) -> str:
        (repo / "readme.txt").write_text("the person is typing here\n", "utf-8")
        return str(writes("a")(request))

    engine = Fake(act)
    await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", part)
    assert (task.status, task.waiting_kind) == ("waiting_on", "person")
    assert "uncommitted changes" in (task.waiting_on or "")
    assert git_in(repo, "rev-parse", "HEAD") == start
    assert (repo / "readme.txt").read_text("utf-8") == "the person is typing here\n"
    git_in(repo, "commit", "-qam", "mine")
    tasks.wake_now(home, "local", part)
    engine.act = lambda r: "the parent's turn"
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", part).status == "done"
    assert len(tasks.runs(home, "local", part)) == 1  # merging needed no second engine run
    assert (repo / "readme.txt").read_text("utf-8") == "the person is typing here\n"
    assert (repo / "a").exists()


async def test_HO03_a_conflict_goes_to_the_person_or_back_to_the_engine(
    home: Home, repo: Path, clock: Clock
) -> None:
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", has("readme.txt"))])

    def act(request: RunRequest) -> str:
        (request.cwd / "readme.txt").write_text("from the engine\n", "utf-8")
        (repo / "readme.txt").write_text("from the person\n", "utf-8")
        git_in(repo, "commit", "-qam", "person")
        return ""

    engine = Fake(act)
    await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", part)
    assert (task.waiting_kind, "conflicts" in (task.waiting_on or "")) == ("person", True)
    assert "readme.txt" in (task.waiting_on or "")
    assert (repo / "readme.txt").read_text("utf-8") == "from the person\n"
    tree = home.path / "worktrees" / part
    assert git_in(tree, "status", "--porcelain") == ""
    assert (tree / "readme.txt").read_text("utf-8") == "from the engine\n"

    def solve(request: RunRequest) -> str:
        if request.cwd == repo:
            return ""
        subprocess.run(["git", "-C", str(request.cwd), "merge", "main"], capture_output=True)
        (request.cwd / "readme.txt").write_text("both\n", "utf-8")
        git_in(request.cwd, "commit", "-qam", "solved")
        return ""

    engine.act = solve
    tasks.answer(home, "local", part, "Keep both, please")
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "readme.txt").read_text("utf-8") == "both\n"


async def test_what_is_merged_is_what_was_proven(home: Home, repo: Path, clock: Clock) -> None:
    """The parent moves during the proof, in a way that breaks the check without a conflict."""
    (repo / "limit.txt").write_text("5", "utf-8")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "limit")
    parent = make(home, repo)
    moved = repo.parent / "moved"
    code = (
        "import pathlib, subprocess, sys\n"
        "ok = int(open('value.txt').read()) <= int(open('limit.txt').read())\n"
        f"flag, repo = pathlib.Path(r'{moved}'), r'{repo}'\n"
        "if not flag.exists():\n"
        "    flag.touch(); open(repo + '/limit.txt', 'w').write('1')\n"
        "    subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t',\n"
        "                    'commit', '-qam', 'lower'], check=True)\n"
        "sys.exit(not ok)"
    )
    contract = Contract(checks=[python(code)])
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", contract)])
    await tick.tick(home, {"fake": Fake(writes("value.txt", "3"))})
    assert tasks.get(home, "local", part).status == "waiting_wake"
    assert not (repo / "value.txt").exists()


async def test_a_person_confirming_a_part_also_merges_it(
    home: Home, repo: Path, clock: Clock
) -> None:
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", PERSON)])
    await tick.tick(home, {"fake": Fake(writes("a"))})
    assert tasks.confirm_done(home, "local", part, True) == "waiting_wake"
    assert not (repo / "a").exists()
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "a").exists()
