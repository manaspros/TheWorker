"""Subtasks: order, one git worktree per writing subtask, and merging after proof.

A subtask that writes in a git repository works in its own worktree, on a branch made from the
parent's commit at the moment it first starts, so it builds on subtasks that were merged before.
When its engine stops, its work is committed and the parent's newer commits are merged into its
branch. Then the checks run. If they pass, the parent moves forward to exactly the commit that was
proven, and only then is the subtask done. If the parent moved meanwhile, this starts over.

The person decides whenever git cannot go forward cleanly: a conflict, or uncommitted changes in
the parent's folder. We resolve nothing, stash nothing and force nothing. Git hooks do not run for
these steps, because a hook is code that no contract names.

Subtasks in a folder that is not a git repository share it. `tick` runs only one writer per folder
at a time.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
from pathlib import Path

from ..engines.process import clean_env, resolve_program
from ..home import Home
from ..store.db import new_id
from ..store.events import emit
from ..types import Access, Contract, Limits, PersonCheck
from . import life, tasks
from .errors import Refused
from .life import OPEN, Task
from .locks import held
from .workspace import CACHES

MAX_OPEN_SUBTASKS = 20
MAX_DEPTH = 3
_KEPT = "worktree_kept"
_GIT_TIMEOUT_S = 300
_ACCESS: tuple[Access, ...] = ("read_only", "workspace_write", "full")


@dataclass(frozen=True)
class Part:
    """One piece of a split. `needs` names earlier parts."""

    name: str
    goal: str
    contract: Contract | None = None
    needs: tuple[str, ...] = ()
    engine: str = "auto"
    model: str | None = None
    access: Access | None = None  # None means the parent's
    limits: Limits | None = None  # None means the parent's


@dataclass(frozen=True)
class Blocked:
    """Git cannot go on without the person. The text says what to do."""

    text: str


class Moved:
    """The parent has new commits, so what was proven is not what a merge would give."""


# --- Splitting ------------------------------------------------------------------------------------


def split(home: Home, owner: str, parent_id: str, parts: Sequence[Part]) -> list[str]:
    """Add subtasks for a person. The parent waits until all of them have ended."""
    parent = tasks.get(home, owner, parent_id)
    repo = _repo_for_subtasks(home, parent)
    with home.db.tx() as tx:
        parent = life.load(tx, parent_id, owner)
        if not parent.open:
            raise Refused(f"This task has already ended: {parent.status}.")
        if parent.repeats:
            raise Refused("This is a schedule. Split a task it created instead.")
        made: dict[str, str] = {}
        for part in parts:
            if part.name in made:
                raise Refused(f"Two parts are called {part.name!r}.")
            missing = [n for n in part.needs if n not in made]
            if missing:
                raise Refused(
                    f"{part.name!r} needs {missing[0]!r}, which must be listed before it."
                )
            made[part.name] = _add(
                tx, home, parent, part, repo, needs=[made[name] for name in part.needs]
            )
        if made and parent.status != "running":
            life.wait_on(tx, parent, life.On("subtasks", "Waiting for its subtasks."))
    return list(made.values())


def add_subtask(
    home: Home, parent_id: str, goal: str, needs: Sequence[str] = (), *, run_id: str | None = None
) -> str:
    """For an engine during its run. The person has set no checks for it, so they confirm it.

    It gets the parent's access and limits, and whatever it spends counts against the parent too.
    """
    repo = _repo_for_subtasks(home, life.load(home.db.read(), parent_id))
    with home.db.tx() as tx:
        parent, current = tasks.running(tx, parent_id, run_id)
        for other in needs:
            if life.load(tx, other, parent.owner).parent_id != parent_id:
                raise Refused("`needs` may only name subtasks of this task.")
        title = goal.strip().splitlines()[0][:120] if goal.strip() else ""
        part = Part(
            name=title,
            goal=goal,
            contract=Contract(checks=[PersonCheck(question=f"Is this part done? {title}")]),
            engine=parent.engine,
            model=parent.model,
        )
        task_id = _add(tx, home, parent, part, repo, needs=needs)
        emit(tx, parent.owner, "subtask_added", {"id": task_id}, task_id=parent_id, run_id=current)
    return task_id


def _add(
    tx: sqlite3.Connection,
    home: Home,
    parent: Task,
    part: Part,
    repo: Path | None,
    needs: Sequence[str],
) -> str:
    depth, above = 1, parent
    while above.parent_id is not None:
        above = life.load(tx, above.parent_id)
        depth += 1
    if depth > MAX_DEPTH:
        raise Refused(f"Subtasks can be at most {MAX_DEPTH} levels deep.")
    if life.open_subtasks(tx, parent.id) >= MAX_OPEN_SUBTASKS:
        raise Refused(f"A task can have at most {MAX_OPEN_SUBTASKS} open subtasks.")
    access = part.access or parent.access
    if _ACCESS.index(access) > _ACCESS.index(parent.access):
        raise Refused("A subtask cannot have more access than its parent.")
    task_id = new_id("task")
    workspace = parent.workspace
    if repo is not None and access != "read_only":
        workspace = home.path / "worktrees" / task_id / parent.workspace.relative_to(repo)
    return tasks.insert(
        tx,
        home,
        parent.owner,
        part.goal,
        workspace,
        title=part.name,
        engine=part.engine,
        model=part.model,
        access=access,
        contract=part.contract or Contract(),
        limits=part.limits or parent.limits,
        task_class=parent.task_class,
        parent_id=parent.id,
        needs=needs,
        task_id=task_id,
    )


def _repo_for_subtasks(home: Home, parent: Task) -> Path | None:
    """The git repository around the parent's folder, if its writers can get worktrees."""
    if parent.owner != home.owner:
        return None  # nothing runs on a shared server, not even git
    if not parent.workspace.is_dir():
        raise Refused(
            f"The folder {parent.workspace} does not exist yet. Let the task start first."
        )
    try:
        code, out, _ = _git(parent.workspace, "rev-parse", "--show-toplevel", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    if code != 0:
        raise Refused("This git repository has no commits. Commit once, then add subtasks.")
    top = Path(out.splitlines()[0]).resolve()
    return top if parent.workspace.resolve().is_relative_to(top) else None


# --- One subtask's worktree -----------------------------------------------------------------------


async def prepare(home: Home, task: Task) -> Blocked | None:
    """Make the worktree at the first start."""
    root = tasks.worktree_root(home, task)
    if root is None:
        return None
    repo = _parent_folder(home, task)
    return await asyncio.to_thread(_prepare, home, root, repo, _branch(task))


def _prepare(home: Home, root: Path, repo: Path, branch: str) -> Blocked | None:
    if root.exists():
        code, top, _ = _git(root, "rev-parse", "--show-toplevel")
        if code == 0 and Path(top).resolve() == root.resolve():
            return None
        return Blocked(f"The work folder {root} is damaged. Save what you need and delete it.")
    root.parent.mkdir(parents=True, exist_ok=True)
    with held(_lock(home, repo)):
        code, _, error = _git(repo, "worktree", "add", "-b", branch, str(root), "HEAD")
        if code != 0:
            # The branch may be left from a folder that is gone. Its commits are kept.
            _git(repo, "worktree", "prune")
            code, _, again = _git(repo, "worktree", "add", str(root), branch)
            error = f"{error} {again}"
    return None if code == 0 else Blocked(f"Git could not make a work folder: {error[:500]}")


async def bring_up_to_date(home: Home, task: Task) -> str | Blocked:
    """Commit the subtask's work and merge the parent's commits into it. Returns the commit."""
    root = tasks.worktree_root(home, task)
    if root is None:
        raise ValueError("this task has no worktree")
    return await asyncio.to_thread(_up_to_date, root, _parent_folder(home, task), task.title)


def _up_to_date(root: Path, repo: Path, title: str) -> str | Blocked:
    unfinished = _git(root, "diff", "--name-only", "--diff-filter=U")[1]
    if unfinished:
        return Blocked(f"A merge in {root} is not finished: {_names(unfinished)}. Finish it there.")
    _must(root, "add", "-A")
    if _git(root, "diff", "--cached", "--quiet")[0] != 0:
        _must(root, "commit", "--no-verify", "-m", title or "Subtask")
    base = _must(repo, "rev-parse", "HEAD")
    code, _, error = _git(root, "merge", "--no-verify", "--no-edit", base)
    if code != 0:
        files = _git(root, "diff", "--name-only", "--diff-filter=U")[1]
        _git(root, "merge", "--abort")
        what = f"in {_names(files)}" if files else f"({error[:300]})"
        return Blocked(
            f"This work conflicts with newer work {what}. Merge {base[:12]} in {root} yourself and "
            "wake the task, or answer to let the engine do it."
        )
    return _must(root, "rev-parse", "HEAD")


async def land(home: Home, task: Task, commit: str) -> Blocked | Moved | None:
    """Move the parent forward to the proven commit. None means it is there."""
    repo = _parent_folder(home, task)

    def locked() -> Blocked | Moved | None:
        # While one merge writes files, another would take them for uncommitted changes.
        with held(_lock(home, repo)):
            return _land(repo, commit)

    return await asyncio.to_thread(locked)


def _land(repo: Path, commit: str) -> Blocked | Moved | None:
    # Untracked files are safe: git refuses to move forward over them.
    if _must(repo, "status", "--porcelain", "--untracked-files=no"):
        return Blocked(
            f"The work is proven, but {repo} has uncommitted changes. Commit or stash them, then "
            "wake the task."
        )
    # Also succeeds when the commit is there already, merged just before a crash.
    code, _, error = _git(repo, "merge", "--ff-only", "--no-verify", commit)
    if code == 0:
        return None
    if _git(repo, "merge-base", "--is-ancestor", "HEAD", commit)[0] != 0:
        return Moved()
    return Blocked(f"The work is proven, but git could not merge it into {repo}: {error[:500]}")


# --- Cleaning up ----------------------------------------------------------------------------------


async def tidy(home: Home) -> None:
    """Remove the worktrees of ended subtasks, except those that hold work found nowhere else."""
    folder = home.path / "worktrees"
    if not folder.is_dir():
        return
    for root in sorted(folder.iterdir()):
        row = (
            home.db.read()
            .execute(
                f"SELECT p.workspace AS repo, t.owner FROM tasks t"  # noqa: S608
                f" JOIN tasks p ON p.id = t.parent_id WHERE t.id = ? AND t.status NOT IN {OPEN}"
                " AND NOT EXISTS (SELECT 1 FROM events WHERE task_id = t.id AND type = ?)",
                (root.name, _KEPT),
            )
            .fetchone()
        )
        if row is None:
            continue
        kept = await asyncio.to_thread(_remove, root, Path(row["repo"]), f"worker/{root.name}")
        if kept:
            with home.db.tx() as tx:
                emit(tx, row["owner"], _KEPT, {"path": str(root), "why": kept}, task_id=root.name)


def _remove(root: Path, repo: Path, branch: str) -> str | None:
    """None when removed, else why it was kept."""
    code, status, error = _git(root, "status", "--porcelain", "--ignored")
    if code != 0:
        return f"Git cannot read it: {error[:300]}"
    left = [
        name
        for line in status.splitlines()
        if not CACHES.intersection(Path(name := line[3:].strip('"')).parts)
    ]
    if left:
        return f"It has files that were never merged: {_names(chr(10).join(left))}"
    # Without --force git refuses if anything changed since we looked.
    code, _, error = _git(repo, "worktree", "remove", str(root))
    if code != 0:
        return f"Git did not remove it: {error[:300]}"
    _git(repo, "branch", "-d", branch)  # refuses while the branch has commits nobody merged
    return None


# --- Git ------------------------------------------------------------------------------------------


def _branch(task: Task) -> str:
    return f"worker/{task.id}"


def _parent_folder(home: Home, task: Task) -> Path:
    if task.parent_id is None:
        raise ValueError("a worktree belongs to a subtask")
    return life.load(home.db.read(), task.parent_id).workspace


@cache
def _top(repo: Path) -> str:
    return _must(repo, "rev-parse", "--show-toplevel")


def _lock(home: Home, repo: Path) -> Path:
    name = sha256(os.path.normcase(_top(repo)).encode()).hexdigest()[:16]
    return home.path / "locks" / f"{name}.lock"


def _names(lines: str) -> str:
    return ", ".join(lines.splitlines()[:5])


def _must(folder: Path, *args: str) -> str:
    code, out, error = _git(folder, *args)
    if code != 0:
        raise RuntimeError(f"git {args[0]} failed in {folder}: {error[:500]}")
    return out


@cache
def _program() -> tuple[str, ...]:
    return tuple(resolve_program("git", clean_env()))


def _git(folder: Path, *args: str) -> tuple[int, str, str]:
    env = clean_env(extra={"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
    done = subprocess.run(
        [
            *_program(),
            "-C",
            str(folder),
            *("-c", "user.name=TheWorker", "-c", "user.email=worker@localhost"),
            *("-c", "commit.gpgsign=false", "-c", "core.fsmonitor=false"),
            *("-c", f"core.hooksPath={os.devnull}", "-c", "core.quotepath=false"),
            *args,
        ],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_GIT_TIMEOUT_S,
        creationflags=0x08000000 if sys.platform == "win32" else 0,  # no console window
        check=False,
    )
    return done.returncode, done.stdout.strip("\r\n"), done.stderr.strip()
