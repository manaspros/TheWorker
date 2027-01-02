"""Pictures of a folder, taken before and after a run that may write, so that it can be undone.

Each folder has a private git repository under the home folder, and the person's folder is only its
work tree. Nothing is written into the person's `.git`, and no hook, filter or file monitor of
theirs runs: the private repository has its own settings, and the person's settings are not read for
it. The files are chosen here and not by git, so that links and junctions are never followed and
nested repositories are left alone.

Taking a picture never makes a run fail. Where there is none, that is written down and said.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import time
import tomllib
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from ..context.workspace import is_secret
from ..engines.process import clean_env, resolve_program
from ..home import Home
from ..store.db import new_id
from ..store.events import emit
from . import git
from .locks import held
from .workspace import CACHES

_log = logging.getLogger(__name__)

NONE = "pictures.none"  # the event that tells a task or chat that there is no picture
_REFS = "refs/pictures/"
_WAIT_S = 300
_GIT_S = 600
_WALK_S = 120
_MANY = 200  # new files
_RACY_NS = 2_000_000_000
_TICK_NS = 50_000_000  # the clock behind file times moves in steps of up to this
_LISTS = ("readonly", "empty", "links", "nested", "ignored", "secret", "unseen")
_PACKED = 16 * 1024 * 1024  # bytes of one file that goes through the pack
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
# What is left out of a folder that no git repository says anything about.
_LEFT_OUT = CACHES | {".env", ".DS_Store", "Thumbs.db"}
_LEFT_OUT_PATTERNS = (".env.*.local", ".env.local", ".env.production", ".env.development")
_NEVER = {".git", ".hg", ".svn"}
_SETTINGS = (
    f"core.hooksPath={os.devnull}",
    "core.fsmonitor=false",
    f"core.attributesFile={os.devnull}",
    f"core.excludesFile={os.devnull}",
    "core.autocrlf=false",
    "core.safecrlf=false",
    "core.ignorecase=false",
    "core.precomposeunicode=false",
    "core.longpaths=true",
    "core.protectNTFS=false",
    "core.protectHFS=false",
    "core.quotepath=false",
    "core.logAllRefUpdates=false",
    "core.fsync=committed",
    "core.fsyncMethod=batch",
    "gc.auto=0",
    "maintenance.auto=false",
    "user.name=TheWorker",
    "user.email=worker@localhost",
    "commit.gpgsign=false",
)
# Bytes go in and come out as they are: no line endings, filters or other encodings.
_ATTRIBUTES = "* -text -ident -filter -working-tree-encoding\n"


class NoPicture(Exception):
    """Why there is none, in words for the person."""


@dataclass(frozen=True)
class Settings:
    enabled: bool = True
    days: float = 14
    max_gb: float = 2  # of all pictures
    max_files: int = 100_000  # of one folder
    max_folder_gb: float = 2  # of one folder


def settings(home: Home) -> Settings:
    """`[undo]` in config.toml. What cannot be read counts as the default."""
    # The harness of a thrown away copy (skills/measure.py) has the person's config, not undo.
    if home.setting("undo.off"):
        return Settings(enabled=False)
    try:
        table = tomllib.loads(home.config_file.read_text("utf-8-sig")).get("undo", {})
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return Settings()
    if not isinstance(table, dict):
        return Settings()
    given: dict[str, Any] = {}
    if isinstance(table.get("enabled"), bool):
        given["enabled"] = table["enabled"]
    for name in ("days", "max_gb", "max_files", "max_folder_gb"):
        value = table.get(name)
        if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
            given[name] = value
    return Settings(**given)


# --- Where they are -------------------------------------------------------------------------------


def root(home: Home) -> Path:
    return home.path / "pictures"


def place(folder: Path) -> Path:
    """The folder as it is written down. Two names of one folder give one answer."""
    return Path(os.path.realpath(folder))


def repo_of(home: Home, folder: Path) -> Path:
    name = os.path.normcase(str(place(folder)))
    return root(home) / hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def repos(home: Home) -> Iterator[tuple[Path, Path]]:
    """Each private repository with the folder it is about."""
    with contextlib.suppress(FileNotFoundError):
        for repo in sorted(root(home).iterdir()):
            with contextlib.suppress(OSError):
                yield repo, Path((repo / "folder").read_text("utf-8"))


def lock(home: Home, repo: Path) -> contextlib.AbstractContextManager[None]:
    return held(home.path / "locks" / f"pictures-{repo.name}", _WAIT_S)


def long(path: Path | str) -> str:
    """The name that also works past 260 characters on Windows."""
    text = os.path.abspath(path)
    if sys.platform != "win32" or text.startswith("\\\\?\\"):
        return text
    return "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text


# --- Git ------------------------------------------------------------------------------------------


def _program() -> tuple[str, ...]:
    return tuple(resolve_program("git", clean_env()))


def run(
    repo: Path,
    *args: str,
    work: Path | None = None,
    index: Path | None = None,
    given: bytes | None = None,
) -> bytes:
    """Git in a private repository. Raises `NoPicture` when it fails."""
    extra = {
        "GIT_DIR": str(repo),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LITERAL_PATHSPECS": "1",
        "LC_ALL": "C",
    }
    if work is not None:
        extra["GIT_WORK_TREE"] = str(work)
    if index is not None:
        extra["GIT_INDEX_FILE"] = str(index)
    options = [part for setting in _SETTINGS for part in ("-c", setting)]
    done = subprocess.run(
        [*_program(), *options, *args],
        cwd=work or repo,
        env=clean_env(extra=extra),
        input=b"" if given is None else given,
        capture_output=True,
        timeout=_GIT_S,
        creationflags=_NO_WINDOW,
        check=False,
    )
    if done.returncode:
        why = done.stderr.decode("utf-8", "replace").strip()[:400]
        raise NoPicture(f"Git could not {args[0]}: {why}")
    return done.stdout


def _names(output: bytes) -> list[str]:
    return [os.fsdecode(part) for part in output.split(b"\0") if part]


def _given(names: Iterable[str]) -> bytes:
    return b"".join(os.fsencode(name) + b"\0" for name in names)


def _make(repo: Path, folder: Path) -> None:
    if not (repo / "HEAD").is_file():
        repo.mkdir(parents=True, exist_ok=True)
        run(repo, "init", "--quiet", "--bare", "--template=", str(repo))
    (repo / "info").mkdir(exist_ok=True)
    (repo / "info" / "attributes").write_text(_ATTRIBUTES, "utf-8")
    (repo / "folder").write_text(str(folder), "utf-8")


# --- Which files ----------------------------------------------------------------------------------


@dataclass
class Found:
    # Name with "/" -> size and time of the last change, which say whether to read it again.
    files: dict[str, list[int]] = field(default_factory=dict)
    readonly: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)  # folders with nothing in them
    links: list[str] = field(default_factory=list)
    nested: list[str] = field(default_factory=list)  # repositories of their own
    secret: list[str] = field(default_factory=list)  # may hold keys, so never stored
    unseen: list[str] = field(default_factory=list)  # could not be read; folders end with "/"
    ignored: list[str] = field(default_factory=list)  # folders end with "/"
    # Whether anything was left out only because an earlier picture left it out.
    forced: bool = False


def _is_link(entry: os.DirEntry[str]) -> bool:
    return entry.is_symlink() or entry.is_junction()


def _ask(folder: Path, name: str, entry: os.DirEntry[str]) -> os.stat_result:
    """Size and time from the file itself. The listing of a folder on Windows holds the old ones
    while a handle that writes is open, and after a write through another name of the file."""
    try:
        return os.stat(long(folder / name), follow_symlinks=False)
    except OSError:
        return entry.stat(follow_symlinks=False)


def find(home: Home, folder: Path, limits: Settings, *, hidden: Sequence[str] = ()) -> Found:
    """The files that a picture holds. `hidden` are names that an earlier picture left out, which
    stay out, also when the run has changed what git ignores."""
    folder = place(folder)
    ours = os.path.normcase(str(place(home.path)))
    ignore = _Ignore(home, folder)
    found, size = Found(), 0
    before = set(hidden)
    level = [""]
    deadline = time.monotonic() + _WALK_S
    while level:
        seen: list[tuple[str, os.DirEntry[str]]] = []
        for inner in level:
            try:
                with os.scandir(long(folder / inner)) as entries:
                    listed = list(entries)
            except OSError:
                if not inner:
                    raise NoPicture(f"{folder} could not be read.") from None
                found.unseen.append(inner)  # what cannot be read is not covered
                continue
            if not listed and inner:
                found.empty.append(inner.rstrip("/"))
            for entry in listed:
                name = inner + entry.name
                if entry.name.casefold() in _NEVER:
                    continue
                if _is_link(entry):
                    found.links.append(name)
                    continue
                if entry.is_dir(follow_symlinks=False):
                    name += "/"
                    if os.path.normcase(str(folder / name)) == ours:
                        continue
                    if os.path.lexists(long(folder / name / ".git")):
                        found.nested.append(name.rstrip("/"))
                        continue
                elif not entry.is_file(follow_symlinks=False):
                    continue
                if is_secret(name.rstrip("/")):
                    found.secret.append(name)
                    found.ignored.append(name)
                    continue
                seen.append((name, entry))
        skipped = ignore.among([name for name, _ in seen])
        level = []
        for name, entry in seen:
            if name in before:
                found.ignored.append(name)
                found.forced = found.forced or name not in skipped
            elif name in skipped:
                found.ignored.append(name)
            elif name.endswith("/"):
                level.append(name)
            else:
                info = _ask(folder, name, entry)
                found.files[name] = [info.st_size, info.st_mtime_ns]
                size += info.st_size
                if not info.st_mode & stat.S_IWRITE:
                    found.readonly.append(name)
        if len(found.files) > limits.max_files:
            raise NoPicture(
                f"The folder holds more than {limits.max_files:,} files. To allow more, set"
                " max_files under [undo] in config.toml."
            )
        if size > limits.max_folder_gb * 1024**3:
            raise NoPicture(
                f"The folder holds more than {limits.max_folder_gb:g} GB. To allow more, set"
                " max_folder_gb under [undo] in config.toml."
            )
        if time.monotonic() > deadline:
            raise NoPicture("Reading the folder took too long.")
    for name in ignore.tracked():  # ignored, but the person keeps them in git
        path = folder / name
        found.forced = found.forced or name in before
        if (
            name not in found.files
            and name not in before
            and not is_secret(name)
            and not leads_out(folder, name)
            and there(folder, name)
            and os.path.isfile(long(path))
            and not path.is_symlink()
        ):
            info = os.stat(long(path))
            found.files[name] = [info.st_size, info.st_mtime_ns]
    return found


def there(folder: Path, name: str) -> bool:
    """Whether the name is there with exactly these capitals. A file system that ignores them says
    that `Notes.txt` is there when `notes.txt` is."""
    return real_name(folder, name) == name


def real_name(folder: Path, name: str) -> str | None:
    """The name as the folder lists it, for one that the file system takes to be `name`."""
    at, found = folder, []
    for part in name.split("/"):
        try:
            with os.scandir(long(at)) as entries:
                listed = [entry.name for entry in entries]
        except OSError:
            return None
        if part not in listed:
            if not os.path.lexists(long(at / part)):
                return None
            part = next((n for n in listed if n.casefold() == part.casefold()), part)
        found.append(part)
        at = at / part
    return "/".join(found)


def leads_out(folder: Path, name: str) -> bool:
    """Whether a link or junction stands on the way to it."""
    at = folder
    for part in name.split("/")[:-1]:
        at = at / part
        if os.path.islink(long(at)) or os.path.isjunction(long(at)):
            return True
    return False


class _Ignore:
    """What git ignores here. In the person's own repository its rules are asked of git there,
    which reads and writes nothing else. Elsewhere our own repository is asked."""

    def __init__(self, home: Home, folder: Path) -> None:
        self._folder = folder
        self._repo = repo_of(home, folder)
        self._theirs: Path | None = None
        with contextlib.suppress(git.Unsafe, OSError, RuntimeError, subprocess.SubprocessError):
            found = git.find(folder)
            if found is not None:
                self._theirs = found.top
        if self._theirs is not None and self._theirs != folder:
            # A folder that the repository around it ignores as a whole has rules of its own.
            inner = folder.relative_to(self._theirs).as_posix() + "/"
            if git.run(self._theirs, "check-ignore", "-q", "--", inner)[0] == 0:
                self._theirs = None
        if self._theirs is None:
            _write_excludes(self._repo, folder)

    def among(self, names: list[str]) -> set[str]:
        names_out = {n for n in names if _left_out(n)} if self._theirs is None else set()
        asked = [n for n in names if n not in names_out]
        if not asked:
            return names_out
        # Without the index: git would compare every name with every tracked file. What is
        # tracked and ignored is added by `tracked`.
        args = ["check-ignore", "-z", "--stdin", "--no-index"]
        if self._theirs is None:
            done = _check_ignore(args, self._folder, _given(asked), repo=self._repo)
        else:
            done = _check_ignore(args, self._folder, _given(asked), top=self._theirs)
        return names_out | set(_names(done))

    def tracked(self) -> list[str]:
        if self._theirs is None:
            return []
        args = ["ls-files", "-z", "--cached", "--ignored", "--exclude-standard"]
        return _names(_check_ignore(args, self._folder, b"", top=self._theirs))


def _check_ignore(
    args: list[str],
    folder: Path,
    given: bytes,
    *,
    repo: Path | None = None,
    top: Path | None = None,
) -> bytes:
    extra = {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    if repo is not None:
        extra |= {"GIT_DIR": str(repo), "GIT_WORK_TREE": str(folder)}
        extra |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    else:
        assert top is not None  # noqa: S101
        extra["GIT_CEILING_DIRECTORIES"] = str(top.parent)
    off = ("core.fsmonitor=false", f"core.hooksPath={os.devnull}", "core.quotepath=false")
    done = subprocess.run(
        [*_program(), "-C", str(folder), *(p for s in off for p in ("-c", s)), *args],
        env=clean_env(extra=extra),
        input=given,
        capture_output=True,
        timeout=_GIT_S,
        creationflags=_NO_WINDOW,
        check=False,
    )
    if done.returncode not in (0, 1):
        why = done.stderr.decode("utf-8", "replace").strip()[:400]
        raise NoPicture(f"Git could not say what is ignored: {why}")
    return done.stdout


def _left_out(name: str) -> bool:
    last = name.rstrip("/").rpartition("/")[2]
    return last in _LEFT_OUT or any(fnmatchcase(last, p) for p in _LEFT_OUT_PATTERNS)


def _write_excludes(repo: Path, folder: Path) -> None:
    """The person's own exclude files, which hold what they never want in git, such as keys."""
    _make(repo, folder)
    parts: list[bytes] = []
    own = folder / ".git" / "info" / "exclude"
    everywhere = _global_excludes()
    for path in (own, everywhere):
        if path is not None:
            with contextlib.suppress(OSError):
                parts.append(path.read_bytes())
    (repo / "info" / "exclude").write_bytes(b"\n".join(parts))


def _global_excludes() -> Path | None:
    """The person's own exclude file. Git is asked once, and again when their settings change."""
    at_home = Path.home()
    base = os.environ.get("XDG_CONFIG_HOME") or str(at_home / ".config")
    own = os.environ.get("GIT_CONFIG_GLOBAL") or str(at_home / ".gitconfig")
    return _asked_for_excludes(
        own, _changed_at(own), _changed_at(os.path.join(base, "git", "config"))
    )


def _changed_at(path: str) -> int | None:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


@functools.lru_cache(maxsize=8)
def _asked_for_excludes(*_settings: object) -> Path | None:
    done = subprocess.run(
        [*_program(), "config", "--global", "--type=path", "--get", "core.excludesFile"],
        env=clean_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=_NO_WINDOW,
        check=False,
    )
    if said := os.fsdecode(done.stdout.strip()):
        return Path(said)
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "git" / "ignore"


# --- Taking one -----------------------------------------------------------------------------------


def commit(repo: Path, tree: str, meta: Mapping[str, Any], ref: str) -> str:
    said = json.dumps(meta, sort_keys=True).encode()
    made = run(repo, "commit-tree", tree, "-F", "-", given=said).decode().strip()
    run(repo, "update-ref", _REFS + ref, made)
    return made


def _git_dirs(folder: Path) -> tuple[Path, Path, Path] | None:
    """The repository around a folder: its top, the folder of its HEAD and index, and the folder of
    its branches. Only read here, so nothing has to be checked first."""
    top = next((p for p in (folder, *folder.parents) if os.path.lexists(p / ".git")), None)
    if top is None:
        return None
    own = top / ".git"
    with contextlib.suppress(OSError, UnicodeDecodeError):
        if own.is_file():
            own = top / own.read_text("utf-8").partition(":")[2].strip()
        shared = own / "commondir"
        common = own / shared.read_text("utf-8").strip() if shared.is_file() else own
        return top, own, common
    return None


def _head(folder: Path) -> str | None:
    """The commit the person's repository stands at. Read from its files: asking git twice for it
    was a fifth of the cost of a picture."""
    dirs = _git_dirs(folder)
    if dirs is None:
        return None
    _, own, common = dirs
    with contextlib.suppress(OSError, UnicodeDecodeError):
        said = (own / "HEAD").read_text("utf-8").strip()
        if not said.startswith("ref: "):
            return said or None
        ref = said.removeprefix("ref: ")
        if (common / ref).is_file():
            return (common / ref).read_text("utf-8").strip() or None
        if (common / "packed-refs").is_file():
            for line in (common / "packed-refs").read_text("utf-8").splitlines():
                ident, _, name = line.partition(" ")
                if name == ref:
                    return ident
    return None


# --- Nothing changed since the last one -----------------------------------------------------------


def _settled(changed: int, looked: int) -> bool:
    """Whether a file changed long enough before it was looked at that a later change would show in
    its time. A file system that keeps whole seconds or two needs seconds; NTFS and ext4 do not."""
    fine = changed % 100_000_000 != 0
    return changed < looked - (_TICK_NS if fine else _RACY_NS)


def _rules(folder: Path) -> list[list[Any]]:
    """The size and time of what can change which files are covered, besides the files of the
    folder: the person's index and exclude files, and the ignore files above the folder."""
    paths: list[Path] = []
    everywhere = _global_excludes()
    if everywhere is not None:
        paths.append(everywhere)
    dirs = _git_dirs(folder)
    if dirs is not None:
        top, own, common = dirs
        paths += [own / "index", common / "info" / "exclude", common / "config"]
        paths += [p / ".gitignore" for p in folder.parents if p == top or p.is_relative_to(top)]
    found: list[list[Any]] = []
    for path in paths:
        try:
            info = os.stat(long(path))
            found.append([str(path), info.st_size, info.st_mtime_ns])
        except OSError:
            found.append([str(path), None, None])
    return found


def _last(repo: Path) -> dict[str, Any] | None:
    """What the last picture of this folder held. None while an index is being written."""
    try:
        kept = json.loads((repo / "last").read_text("utf-8"))
        return kept if isinstance(kept, dict) and "tree" in kept and "plain" in kept else None
    except (OSError, ValueError):
        return None


def _as_before(folder: Path, last: Mapping[str, Any], limits: Settings) -> bool:
    """Whether the folder holds what `last` held: the same files by size and time, and nothing new.
    No git is started. A file written just before that picture does not count as the same, as it may
    have changed within the same tick of the clock."""
    files: dict[str, list[int]] = last["files"]
    known = set(files)
    ignored, nested = set(last["ignored"]), set(last["nested"])
    readonly, links, empty = set(last["readonly"]), set(), set()
    then = last["at"]
    size = sum(stat_[0] for stat_ in files.values())
    if len(files) > limits.max_files or size > limits.max_folder_gb * 1024**3:
        return False

    def unchanged(name: str, info: os.stat_result) -> bool:
        return (
            files[name] == [info.st_size, info.st_mtime_ns]
            and _settled(info.st_mtime_ns, then)
            and (not info.st_mode & stat.S_IWRITE) == (name in readonly)
        )

    seen: set[str] = set()
    level = [""]
    deadline = time.monotonic() + _WALK_S
    while level:
        inner = level.pop()
        try:
            with os.scandir(long(folder / inner)) as entries:
                listed = list(entries)
        except OSError:
            return False
        if not listed and inner:
            empty.add(inner.rstrip("/"))
        for entry in listed:
            name = inner + entry.name
            if entry.name.casefold() in _NEVER:
                if inner and entry.name.casefold() == ".git":
                    return False  # it is now a repository of its own, which is not covered
                continue
            if _is_link(entry):
                links.add(name)
            elif entry.is_dir(follow_symlinks=False):
                if name + "/" in ignored:
                    continue
                if name in nested:
                    if not os.path.lexists(long(folder / name / ".git")):
                        return False
                else:
                    level.append(name + "/")
            elif name in files:
                # The listing first, which costs nothing; then the file itself.
                if not unchanged(name, entry.stat(follow_symlinks=False)):
                    return False
                if not unchanged(name, _ask(folder, name, entry)):
                    return False
                seen.add(name)
            elif name not in ignored and entry.is_file(follow_symlinks=False):
                return False
        if time.monotonic() > deadline:
            return False
    for name in known - seen:  # tracked files inside a folder that is ignored
        try:
            if leads_out(folder, name) or not unchanged(name, os.lstat(long(folder / name))):
                return False
        except OSError:
            return False
    return links == set(last["links"]) and empty == set(last["empty"])


def _write_index(
    repo: Path,
    folder: Path,
    names: list[str],
    stats: Mapping[str, list[int]],
    last: Mapping[str, Any] | None,
) -> tuple[str, dict[str, list[int]], list[str]]:
    """The tree of exactly these files, what the index now holds, and what could not be read.

    The index is kept, and only a file whose size or time has changed is read again, as git itself
    decides it. Asking git to look at each file takes seconds for a large folder on Windows."""
    index = repo / "index"
    (repo / "index.lock").unlink(missing_ok=True)  # of a process that died; we hold our own lock
    if last is None or not index.is_file():
        index.unlink(missing_ok=True)
        then, seen, made = 0, {}, ""
    else:
        then, seen, made = last["at"], last["files"], last["tree"]
    there = set(names)
    # One written just before the last picture may have changed within the same tick of the clock.
    changed = [
        name
        for name in names
        if name not in seen
        or stats.get(name) is None
        or seen[name] != stats[name]
        or not _settled(stats[name][1], then)
    ]
    gone = sorted(set(seen) - there)
    (repo / "last").unlink(missing_ok=True)  # until the index is whole again
    if len(new := there - set(seen)) > _MANY:
        _pack(repo, folder, sorted(new))
    if gone:
        stale = ("update-index", "-z", "--force-remove", "--stdin")
        run(repo, *stale, work=folder, index=index, given=_given(gone))
    added = changed
    if changed or not made:
        add = ("update-index", "-z", "--add", "--replace", "--stdin")
        try:
            run(repo, *add, work=folder, index=index, given=_given(changed))
        except NoPicture:
            added = [name for name in changed if _readable(folder / name)]
            if len(added) == len(changed):
                raise
            run(repo, *add, work=folder, index=index, given=_given(added))
    unread = sorted(set(changed) - set(added))
    if old := [name for name in unread if name in seen]:  # never an older copy in its place
        stale = ("update-index", "-z", "--force-remove", "--stdin")
        run(repo, *stale, work=folder, index=index, given=_given(old))
    if changed or gone or not made:
        made = run(repo, "write-tree", index=index).decode().strip()
    kept = {name: stats[name] for name in names if name in stats and name not in unread}
    return made, kept, unread


def _pack(repo: Path, folder: Path, names: Sequence[str]) -> None:
    """Many new files go into one pack first. One object file each is many times slower on Windows.
    What fails here is written by `update-index` anyway."""
    command = [*_program(), *(p for s in _SETTINGS for p in ("-c", s)), "fast-import", "--quiet"]
    env = clean_env(extra={"GIT_DIR": str(repo), "GIT_CONFIG_GLOBAL": os.devnull})
    process = subprocess.Popen(
        command, cwd=repo, env=env, stdin=subprocess.PIPE, creationflags=_NO_WINDOW
    )
    assert process.stdin is not None  # noqa: S101
    with contextlib.suppress(OSError), process.stdin as stream:
        for name in names:
            path = long(folder / name)
            with contextlib.suppress(OSError):
                if os.path.getsize(path) <= _PACKED:
                    with open(path, "rb") as file:
                        data = file.read()
                    stream.write(b"blob\ndata %d\n%b\n" % (len(data), data))
    process.wait(_GIT_S)


def _readable(path: Path) -> bool:
    try:
        with open(long(path), "rb") as file:
            file.read(1)
    except OSError:
        return False
    return True


def take(
    home: Home,
    folder: Path,
    entry: str,
    phase: str,
    *,
    task: str | None = None,
    chat: str | None = None,
    run_id: str | None = None,
) -> None:
    """A picture of the folder as `phase` of `entry`. Raises `NoPicture`.

    When nothing changed since the last one, that one is used again, and no git looks at the
    folder."""
    folder = place(folder)
    limits = settings(home)
    repo = repo_of(home, folder)
    with lock(home, repo):
        _make(repo, folder)
        started = time.time_ns()
        last = _last(repo)
        head = _head(folder)
        rules = _rules(folder)
        again = last is not None and last["rules"] == rules and _as_before(folder, last, limits)
        # A listing that an earlier picture shaped stands only where that one left out the same.
        if again and last is not None and last["ref"] != f"{entry}/before":
            again = last["plain"]
            if again and phase == "after":
                first = read(repo, entry, "before")
                again = first is not None and all(
                    first.meta.get(name, []) == last[name] for name in _LISTS
                )
        elif again and last is not None and phase == "before":
            again = last["plain"]
        # The second picture of a run that changed nothing is the first one.
        if (
            again
            and last is not None
            and last["ref"] == f"{entry}/before"
            and phase == "after"
            and last["head"] == head
        ):
            run(repo, "update-ref", f"{_REFS}{entry}/after", last["commit"])
            return
        if again and last is not None:
            made, kept = last["tree"], last["files"]
            listed = {name: last[name] for name in _LISTS}
            started, plain = last["at"], last["plain"]
        else:
            made, kept, listed, plain = _look(home, folder, repo, entry, phase, limits, last)
        meta = {
            "entry": entry,
            "phase": phase,
            "kind": "run",
            "task": task,
            "chat": chat,
            "run": run_id or entry,
            "at": time.time(),
            "n": time.time_ns(),
            "folder": str(folder),
            "head": head,
            **listed,
        }
        ref = f"{entry}/{phase}"
        now = {"at": started, "files": kept, "tree": made, "ref": ref, "rules": rules, **listed}
        now |= {"head": head, "commit": commit(repo, made, meta, ref), "plain": plain}
        (repo / "last").write_text(json.dumps(now), "utf-8")


def _look(
    home: Home,
    folder: Path,
    repo: Path,
    entry: str,
    phase: str,
    limits: Settings,
    last: Mapping[str, Any] | None,
) -> tuple[str, dict[str, list[int]], dict[str, list[str]], bool]:
    """Read the folder: the tree, the files of it, what else a picture says, and whether a look
    without any earlier picture would have found the same."""
    held: Iterable[str] = ()
    hidden: list[str] = []
    if phase == "after":
        if last is not None and last["ref"] == f"{entry}/before":
            held, first = last["files"], last
        elif before := read(repo, entry, "before"):
            held, first = tree(repo, before.tree), before.meta
        else:
            first = {"ignored": [], "nested": []}
        # A repository inside stays not covered, also when the run removed its `.git`.
        hidden = [*first["ignored"], *(f"{name}/" for name in first["nested"])]
    found = find(home, folder, limits, hidden=hidden)
    names = set(found.files)
    # What the first picture held is looked at in the second, also if it is ignored now.
    skipped = tuple(name for name in hidden if name.endswith("/"))
    for name in held:
        if name not in names and not name.startswith(skipped) and not leads_out(folder, name):
            path = folder / name
            if (
                there(folder, name)
                and os.path.isfile(long(path))
                and not os.path.islink(long(path))
            ):
                names.add(name)
                found.forced = True  # ignored now
    made, kept, unread = _write_index(repo, folder, sorted(names), found.files, last)
    listed = {name: getattr(found, name) for name in _LISTS}
    listed["unseen"] = sorted({*listed["unseen"], *unread})
    return made, kept, listed, not found.forced


# --- Reading them ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Picture:
    ref: str
    tree: str
    meta: dict[str, Any]


def _pictures(repo: Path) -> Iterator[Picture]:
    form = "%(refname)%00%(tree)%00%(contents)%01"
    try:
        said = run(repo, "for-each-ref", f"--format={form}", _REFS)
    except (NoPicture, OSError):
        return
    for record in said.split(b"\x01"):
        parts = record.strip(b"\n").split(b"\0")
        if len(parts) == 3:
            with contextlib.suppress(ValueError):
                ref = parts[0].decode().removeprefix(_REFS)
                yield Picture(ref, parts[1].decode(), json.loads(parts[2]))


@dataclass(frozen=True)
class Entry:
    """A run, or an undo or redo: how the folder was before and after it."""

    repo: Path
    id: str
    before: Picture
    after: Picture | None  # None when the run was cut off

    @property
    def meta(self) -> dict[str, Any]:
        return self.before.meta

    @property
    def folder(self) -> Path:
        return Path(self.meta["folder"])


def entries(repo: Path) -> list[Entry]:
    """Oldest first."""
    found: dict[str, dict[str, Picture]] = {}
    for one in _pictures(repo):
        name, _, phase = one.ref.rpartition("/")
        found.setdefault(name, {})[phase] = one
    made = [
        Entry(repo, name, phases["before"], phases.get("after"))
        for name, phases in found.items()
        if "before" in phases
    ]
    return sorted(made, key=lambda e: e.meta["n"])


def read(repo: Path, entry: str, phase: str) -> Picture | None:
    return next((p for p in _pictures(repo) if p.ref == f"{entry}/{phase}"), None)


def tree(repo: Path, ref: str) -> dict[str, tuple[str, str]]:
    """Name -> (mode, object) of each file of a tree."""
    said = run(repo, "ls-tree", "-r", "-z", "--full-tree", ref)
    found = {}
    for line in said.split(b"\0"):
        if line:
            head, _, name = line.partition(b"\t")
            mode, _, ident = head.decode().split(" ")
            found[os.fsdecode(name)] = (mode, ident)
    return found


def blob(repo: Path, ident: str) -> bytes:
    return run(repo, "cat-file", "blob", ident)


# --- Around a run ---------------------------------------------------------------------------------


def wanted(home: Home, folder: Path) -> bool:
    """Our own work folders are not the person's, and are not pictured."""
    return (
        settings(home).enabled
        and folder.is_dir()
        and not place(folder).is_relative_to(place(home.path))
    )


def _try(
    home: Home,
    folder: Path,
    run_id: str,
    phase: str,
    owner: str,
    task: str | None,
    chat: str | None,
) -> bool:
    entry = run_id
    try:
        take(home, folder, entry, phase, task=task, chat=chat, run_id=run_id)
        if phase == "after":
            (repo_of(home, folder) / "none").unlink(missing_ok=True)
        return True
    except Exception as error:  # a run never fails because of a picture
        why = str(error) if isinstance(error, NoPicture | TimeoutError) else type(error).__name__
        _log.warning("no picture of %s: %s", folder, why, exc_info=not isinstance(error, NoPicture))
        with contextlib.suppress(Exception):
            repo = repo_of(home, folder)
            _make(repo, place(folder))
            note = {"run": run_id, "task": task, "chat": chat, "why": why, "at": time.time()}
            (repo / "none").write_text(json.dumps(note), "utf-8")
            with home.db.tx() as tx:
                text = f"No picture of {folder}, so this cannot be undone. {why}"
                emit(tx, owner, NONE, {"text": text}, task_id=task, chat_id=chat, run_id=run_id)
        return False


@contextlib.asynccontextmanager
async def around(
    home: Home,
    folder: Path,
    run_id: str,
    owner: str,
    *,
    task: str | None = None,
    chat: str | None = None,
) -> AsyncIterator[None]:
    """A picture before what runs inside, and one after it, however it ends."""
    if owner != home.owner or not wanted(home, folder):
        yield
        return
    from . import undo

    with contextlib.suppress(Exception):
        await asyncio.to_thread(undo.recover, home)  # no run starts on a half-undone folder
    taken = await asyncio.to_thread(_try, home, folder, run_id, "before", owner, task, chat)
    try:
        yield
    finally:
        if taken:
            await _to_the_end(_try, home, folder, run_id, "after", owner, task, chat)


async def _to_the_end(act: Callable[..., object], *args: object) -> None:
    """In a thread, and waited for also when the run is being stopped: it gets its second
    picture."""
    work = asyncio.ensure_future(asyncio.to_thread(act, *args))
    stopped = None
    while not work.done():
        try:
            await asyncio.shield(work)
        except asyncio.CancelledError as error:
            stopped = error
    if stopped is not None:
        raise stopped


def last_none(home: Home, folder: Path) -> dict[str, Any] | None:
    """Why the last run in this folder has no picture, if so."""
    with contextlib.suppress(OSError, ValueError):
        note: dict[str, Any] = json.loads((repo_of(home, folder) / "none").read_text("utf-8"))
        return note
    return None


# --- Removing them --------------------------------------------------------------------------------


def size(home: Home) -> int:
    """Bytes of all pictures."""
    total = 0
    for path, _, names in os.walk(long(root(home))):
        for name in names:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(path, name)).st_size
    return total


def delete_repo(repo: Path) -> None:
    def writable(function: Any, path: str, _error: BaseException) -> None:
        os.chmod(path, stat.S_IWRITE)  # git's objects are read-only
        function(path)

    if os.path.lexists(repo):
        shutil.rmtree(long(repo), onexc=writable)


def drop(repo: Path, names: Iterable[str]) -> None:
    """Take entries out with all that only they held. The caller holds the lock."""
    gone = set(names)
    refs = [p.ref for p in _pictures(repo) if p.ref.rpartition("/")[0] in gone]
    for ref in refs:
        run(repo, "update-ref", "-d", _REFS + ref)
    if not next(_pictures(repo), None) and not (repo / "journal.json").exists():
        delete_repo(repo)
        return
    for name in ("index", "last"):  # they name files
        (repo / name).unlink(missing_ok=True)
    (repo / "none").unlink(missing_ok=True)
    run(repo, "repack", "-a", "-d", "-q")  # what nothing refers to is left behind
    run(repo, "prune", "--expire=now")
    for left in ("info/refs", "objects/info/packs"):
        (repo / left).unlink(missing_ok=True)


def forget(home: Home, work: Iterable[str] = (), folder: str | None = None) -> None:
    """Remove the pictures of these tasks and chats, or of a folder, completely."""
    ids = set(work)
    for repo, about in list(repos(home)):
        with lock(home, repo):
            if folder is not None and _same(about, Path(folder)):
                delete_repo(repo)
                continue
            gone = [e.id for e in entries(repo) if {e.meta["task"], e.meta["chat"]} & ids]
            note = repo / "none"
            with contextlib.suppress(OSError, ValueError):
                said = json.loads(note.read_text("utf-8"))
                if {said["task"], said["chat"]} & ids:
                    note.unlink()
            if gone:
                _settle(repo, about, ids)
                drop(repo, gone)


def _settle(repo: Path, folder: Path, work: set[str]) -> None:
    """An undo of forgotten work that was cut off is finished or taken back first, as its journal
    and what it holds ready to write would stay behind. The caller holds the lock."""
    try:
        journal = json.loads((repo / "journal.json").read_text("utf-8"))
    except (OSError, ValueError):
        return
    if not {journal.get("task"), journal.get("chat")} & work:
        return
    from . import undo

    undo.settle(repo, folder)


def _same(one: Path, other: Path) -> bool:
    return os.path.normcase(str(place(one))) == os.path.normcase(str(place(other)))


def count(home: Home, work: Iterable[str] = (), folder: str | None = None) -> int:
    """How many pictures `forget` would remove."""
    ids, found = set(work), 0
    for repo, about in list(repos(home)):
        for one in entries(repo):
            whole = folder is not None and _same(about, Path(folder))
            if whole or {one.meta["task"], one.meta["chat"]} & ids:
                found += 1 + (one.after is not None)
    return found


_TIDY_EVERY_S = 3600


def tidy(home: Home, *, now: float | None = None) -> None:
    """Pictures older than `days` go, and then the oldest until all fit in `max_gb`."""
    mark = root(home) / "tidied"
    at = time.time() if now is None else now
    with contextlib.suppress(OSError):
        if now is None and at - mark.stat().st_mtime < _TIDY_EVERY_S:
            return
    if not root(home).is_dir():
        return
    mark.touch()
    limits = settings(home)
    for repo, _ in list(repos(home)):
        with lock(home, repo):
            old = [e.id for e in entries(repo) if at - e.meta["at"] > limits.days * 86400]
            if old:
                drop(repo, old)
    most = limits.max_gb * 1024**3
    while size(home) > most:
        oldest = sorted(
            ((e.meta["n"], str(repo), e.id) for repo, _ in repos(home) for e in entries(repo))
        )
        if not oldest:
            return
        # A quarter at a time, as writing a repository anew costs time.
        for _, path, name in oldest[: max(1, len(oldest) // 4)]:
            with lock(home, Path(path)):
                drop(Path(path), [name])


def new_entry(prefix: str = "undo") -> str:
    return new_id(prefix)
