"""What a workspace looks like right now, as one hash, and paths that must stay inside it."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

# Written by tools, not by the work: a change here is neither progress nor a changed result.
CACHES = frozenset(
    {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache"}
    | {".mypy_cache", ".ruff_cache", ".tox", ".nox", ".gradle", ".next", ".turbo", ".cache"}
)
_WHOLE_FILE = 4_000_000
_MAX_FILES = 50_000


def inside(workspace: Path, relative: str) -> Path:
    """The real path of a workspace file. Raises ValueError if it leads outside, also by a link."""
    root = workspace.resolve(strict=True)
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"{relative} is outside the workspace")
    return path


def overlap(one: Path, other: Path) -> bool:
    """Whether one folder is the other, or lies in it. Upper and lower case count as the same."""
    a, b = (Path(str(p).casefold()) for p in (one, other))
    return a.is_relative_to(b) or b.is_relative_to(a)


def same_place(one: Path, other: Path) -> bool:
    """As `overlap`, also when they are named in different ways: by a link, a network name of this
    computer or a mount."""
    a, b = one.resolve(), other.resolve()
    return (
        overlap(a, b)
        or any(_is(above, b) for above in (a, *a.parents))
        or any(_is(above, a) for above in b.parents)
    )


def _is(one: Path, other: Path) -> bool:
    try:
        return one.samefile(other)
    except OSError:  # it is not there, or this user may not look at it
        return False


def file_hash(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fingerprint(workspace: Path) -> str:
    """Changes when a file is added, removed or edited. Links count as their target's name."""
    total = hashlib.sha256()
    for count, (name, path) in enumerate(files(workspace)):
        total.update(f"\0{name}\0{_state(path, count < _MAX_FILES)}".encode(errors="replace"))
    return total.hexdigest()


def _state(path: Path, read: bool) -> str:
    try:
        if path.is_symlink() or path.is_junction():
            return f"link {os.readlink(path)}"
        info = path.stat()
        if read and info.st_size <= _WHOLE_FILE:
            return file_hash(path)
        return f"{info.st_size} {info.st_mtime_ns}"
    except OSError as error:
        return f"unreadable {type(error).__name__}"


def files(root: Path) -> Iterator[tuple[str, Path]]:
    """Name and path of each file. Links are not followed, and `CACHES` are left out."""
    folders = [root]
    while folders:
        folder = folders.pop()
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            yield folder.relative_to(root).as_posix(), folder
            continue
        for path in entries:
            if path.name in CACHES:
                continue
            if path.is_dir() and not path.is_symlink() and not path.is_junction():
                folders.append(path)
            else:
                yield path.relative_to(root).as_posix(), path
