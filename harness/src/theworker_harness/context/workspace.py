"""Files of one workspace: which exist, which may be read, and where a path really leads."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from ..types import ToolError
from . import clean

MAX_FILE_BYTES = 2_000_000
MAX_FILES = 20_000

_SKIPPED = """
.git .hg .svn node_modules .venv venv __pycache__ .mypy_cache .pytest_cache .ruff_cache .tox .next
.idea dist target
"""
_SECRETS = """
.env .env.* *.env .netrc _netrc .pgpass .npmrc .pypirc .git-credentials credentials
credentials.json id_rsa id_dsa id_ecdsa id_ed25519 *.pem *.key *.p12 *.pfx *.kdbx
"""
SKIPPED_FOLDERS = frozenset(_SKIPPED.split())
_SECRET_FOLDERS = frozenset({".git", ".ssh", ".aws", ".gnupg", ".azure", ".kube"})
_SECRET_NAMES = _SECRETS.split()
_NOT_SECRET = (".env.example", ".env.sample", ".env.template")


@dataclass(frozen=True)
class TextFile:
    path: str  # relative, forward slashes
    lines: tuple[str, ...]  # with keys hidden
    sha256: str  # of the file as it is

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def is_secret(relative: str) -> bool:
    parts = [part.casefold() for part in PurePosixPath(relative).parts]
    if any(part in _SECRET_FOLDERS for part in parts):
        return True
    name = parts[-1] if parts else ""
    return name not in _NOT_SECRET and any(fnmatchcase(name, p) for p in _SECRET_NAMES)


def locate(workspace: Path, given: str) -> tuple[Path, str]:
    """The real place of a path an engine gave, and its name relative to the workspace.

    Links are followed before the check, so a link that leads outside is refused. A hard link
    looks like any other file and cannot be told apart.
    """
    root = workspace.resolve()
    wanted = Path(given or ".")
    outside = ToolError(f"{given!r} is outside the workspace. Use a path inside it.")
    # Checked as text first: touching a \\server\share path would already contact the server.
    if wanted.is_absolute() or wanted.drive or wanted.root:
        base = next((b for b in (root, workspace) if wanted.is_relative_to(b)), None)
        if base is None:
            raise outside
        wanted = wanted.relative_to(base)
    if any(":" in part for part in wanted.parts) and os.name == "nt":
        raise outside
    try:
        real = (root / wanted).resolve()
    except (OSError, ValueError, RuntimeError):
        raise ToolError(f"{given!r} is not a usable path.") from None
    if not real.is_relative_to(root):
        raise outside
    relative = real.relative_to(root).as_posix()
    if is_secret(relative) or is_secret(wanted.as_posix()):
        raise ToolError(f"{given!r} may hold secrets, so TheWorker does not open it.")
    return real, relative


def read_text(workspace: Path, given: str) -> TextFile:
    relative, raw = _read(workspace, given)
    found = _decode(relative, raw)
    if found is None:
        raise ToolError(f"{relative!r} is not a text file.")
    return found


def text_hashes(workspace: Path, given: str) -> frozenset[str]:
    """The hashes of a file as it is, and with the line ends of either kind. Git may write the same
    file with others in a worktree than in the folder it was made from."""
    try:
        _, raw = _read(workspace, given)
    except (ToolError, OSError):
        return frozenset()
    unix = raw.replace(b"\r\n", b"\n")
    every = (raw, unix, unix.replace(b"\n", b"\r\n"))
    return frozenset(hashlib.sha256(text).hexdigest() for text in every)


def _read(workspace: Path, given: str) -> tuple[str, bytes]:
    real, relative = locate(workspace, given)
    if not real.is_file():
        raise ToolError(f"There is no file {relative!r}.")
    if real.stat().st_size > MAX_FILE_BYTES:
        raise ToolError(f"{relative!r} is larger than {MAX_FILE_BYTES:,} bytes.")
    return relative, real.read_bytes()


def _decode(relative: str, raw: bytes) -> TextFile | None:
    if b"\0" in raw[:8192]:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    # Not splitlines(): it also breaks at characters that editors do not count as line ends.
    lines = clean.lines(text.replace("\r\n", "\n")).split("\n")
    if lines[-1] == "":
        lines.pop()
    return TextFile(relative, tuple(lines), hashlib.sha256(raw).hexdigest())


def list_paths(workspace: Path) -> Iterator[tuple[str, os.stat_result]]:
    """Readable files in a fixed order. Links, secrets and generated folders are left out."""
    root = workspace.resolve()
    seen = 0
    for folder, names, files in os.walk(root):
        here = Path(folder)
        names[:] = sorted(
            n
            for n in names
            if n not in SKIPPED_FOLDERS
            and n.casefold() not in _SECRET_FOLDERS
            and not (here / n).is_symlink()
            and not (here / n).is_junction()
        )
        for name in sorted(files):
            path = here / name
            relative = path.relative_to(root).as_posix()
            if is_secret(relative) or path.is_symlink():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if stat.st_size > MAX_FILE_BYTES:
                continue
            seen += 1
            if seen > MAX_FILES:
                return
            yield relative, stat


def folder_state(workspace: Path) -> str:
    """Changes when any readable file is added, removed or changed."""
    digest = hashlib.sha256()
    for relative, stat in list_paths(workspace):
        digest.update(f"{relative}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def read_listed(workspace: Path, relative: str) -> TextFile | None:
    """A file named by `list_paths`, or None if it is not text or has gone."""
    try:
        return _decode(relative, (workspace.resolve() / relative).read_bytes())
    except OSError:
        return None
