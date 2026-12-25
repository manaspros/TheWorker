from __future__ import annotations

import asyncio
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from core_support import PERSON, Clock, Fake, check_rules, make, python, writes

from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.core.orchestrate import Part
from theworker_harness.home import Home
from theworker_harness.types import (
    Contract,
    EngineEvent,
    FileCheck,
    Finished,
    Limits,
    RunRequest,
)

pytest_plugins = ("core_fixtures",)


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
    (workspace / "readme.txt").write_text("start\n", "utf-8")
    git(workspace, "add", "-A")
    git(workspace, "commit", "-q", "-m", "start")
    return workspace


def has(path: str) -> Contract:
    return Contract(checks=[FileCheck(path=path)])


def by_goal(home: Home, **acts: object) -> Fake:
    """An engine that does what the goal's first word says."""

    def act(request: RunRequest) -> str:
        goal = request.prompt.split("The task:\n")[1].split()[0]
        return acts[goal](request)  # type: ignore[operator,no-any-return]

    return Fake(act)


async def test_HO01_needs_run_in_order_and_the_rest_together(home: Home, workspace: Path) -> None:
    spans: dict[str, tuple[float, float]] = {}
    together = asyncio.Barrier(2)

    class Timed(Fake):
        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            loop = asyncio.get_running_loop()
            name = request.prompt.split("The task:\n")[1].split()[0]
            begun = loop.time()
            if name in ("a", "b"):
                await asyncio.wait_for(together.wait(), 10)  # passes only if both run at once
            spans[name] = (begun, loop.time())
            yield Finished("ok", "")

    parent = make(home, workspace, access="read_only", contract=Contract(checks=[python("pass")]))
    passing = Contract(checks=[python("pass")])
    ids = orchestrate.split(
        home,
        "local",
        parent,
        [
            Part("a", "a", passing),
            Part("b", "b", passing),
            Part("c", "c", passing, needs=("a", "b")),
        ],
    )
    assert tasks.get(home, "local", parent).waiting_kind == "subtasks"
    engine = Timed()
    await tick.tick(home, {"fake": engine}, max_parallel=3)
    assert [tasks.get(home, "local", i).status for i in ids] == ["done"] * 3
    assert spans["c"][0] >= max(spans["a"][1], spans["b"][1])
    # The parent's own checks ran when the last subtask ended. No engine was needed for it.
    assert tasks.get(home, "local", parent).status == "done"
    assert len(tasks.runs(home, "local", parent)) == 0
    check_rules(home)


async def test_HO01_a_need_that_failed_goes_to_the_person(
    home: Home, workspace: Path, clock: Clock
) -> None:
    parent = make(home, workspace)
    first, second = orchestrate.split(
        home, "local", parent, [Part("a", "a", has("a")), Part("b", "b", has("b"), needs=("a",))]
    )
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", second).waiting_kind == "event"
    tasks.cancel(home, "local", first)
    await tick.tick(home, {"fake": Fake()})
    task = tasks.get(home, "local", second)
    assert (task.waiting_kind, "ended as cancelled" in (task.waiting_on or "")) == ("person", True)


async def test_HO02_two_writers_get_their_own_worktrees_and_both_are_merged(
    home: Home, repo: Path
) -> None:
    folders: dict[str, Path] = {}

    def write(name: str) -> object:
        def act(request: RunRequest) -> str:
            folders[name] = request.cwd
            assert not (repo / name).exists()
            return str(writes(name)(request))

        return act

    parent = make(home, repo, contract=Contract(checks=[FileCheck(path=n) for n in "ab"]))
    ids = orchestrate.split(
        home, "local", parent, [Part("a", "a", has("a")), Part("b", "b", has("b"))]
    )
    await tick.tick(home, {"fake": by_goal(home, a=write("a"), b=write("b"))})
    assert len({*folders.values(), repo}) == 3
    assert [tasks.get(home, "local", i).waiting_on for i in ids] == [None, None]
    assert {tasks.get(home, "local", i).status for i in ids} == {"done"}
    assert (repo / "a").exists()
    assert (repo / "b").exists()
    assert git(repo, "status", "--porcelain") == ""
    assert tasks.get(home, "local", parent).status == "done"
    # Merged worktrees and branches are gone.
    assert git(repo, "worktree", "list").count("\n") == 0
    assert git(repo, "branch", "--list", "worker/*") == ""
    assert list((home.path / "worktrees").iterdir()) == []


async def test_a_later_part_builds_on_what_was_merged(home: Home, repo: Path) -> None:
    def second(request: RunRequest) -> str:
        assert (request.cwd / "a").read_text("utf-8") == "from a"
        return str(writes("b")(request))

    parent = make(home, repo, contract=Contract(checks=[FileCheck(path="b")]))
    orchestrate.split(
        home,
        "local",
        parent,
        [Part("a", "a", has("a")), Part("b", "b", has("b"), needs=("a",))],
    )
    await tick.tick(home, {"fake": by_goal(home, a=writes("a", "from a"), b=second)})
    assert tasks.get(home, "local", parent).status == "done"


async def test_HO03_unproven_work_is_not_merged(home: Home, repo: Path, clock: Clock) -> None:
    start = git(repo, "rev-parse", "HEAD")
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", has("right"))])
    await tick.tick(home, {"fake": Fake(writes("wrong"))})
    assert tasks.get(home, "local", part).status == "waiting_wake"
    assert git(repo, "rev-parse", "HEAD") == start
    assert not (repo / "wrong").exists()
    # Work of a cancelled part stays on its branch.
    tasks.cancel(home, "local", part)
    await orchestrate.tidy(home)
    assert "wrong" in git(repo, "show", "--stat", f"worker/{part}")


async def test_HO03_uncommitted_changes_are_never_merged_over(
    home: Home, repo: Path, clock: Clock
) -> None:
    start = git(repo, "rev-parse", "HEAD")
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
    assert git(repo, "rev-parse", "HEAD") == start
    assert (repo / "readme.txt").read_text("utf-8") == "the person is typing here\n"
    git(repo, "commit", "-qam", "mine")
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
        git(repo, "commit", "-qam", "person")
        return ""

    engine = Fake(act)
    await tick.tick(home, {"fake": engine})
    task = tasks.get(home, "local", part)
    assert (task.waiting_kind, "conflicts" in (task.waiting_on or "")) == ("person", True)
    assert "readme.txt" in (task.waiting_on or "")
    assert (repo / "readme.txt").read_text("utf-8") == "from the person\n"
    tree = home.path / "worktrees" / part
    assert git(tree, "status", "--porcelain") == ""
    assert (tree / "readme.txt").read_text("utf-8") == "from the engine\n"

    def solve(request: RunRequest) -> str:
        if request.cwd == repo:
            return ""
        subprocess.run(["git", "-C", str(request.cwd), "merge", "main"], capture_output=True)
        (request.cwd / "readme.txt").write_text("both\n", "utf-8")
        git(request.cwd, "commit", "-qam", "solved")
        return ""

    engine.act = solve
    tasks.answer(home, "local", part, "Keep both, please")
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "readme.txt").read_text("utf-8") == "both\n"


async def test_what_is_merged_is_what_was_proven(home: Home, repo: Path, clock: Clock) -> None:
    """The parent moves during the proof, in a way that breaks the check without a conflict."""
    (repo / "limit.txt").write_text("5", "utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "limit")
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


async def test_work_nobody_committed_is_kept(home: Home, repo: Path, clock: Clock) -> None:
    (repo / ".gitignore").write_text("secret.env\n__pycache__\n", "utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "ignore")
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", has("a"))])

    def act(request: RunRequest) -> str:
        (request.cwd / "secret.env").write_text("only here", "utf-8")
        return str(writes("a")(request))

    await tick.tick(home, {"fake": Fake(act)})
    assert tasks.get(home, "local", part).status == "done"
    assert (home.path / "worktrees" / part / "secret.env").read_text("utf-8") == "only here"
    kept = "SELECT count(*) FROM events WHERE type = 'worktree_kept'"
    await orchestrate.tidy(home)
    assert home.db.read().execute(kept).fetchone()[0] == 1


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


async def test_an_engine_can_add_parts_but_not_escape_the_limits(
    home: Home, workspace: Path, clock: Clock
) -> None:
    limits = Limits(max_tokens=300)
    task_id = make(home, workspace, limits=limits)
    made: list[str] = []

    def act(request: RunRequest) -> str:
        if not made:
            first = orchestrate.add_subtask(home, task_id, "part one", run_id=request.run_id)
            made.append(first)
            made.append(orchestrate.add_subtask(home, task_id, "part two", [first]))
            with pytest.raises(Refused):
                orchestrate.add_subtask(home, task_id, "x", [task_id])
        return ""

    engine = Fake(act)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).waiting_kind == "subtasks"
    assert tasks.get(home, "local", made[0]).waiting_kind == "person"
    for _ in range(3):
        tasks.answer(home, "local", made[0], "more")
        await tick.tick(home, {"fake": engine})
    child = tasks.get(home, "local", made[0])
    assert len(engine.requests) == 3  # 110 tokens each, for parent and part together
    assert child.waiting_kind == "budget"
    tasks.raise_limits(home, "local", task_id, max_tokens=1000)
    tasks.raise_limits(home, "local", made[0], max_tokens=1000)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 4
    tasks.cancel(home, "local", task_id)
    assert {tasks.get(home, "local", i).status for i in made} == {"cancelled"}
    check_rules(home)


def test_what_a_split_refuses(home: Home, workspace: Path) -> None:
    parent = make(home, workspace, access="read_only")
    for parts in (
        [Part("a", "a", needs=("b",)), Part("b", "b")],
        [Part("a", "a"), Part("a", "a")],
        [Part("a", "a", access="workspace_write")],
        [Part(str(n), "a") for n in range(21)],
    ):
        with pytest.raises(Refused):
            orchestrate.split(home, "local", parent, parts)
    assert tasks.list_(home, "local", parent_id=parent) == []
    above = parent
    for _ in range(orchestrate.MAX_DEPTH):
        (above,) = orchestrate.split(home, "local", above, [Part("a", "a")])
    with pytest.raises(Refused):
        orchestrate.split(home, "local", above, [Part("a", "a")])


async def test_a_work_folder_that_vanished_comes_back_with_its_commits(
    home: Home, repo: Path, clock: Clock
) -> None:
    parent = make(home, repo)
    (part,) = orchestrate.split(home, "local", parent, [Part("a", "a", has("b"))])
    await tick.tick(home, {"fake": Fake(writes("a"))})
    tree = home.path / "worktrees" / part
    tree.rename(home.path / "elsewhere")
    wake = tasks.get(home, "local", part).wake
    assert wake is not None
    clock.now = wake.due_at

    def act(request: RunRequest) -> str:
        assert (request.cwd / "a").exists()
        return str(writes("b")(request))

    await tick.tick(home, {"fake": Fake(act)})
    assert tasks.get(home, "local", part).status == "done"
    assert (repo / "a").exists()


def test_a_repository_without_commits_cannot_be_split(home: Home, workspace: Path) -> None:
    git(workspace, "init", "-q")
    parent = make(home, workspace)
    with pytest.raises(Refused, match="no commits"):
        orchestrate.split(home, "local", parent, [Part("a", "a")])
