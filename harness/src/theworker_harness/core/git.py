"""Git in a folder that an engine may have written to.

Git starts programs that a repository's own files name, so a few text files could make the harness
run a command for an engine that may run none. One rule prevents it: **no program is started that
the folder chose.** It has four parts:

- A repository is a folder with a `.git` in it, and that `.git` belongs to this folder. Files that
  only look like a bare repository are not one, and a `.git` that leads into another repository,
  or that names another folder as its work tree, is refused.
- Settings in the repository that name a program our steps would start are refused: content
  filters, merge drivers, and the extensions of git-lfs. The person's own settings, outside the
  repository, are theirs and stay in force.
- Everything else that could start one is switched off for each call: hooks, the file monitor,
  signing, housekeeping, credential helpers, and every kind of network access.
- A repository inside the work is refused, because git would run in it, with its settings. A
  submodule is looked at in the same way as the repository itself, and may stay.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ..engines.process import clean_env, resolve_program
from .errors import Refused

_TIMEOUT_S = 300
_PROGRAMS = re.compile(
    r"filter\..*\.(clean|smudge|process)|merge\..*\.driver|hook\..*\.command"
    r"|lfs\.(customtransfer|extension)\..*",
    re.IGNORECASE | re.DOTALL,
)
_OFF = (
    "safe.bareRepository=explicit",
    f"core.hooksPath={os.devnull}",
    "core.fsmonitor=false",
    "core.sshCommand=ssh",
    "core.askPass=",
    "credential.helper=",
    "commit.gpgsign=false",
    "merge.verifySignatures=false",
    "merge.autoStash=false",
    "submodule.recurse=false",
    "gc.auto=0",
    "maintenance.auto=false",
)
_OURS = ("user.name=TheWorker", "user.email=worker@localhost", "core.quotepath=false")


class Unsafe(Refused):
    """Git must not run here. The text says why and what the person can do."""


@dataclass(frozen=True)
class Repo:
    top: Path
    common: Path  # where branches and settings are; linked worktrees share it


def find(folder: Path) -> Repo | None:
    """The repository around a folder, once it is known to be safe to run git there."""
    folder = folder.resolve()
    top = next((p for p in (folder, *folder.parents) if os.path.lexists(p / ".git")), None)
    if top is None:
        return None
    settings = _settings(top)
    if not settings:
        return None  # a `.git` that git does not accept
    for key in settings:
        if _PROGRAMS.fullmatch(key):
            raise Unsafe(
                f"The settings of the git repository {top} name a program to start ({key})."
                " TheWorker does not start what a folder's own files choose. If you trust it, move"
                " this setting to your personal ones, with `git config --global`."
            )
    return Repo(top, _common(top, settings.get("core.worktree")))


def _settings(top: Path) -> dict[str, str]:
    """What the repository's own files set. The person's settings are left out."""
    out = must(top, "config", "--list", "--show-scope", "--includes", "-z").split("\0")
    pairs = zip(out[::2], out[1::2], strict=False)
    return dict(
        (key, value)
        for scope, entry in pairs
        if scope in ("local", "worktree")
        for key, _, value in [entry.partition("\n")]
    )


def _common(top: Path, worktree: str | None) -> Path:
    mark = top / ".git"
    if mark.is_dir() and not mark.is_symlink() and not mark.is_junction():
        if worktree is None and not (mark / "commondir").exists():
            return mark
    elif mark.is_file() and not mark.is_symlink():
        kind, _, where = mark.read_text("utf-8", errors="replace").partition(":")
        inner = (top / where.strip()).resolve()
        if kind == "gitdir" and (inner / "commondir").is_file():
            # A linked worktree is listed by the repository it belongs to.
            common = (inner / _line(inner / "commondir")).resolve()
            listed = inner.parent == common / "worktrees"
            if listed and (inner / _line(inner / "gitdir")).resolve() == mark:
                return common
        elif kind == "gitdir" and worktree and (inner / worktree).resolve() == top:
            return inner  # a submodule
    raise Unsafe(
        f"The .git in {top} leads to another place. TheWorker does not run git there."
        " Repair it, or choose another folder."
    )


def _line(path: Path) -> str:
    return path.read_text("utf-8", errors="replace").strip() if path.is_file() else ""


def refuse_nested(top: Path, base: str = "HEAD") -> None:
    """Call it before anything looks at the files: git would run inside such a repository. The
    submodules of the commit `base` are those the person has."""
    for folder in _submodule_folders(top):
        if not os.path.lexists(folder / ".git") and folder.is_dir() and any(folder.iterdir()):
            raise Unsafe(  # git calls it clean, and takes nothing of it into a commit
                f"The submodule {folder} is not checked out, but there are files in it, and no"
                " merge would bring them. Move them to another place."
            )
    for sub in submodules(top):
        entry = must(top, "ls-tree", base, "--", sub.relative_to(top).as_posix())
        _check_submodule(sub, entry)
        refuse_nested(sub)
    others = must(top, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    for name in (o for o in others if o.endswith("/")):
        if os.path.lexists(top / name / ".git"):
            raise Unsafe(
                f"{top / name} is a git repository of its own, and cannot be merged as part of"
                " this work. Remove its .git, or move the folder away. Then wake the task."
            )


def submodules(top: Path) -> list[Path]:
    """Those that are checked out."""
    return [sub for sub in _submodule_folders(top) if os.path.lexists(sub / ".git")]


def _submodule_folders(top: Path) -> list[Path]:
    listed = must(top, "ls-files", "-z", "--stage").split("\0")
    names = [entry.partition("\t")[2] for entry in listed if entry.startswith("160000 ")]
    return [top / name for name in names]


def _check_submodule(sub: Path, entry: str) -> None:
    """A merge brings the number of a commit, not the commit, and no change that is not in one."""
    found = find(sub)
    if found is None or found.top != sub.resolve():
        raise Unsafe(f"The .git in {sub}, a submodule, is damaged. Check it out again.")
    changed = must(sub, "status", "--porcelain", "-uno", "--ignore-submodules=dirty")
    commit = must(sub, "rev-parse", "HEAD")
    only_here = commit not in entry and not must(sub, "branch", "-r", "--contains", commit)
    if changed or only_here:
        raise Unsafe(
            f"The submodule {sub} has changes, and a merge would not bring them. Commit and push"
            " them there, or undo them."
        )


def carries(top: Path, name: str) -> bool:
    """Whether a file is in the index, so that a merge brings it along."""
    return bool(must(top, "ls-files", "-z", "--", f":(top,icase,literal){name}"))


def must(top: Path, *args: str) -> str:
    code, out, error = run(top, *args)
    if code != 0:
        raise RuntimeError(f"git {args[0]} failed in {top}: {error[:500]}")
    return out


@cache
def _program() -> tuple[str, ...]:
    return tuple(resolve_program("git", clean_env()))


def run(top: Path, *args: str) -> tuple[int, str, str]:
    """Exit code, output and errors. `top` is a repository's own folder, never one inside it."""
    env = clean_env(
        extra={
            "GIT_CEILING_DIRECTORIES": str(top.parent),
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
        }
    )
    settings = [part for setting in (*_OFF, *_OURS) for part in ("-c", setting)]
    done = subprocess.run(
        [*_program(), "-C", str(top), *settings, *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_TIMEOUT_S,
        creationflags=0x08000000 if sys.platform == "win32" else 0,  # no console window
        check=False,
    )
    return done.returncode, done.stdout.strip("\r\n"), done.stderr.strip()
