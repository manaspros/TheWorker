"""Subtasks: order, one git worktree per writing subtask, and merging after proof.

A subtask that writes in a git repository works in its own worktree, on a branch made from the
parent's commit at the moment it first starts, so it builds on subtasks that were merged before.
When its engine stops, its work is committed and the parent's newer commits are merged into its
branch. Then the checks run. If they pass, the parent moves forward to exactly the commit that was
proven, and only then is the subtask done. If the parent moved meanwhile, this starts over.

The person decides whenever git cannot go forward cleanly: a conflict, or uncommitted changes in
the parent's folder. We resolve nothing, stash nothing and force nothing. What git may start in a
folder an engine has written to is in git.py.

A merge brings only what is committed. If a file or receipt check needs a file that git ignores,
the subtask waits for the person instead of being done without it. What a command reads cannot be
known, so a command that passes only because of an ignored file is not noticed.

On Windows git goes through a junction and changes or deletes what is behind it. So work is put
aside and worktrees are removed without a git command that deletes: we do that by our own walk,
which never enters a link and holds every folder on its way (deleting.py), also for the entry that
git keeps about a worktree, and git then writes only files that are missing. Links to folders
outside are looked for right before each step, and after `add`. What stays is a moment, on Windows:
when a process puts a junction in place of a folder after our look at it and while git writes the
files of a merge or of a new work folder, git could write one of the same name elsewhere, and a
merge could change or delete one there.

Subtasks in a folder that is not a git repository share it. `tick` runs only one writer per folder
at a time.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import stat
import subprocess
import sys
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from pathlib import Path

from ..home import Home
from ..store.db import new_id
from ..store.events import emit
from ..types import Access, Contract, FileCheck, Limits, PersonCheck, ReceiptCheck
from . import deleting, git, life, tasks
from .errors import Refused
from .life import OPEN, Task
from .locks import held
from .workspace import CACHES

ASIDE = "refs/worker/failed/"  # and the run: what a model left whose work was not taken
MAX_OPEN_SUBTASKS = 20
MAX_DEPTH = 3
_KEPT = "worktree_kept"
_log = logging.getLogger(__name__)
_SHALLOW = "--ignore-submodules=dirty"  # do not run git inside submodules
_PLAIN = ("--no-ext-diff", "--no-textconv", _SHALLOW)
_QUIET = ("--no-verify", "--no-gpg-sign")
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
        bot_id=parent.bot_id,  # the same bot and owner, so the same connections and accounts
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
        repo = git.find(parent.workspace)
    except (OSError, subprocess.SubprocessError):
        return None  # git is not installed
    if repo is None:
        return None
    if git.run(repo.top, "rev-parse", "--verify", "--quiet", "HEAD")[0] != 0:
        raise Refused("This git repository has no commits. Commit once, then add subtasks.")
    return repo.top


# --- One subtask's worktree -----------------------------------------------------------------------


async def prepare(home: Home, task: Task) -> Blocked | None:
    """Make the worktree at the first start."""
    root = tasks.worktree_root(home, task)
    if root is None:
        return None
    folder = _parent_folder(home, task)
    return await asyncio.to_thread(_prepare, home, root, folder, _branch(task))


def _prepare(home: Home, root: Path, folder: Path, branch: str) -> Blocked | None:
    try:
        repo = _repo(folder)
        if root.exists():
            _own(root, repo)
            _fill(root)
            return None
        root.parent.mkdir(parents=True, exist_ok=True)
        with held(lock_of(home.path, repo)):
            # Without its files at first: some settings count only in the new folder, and must be
            # looked at before git writes files there.
            add = ("worktree", "add", "--no-checkout")
            code, _, error = git.run(repo.top, *add, "-b", branch, str(root), "HEAD")
            if code != 0:
                # The branch may be left from a folder that is gone. Its commits are kept. Not with
                # `prune`, which also takes the person's own, on a drive that is not connected.
                if not os.path.lexists(root):
                    strike(_entries(repo, root, standing=False), root)
                code, _, again = git.run(repo.top, *add, str(root), branch)
                error = f"{error} {again}"
        if code != 0:
            return Blocked(f"Git could not make a work folder: {error[:500]}")
        _own(root, repo)
        _fill(root)
    except (git.Unsafe, deleting.NotOurs) as unsafe:
        return Blocked(str(unsafe))
    return None


def _fill(root: Path) -> None:
    """Write the files of a new worktree. Git makes the index last, so a crash is noticed."""
    if not (root / git.must(root, "rev-parse", "--git-path", "index")).exists():
        if out := leads_out(root):
            raise git.Unsafe(f"{out[0]} leads to another place. Remove this link.")
        git.must(root, "reset", "--hard", "--quiet")


def _repo(folder: Path) -> git.Repo:
    found = git.find(folder)
    if found is None:
        raise git.Unsafe(f"{folder} is not in a git repository any more. Restore it.")
    return found


def _own(root: Path, repo: git.Repo) -> None:
    """The engine could have pointed its folder at another repository, or put a link to another
    folder in its place. Without its `.git`, git would work in a repository around it."""
    found = git.find(root)
    real = root.parent.resolve() / root.name
    if root.resolve() != real or found != git.Repo(real, repo.common):
        raise git.Unsafe(f"The work folder {root} is damaged. Save what you need and delete it.")


async def bring_up_to_date(home: Home, task: Task) -> str | Blocked:
    """Commit the subtask's work and merge the parent's commits into it. Returns the commit."""
    root = tasks.worktree_root(home, task)
    if root is None:
        raise ValueError("this task has no worktree")
    return await asyncio.to_thread(_up_to_date, root, _parent_folder(home, task), task.title)


def _up_to_date(root: Path, folder: Path, title: str) -> str | Blocked:
    try:
        repo = _repo(folder)
        _own(root, repo)
        base = git.must(repo.top, "rev-parse", "HEAD")
        git.refuse_nested(root, base)
        if unfinished := _conflicts(root):
            return Blocked(
                f"A merge in {root} is not finished: {_names(unfinished)}. Finish it there."
            )
        _add_all(root, lambda: _links_in(root, base))
        if git.run(root, "diff", *_PLAIN, "--cached", "--quiet")[0] != 0:
            git.must(root, "commit", *_QUIET, "-m", title or "Subtask")
        if out := _links_in(root, base):
            raise git.Unsafe(f"{out[0]} is a link to another folder. Remove it and wake the task.")
    except (git.Unsafe, OSError) as unsafe:
        return Blocked(str(unsafe))
    code, _, error = git.run(root, "merge", *_QUIET, "--no-edit", "--no-stat", base)
    if code != 0:
        files = _conflicts(root)
        git.run(root, "merge", "--abort")
        what = f"in {_names(files)}" if files else f"({error[:300]})"
        return Blocked(
            f"This work conflicts with newer work {what}. Merge {base[:12]} in {root} yourself and "
            "wake the task, or answer to let the engine do it."
        )
    return git.must(root, "rev-parse", "HEAD")


async def put_aside(home: Home, task: Task, run_id: str) -> bool:
    """Give the next model the folder as the parent has it. The work of `run_id`, which another
    model did and which failed its checks, is kept under a ref. Only in a worktree of our own: in a
    person's folder nothing is ever reset. False when the work is still in the folder."""
    root = tasks.worktree_root(home, task)
    if root is None:
        return False
    return await asyncio.to_thread(_put_aside, home, root, _parent_folder(home, task), run_id)


def _only_ours(home: Home, root: Path, repo: git.Repo) -> None:
    """Before anything is thrown away: this is the worktree that we made for this task, at its place
    and on its branch, and nothing in it leads out."""
    if root != home.path / "worktrees" / root.name or root.name in ("", ".", ".."):
        raise git.Unsafe(f"{root} is not a work folder of TheWorker.")
    if root.resolve() != home.path.resolve() / "worktrees" / root.name:
        raise git.Unsafe(f"{root} leads to another place.")
    _own(root, repo)
    if git.must(root, "rev-parse", "--symbolic-full-name", "HEAD") != (
        f"refs/heads/worker/{root.name}"
    ):
        raise git.Unsafe(f"{root} is not on its own branch.")


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def leads_out(root: Path) -> list[Path]:
    """Links inside to folders outside. On Windows git takes a junction for a folder: `add` would
    commit the files behind it, and `reset` would write over them. Elsewhere git
    sees only the link."""
    if sys.platform != "win32":
        return []

    def unreadable(error: OSError) -> None:
        raise error

    inside, out = root.resolve(), []
    for at, names, _ in os.walk(root, onerror=unreadable):  # it does not go through links
        for name in names:
            found = Path(at, name)
            if _is_link(found) and not found.resolve().is_relative_to(inside):
                out.append(found)
    return out


def _links_in(root: Path, base: str) -> list[Path]:
    return [link for link in leads_out(root) if _would_be_added(root, link, base)]


def _would_be_added(root: Path, link: Path, base: str) -> bool:
    """`add` leaves out what git ignores, unless something there is in the index already. If the
    commit `base` has something there, merging it would write through the link."""
    name = link.relative_to(root).as_posix()
    ignored = git.run(root, "check-ignore", "-q", "--", name)[0] == 0
    known = (("ls-files", "--", f":(top,literal){name}"), ("ls-tree", base, "--", name))
    return not ignored or any(git.run(root, *look)[1] for look in known)


def _add_all(root: Path, links: Callable[[], list[Path]]) -> None:
    """Put everything into the index, but nothing that is behind a link to another folder. We look
    before and after, so that what git took from there does not get into a commit."""
    out = links()
    if not out:
        git.must(root, "add", "-A")
        out = links()
        if out:
            git.must(root, "reset", "--mixed", "--quiet")
    if out:
        raise git.Unsafe(
            f"{out[0]} is a link to another folder, whose files would get into a commit. Remove the"
            " link, or let git ignore it. Then wake the task."
        )


def _put_aside(home: Home, root: Path, folder: Path, run_id: str) -> bool:
    ref = ASIDE + run_id
    try:
        repo = _repo(folder)
        _only_ours(home, root, repo)
        base = git.must(repo.top, "rev-parse", "HEAD")
        git.refuse_nested(root, base)
        if git.run(root, "rev-parse", "--verify", "--quiet", ref)[0] == 0:
            if not _all_kept(root, ref, base):
                return False  # half-done work of the next model, whose run was cut off
        else:
            if _conflicts(root):
                return False
            _add_all(root, lambda: leads_out(root))
            if git.run(root, "diff", *_PLAIN, "--cached", "--quiet")[0] != 0:
                git.must(root, "commit", *_QUIET, "-m", "Work of another model that failed")
            git.must(root, "update-ref", ref, "HEAD")
        return _go_to(root, base)
    except (git.Unsafe, RuntimeError, OSError, subprocess.SubprocessError):
        return False  # it goes on with what is there


def _all_kept(root: Path, ref: str, base: str) -> bool:
    """Whether everything here is in a commit that stays. A file that is missing is no work: we were
    interrupted while we deleted."""
    if git.must(root, "rev-parse", "HEAD") != git.must(root, "rev-parse", ref) and (
        git.run(root, "merge-base", "--is-ancestor", "HEAD", base)[0] != 0
    ):
        return False
    changed = git.must(root, "status", "--porcelain", "-z", "--no-renames", _SHALLOW).split("\0")
    return all(entry[:2].strip() == "D" for entry in changed if entry)


def _go_to(root: Path, base: str) -> bool:
    """From a folder of which everything is kept to the files of `base`. What git ignores stays.
    False when something is in the way."""
    _no_links(root)
    raw = git.must(root, "diff", *_PLAIN, "--raw", "-z", "--no-renames", "HEAD", base).split("\0")
    entries = list(zip(raw[::2], raw[1::2], strict=False))
    if any("160000" in entry.split(" ", 2)[1] + entry[1:7] for entry, _ in entries):
        return False  # a submodule: its files are not ours to move
    ours = [name for entry, name in entries if not entry.startswith(":000000")]
    if any(_shared(root / name) for name in ours):
        return False
    try:
        for name in ours:
            deleting.delete_inside(root.parent.parent, root, name)
    except (OSError, git.Unsafe):  # in use, for example: put back what is gone already
        _no_links(root)
        git.run(root, "checkout-index", "--all", "--quiet")
        return False
    git.must(root, "reset", "--mixed", "--quiet", base)
    git.run(root, "update-index", "-q", "--refresh")
    _no_links(root)
    # Without --force it goes over no file that is there.
    git.run(root, "checkout-index", "--all", "--quiet", "--index")
    return not git.must(root, "status", "--porcelain", _SHALLOW)


def _no_links(root: Path) -> None:
    if out := leads_out(root):
        raise git.Unsafe(f"{out[0]} leads to another place.")


def _shared(path: Path) -> bool:
    """Whether it is read-only and has a second name, perhaps outside. To make it writable here
    would make it writable there."""
    try:
        found = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(found.st_mode) and not found.st_mode & stat.S_IWRITE and found.st_nlink > 1


def protected(root: Path) -> str | None:
    """What would stop us in the middle of deleting a work folder. Looked for before we begin."""
    for name, _, files in os.walk(root):  # goes through no link
        if not os.lstat(name).st_mode & stat.S_IWRITE:
            return f"The folder {name} is read-only."
        # Elsewhere a read-only file can be deleted as it is.
        for file in files if sys.platform == "win32" else ():
            if _shared(path := Path(name, file)):
                return f"{path} is read-only and has another name in another place."
    return None


def _conflicts(root: Path) -> str:
    return git.run(root, "diff", *_PLAIN, "--name-only", "--diff-filter=U")[1]


async def land(home: Home, task: Task, commit: str) -> Blocked | Moved | None:
    """Move the parent forward to the proven commit. None means it is there."""
    root = tasks.worktree_root(home, task)
    if root is None:
        raise ValueError("this task has no worktree")
    folder = _parent_folder(home, task)

    def locked() -> Blocked | Moved | None:
        try:
            repo = _repo(folder)
            _own(root, repo)
        except git.Unsafe as unsafe:
            return Blocked(str(unsafe))
        if left := _left_behind(root, task):
            return Blocked(
                f"The checks pass in {root}, but they need {left}, which git ignores, so a merge"
                " would not bring it. Commit it there with `git add -f`, or change the check. Then"
                " wake the task."
            )
        # While one merge writes files, another would take them for uncommitted changes.
        with held(lock_of(home.path, repo)):
            return _land(repo.top, commit)

    return await asyncio.to_thread(locked)


def _left_behind(root: Path, task: Task) -> str:
    inner = task.workspace.relative_to(root)
    needed = [c.path for c in task.contract.checks if isinstance(c, FileCheck | ReceiptCheck)]
    return ", ".join(p for p in needed if not git.carries(root, (inner / p).as_posix()))


def _land(top: Path, commit: str) -> Blocked | Moved | None:
    # Git refuses to go over untracked files, and over ignored ones only if told so.
    if git.must(top, "status", "--porcelain", "--untracked-files=no", _SHALLOW):
        return Blocked(
            f"The work is proven, but {top} has uncommitted changes. Commit or stash them, then "
            "wake the task."
        )
    # Also succeeds when the commit is there already, merged just before a crash.
    code, _, error = git.run(
        top, "merge", "--ff-only", "--no-overwrite-ignore", *_QUIET, "--no-stat", commit
    )
    if code == 0:
        return None
    if git.run(top, "merge-base", "--is-ancestor", "HEAD", commit)[0] != 0:
        return Moved()
    return Blocked(f"The work is proven, but git could not merge it into {top}: {error[:500]}")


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
    await asyncio.to_thread(deleting.finish, home.path, "worktrees")


def _remove(root: Path, folder: Path, branch: str) -> str | None:
    """None when removed, else why it was kept."""
    try:
        repo = _repo(folder)
        _own(root, repo)
        git.refuse_nested(root)
        _no_links(root)
    except (git.Unsafe, OSError) as unsafe:
        return str(unsafe)
    if (root / git.must(root, "rev-parse", "--git-path", "locked")).exists():
        return "It is locked with `git worktree lock`."
    status = git.must(root, "status", "--porcelain", "--ignored", _SHALLOW)
    left = [
        name
        for line in status.splitlines()
        if not (
            CACHES.intersection(Path(name := line[3:].strip('"')).parts) and line.startswith("!!")
        )
    ]
    if left:
        return f"It has files that were never merged: {_names(chr(10).join(left))}"
    subs = git.submodules(root)
    if any(git.must(sub, "status", "--porcelain", _SHALLOW) for sub in subs):
        return "A submodule in it has files that are in no commit."
    try:
        if why := protected(root):
            return why
        home = root.parent.parent
        those = _entries(repo, root, standing=True)
        deleting.delete(home, root)
    except OSError as error:
        return f"Something in it is in use or protected: {error}"
    try:
        with held(lock_of(home, repo)):
            strike(those, root)
    except OSError as error:
        return f"Its files are deleted, but git still lists it: {error}"
    git.run(repo.top, "branch", "-d", branch)  # refuses while it has commits nobody merged
    left = [why for why in (made_again(root), *not_ours(those, root)) if why]
    return " ".join(left) or None


@dataclass(frozen=True)
class Listed:
    """What git keeps about one of our work folders: names in `worktrees` of the repository."""

    repo: git.Repo
    ours: dict[str, list[int]]  # proven to be ours, each with the mark it had when we looked
    others: list[str]  # they name our folder, and nothing proves that they are ours


def listed(folder: Path, root: Path, *, standing: bool) -> Listed | None:
    """Looked up before the files go. None when no git can be run there: then the entry stays, and
    git calls it prunable. Raises `NotOurs` when the person has locked it."""
    try:
        repo = git.find(folder)
    except (git.Unsafe, RuntimeError, OSError, subprocess.SubprocessError) as error:
        _log.warning("git's entry of %s stays: %s", root, error)
        return None
    return _entries(repo, root, standing=standing) if repo else None


def _entries(repo: git.Repo, root: Path, *, standing: bool) -> Listed:
    """Git names an entry after the folder it was made for, and our folders have names that nothing
    else has. So another name is never ours, whatever it says it belongs to. `standing`: our folder
    is still there. Without it, the entry must also be on the branch that we made for the folder."""
    ours: dict[str, list[int]] = {}
    others = []
    for name in deleting.entries(repo.common, root):
        try:
            if name == root.name and (standing or _on_our_branch(repo, name)):
                ours[name] = deleting.entry_mark(repo.common, name)
            else:
                others.append(name)
        except FileNotFoundError:
            pass  # it went meanwhile
    return Listed(repo, ours, others)


def only(those: Listed, noted: dict[str, list[int]]) -> Listed:
    """`those`, with nothing as ours that is not the very entry that was noted before."""
    ours = {name: was for name, was in those.ours.items() if noted.get(name) == was}
    return Listed(those.repo, ours, those.others + [n for n in those.ours if n not in ours])


def _on_our_branch(repo: git.Repo, name: str) -> bool:
    head = (repo.common / "worktrees" / name / "HEAD").read_bytes()
    return head.strip() == f"ref: refs/heads/worker/{name}".encode()


def strike(those: Listed, root: Path) -> None:
    """Take the work folder out of git's list. We do it, because `git worktree remove` and `prune`
    delete through a link that somebody puts there meanwhile. An entry that was made anew since we
    looked is somebody else's, and stays."""
    for name, was in those.ours.items():
        entry = partial(deleting.delete_entry, those.repo.common, name, root, was)
        with suppress(deleting.Replaced):
            deleting.patiently(entry)


def not_ours(those: Listed, root: Path) -> list[str]:
    return [
        f"git also lists {root} as {those.repo.common / 'worktrees' / name}. It could not be proven"
        " that this is ours, so it was left. Look into it before you run `git worktree prune`."
        for name in those.others
    ]


def made_again(root: Path) -> str | None:
    """After it was deleted: whether somebody has put something there. That is left."""
    if not os.path.lexists(root):
        return None
    return (
        f"{root} was deleted, but a program made it again at once. What is there now was left. End"
        " that program, and look into the folder."
    )


# --- Small things ---------------------------------------------------------------------------------


def _branch(task: Task) -> str:
    return f"worker/{task.id}"


def parent_folder(home: Home, task: Task) -> Path:
    """The folder that a subtask's work is merged into."""
    return _parent_folder(home, task)


def _parent_folder(home: Home, task: Task) -> Path:
    if task.parent_id is None:
        raise ValueError("a worktree belongs to a subtask")
    return life.load(home.db.read(), task.parent_id).workspace


def lock_of(home: Path, repo: git.Repo) -> Path:
    name = sha256(os.path.normcase(repo.common).encode()).hexdigest()[:16]
    return home / "locks" / f"{name}.lock"


def _names(lines: str) -> str:
    return ", ".join(lines.splitlines()[:5])
