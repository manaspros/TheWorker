"""Reads one skill from a folder, a zip or GitHub. Nothing in it runs, and nothing is unpacked:
the bytes are read, held to the limits of `package`, and stored as an unapproved candidate.

A GitHub address is fixed to one commit. That commit is part of the origin, so a later look at
the same branch is another origin, and other bytes are another skill.
"""

from __future__ import annotations

import io
import lzma
import re
import stat
import tempfile
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from ..home import Home
from . import package as packages
from . import registry
from .index import _git
from .package import MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, SkillError

GITHUB = "https://github.com"
MAX_ZIP_BYTES = 20 * 1024 * 1024  # of a whole repository, of which one folder is taken
_MOST_ENTRIES = 20_000
_PART = re.compile(r"[A-Za-z0-9_.-]{1,100}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_IGNORED = (".ds_store", "thumbs.db")
_BROKEN = (zipfile.BadZipFile, zlib.error, lzma.LZMAError)  # bz2 raises OSError


@dataclass(frozen=True)
class Place:
    """Where on GitHub: the folder `path` of a repository, at a branch, tag or commit."""

    owner: str
    repository: str
    ref: str | None  # None: what the repository shows first
    path: str  # "" for its top

    @property
    def name(self) -> str:
        return f"github:{self.owner}/{self.repository}" + (f"/{self.path}" if self.path else "")


def add_folder(home: Home, folder: Path) -> str:
    return registry.add(home, folder)


def add_zip(home: Home, data: bytes, name: str = "a file") -> str:
    found = packages.from_files(_choose(_unzip(data))[1])
    shown = "".join(c for c in name if c.isprintable())[:100]
    return registry.add_package(home, found, origin=f"zip:{shown}")


def add_github(home: Home, address: str, *, base: str = GITHUB) -> str:
    """`base` is replaced in tests by a folder with repositories."""
    place = github_place(address)
    commit, files = _fetch(place, base)
    path, chosen = _choose(files)
    where = Place(
        place.owner, place.repository, commit, "/".join(p for p in (place.path, path) if p)
    )
    return registry.add_package(home, packages.from_files(chosen), origin=f"{where.name}@{commit}")


def again(home: Home, origin: str, *, base: str = GITHUB) -> str:
    """Fetches what an origin names, at the same commit, for a skill that a bot file names."""
    found = re.fullmatch(r"github:([^/@]+)/([^/@]+)(?:/([^@]+))?@([0-9a-f]{40})", origin)
    if found is None:
        raise SkillError("this skill did not come from GitHub. Add its folder or zip yourself.")
    path = f"/{found[3]}" if found[3] else ""
    return add_github(home, f"{GITHUB}/{found[1]}/{found[2]}/tree/{found[4]}{path}", base=base)


def github_place(address: str) -> Place:
    parts = urlsplit(address.strip())
    bad = SkillError(
        "give the address of a folder on GitHub, such as"
        " https://github.com/someone/skills/tree/main/tidy-notes."
    )
    if parts.scheme != "https" or parts.netloc.lower() not in ("github.com", "www.github.com"):
        raise bad
    names = [unquote(p) for p in parts.path.split("/") if p]
    if len(names) < 2:
        raise bad
    owner, repository = names[0], names[1].removesuffix(".git")
    ref, path = None, ""
    if len(names) > 2:
        if names[2] not in ("tree", "blob") or len(names) < 4:
            raise bad
        ref, inside = names[3], names[4:]
        if names[2] == "blob" or (inside and inside[-1] == "SKILL.md"):
            inside = inside[:-1]
        path = "/".join(inside)
        if path:
            packages.check_path(path)
    if not all(_PART.fullmatch(p) and p.strip(".") and p[0] != "-" for p in (owner, repository)):
        raise bad
    if ref is not None and (not _PART.fullmatch(ref) or ref[0] in "-."):
        raise SkillError("this name of a branch cannot be used here. Give the address of a commit.")
    return Place(owner, repository, ref, path)


def _fetch(place: Place, base: str) -> tuple[str, dict[str, bytes]]:
    """The commit, and the files below the place's path. No checkout is made, so no filter, hook
    or link of the repository is ever used."""
    quiet = ("credential.interactive=never", "core.hooksPath=/dev/null")
    address = f"{base}/{place.owner}/{place.repository}"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        copy = Path(scratch)
        _git(copy, "init", "--quiet", "--bare", ".")
        _git(copy, "remote", "add", "origin", address)
        # Without the files that are too large for a skill anyway, and without the history.
        few = ["--quiet", "--no-tags", "--depth=1", f"--filter=blob:limit={MAX_FILE_BYTES + 1}"]
        ref = place.ref or "HEAD"
        _git(copy, "fetch", *few, "origin", ref, settings=quiet)
        _git(copy, "remote", "remove", "origin")  # or git would fetch what is missing by itself
        commit = _git(copy, "rev-parse", "FETCH_HEAD^{commit}").decode().strip()
        if not _COMMIT.fullmatch(commit) or (_COMMIT.fullmatch(ref) and ref != commit):
            raise SkillError("GitHub gave another commit than the one in the address.")
        where = f"{commit}:{place.path}" if place.path else commit
        listed = _git(copy, "ls-tree", "-r", "-z", "--full-tree", where).decode("utf-8", "replace")
        wanted: dict[str, str] = {}
        entries = [e for e in listed.split("\0") if e]
        if len(entries) > _MOST_ENTRIES:
            raise SkillError(
                "this place has too many files. Give the address of the skill's folder."
            )
        tops = _tops([e.partition("\t")[2] for e in entries])
        for entry in entries:
            about, _, name = entry.partition("\t")
            mode, _, blob = about.split(" ")
            if not any(name.startswith(top) for top in tops):
                continue
            if mode not in ("100644", "100755"):
                raise SkillError(f"{name} is a link or another repository. Nothing was taken.")
            if name.rpartition("/")[2].lower() not in _IGNORED:
                wanted[name] = blob
        if len(wanted) > MAX_FILES:
            raise SkillError(f"a skill holds at most {MAX_FILES} files.")
        files, total = {}, 0
        for name, blob in wanted.items():
            too_large = SkillError(f"{name} makes the skill too large. Nothing was taken.")
            try:
                size = int(_git(copy, "cat-file", "-s", blob))
            except SkillError as error:
                raise too_large from error
            total += size
            if size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                raise too_large
            files[name] = _git(copy, "cat-file", "blob", blob)
        return commit, files


def _tops(names: list[str]) -> list[str]:
    """The one folder that holds a SKILL.md, as the start of its files' names."""
    found = sorted(
        {n.removesuffix("SKILL.md") for n in names if n.rpartition("/")[2] == "SKILL.md"}
    )
    if "" in found:
        return [""]
    if len(found) == 1:
        return found
    if not found:
        raise SkillError(
            "there is no SKILL.md in this place. Give the address of a skill's folder."
        )
    listed = ", ".join(top.rstrip("/") for top in found[:10])
    raise SkillError(f"there are {len(found)} skills in this place. Choose one: {listed}.")


def _choose(files: Mapping[str, bytes]) -> tuple[str, dict[str, bytes]]:
    top = _tops(list(files))[0]
    chosen = {n.removeprefix(top): data for n, data in files.items() if n.startswith(top)}
    return top.rstrip("/"), chosen


def _unzip(data: bytes) -> dict[str, bytes]:
    """Read in memory. The sizes that the archive claims are not believed."""
    broken = SkillError("this is not a zip file that can be read.")
    if len(data) > MAX_ZIP_BYTES:
        raise SkillError(f"the zip is over {MAX_ZIP_BYTES // 1024 // 1024} MiB.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [
                e
                for e in archive.infolist()
                if not e.is_dir()
                and not e.filename.startswith("__MACOSX/")
                and e.filename.rpartition("/")[2].lower() not in _IGNORED
            ]
            if len(entries) > _MOST_ENTRIES:
                raise SkillError("the zip has too many files. Pack only the skill's folder.")
            tops = _tops([e.filename for e in entries])
            files: dict[str, bytes] = {}
            total = 0
            for entry in entries:
                name = entry.filename
                if not name.startswith(tops[0]):
                    continue
                mode = entry.external_attr >> 16
                if stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                    raise SkillError(f"{name} is a link or no plain file. Nothing was taken.")
                if name in files:
                    raise SkillError(f"{name} is in the zip twice. Nothing was taken.")
                with archive.open(entry) as handle:
                    files[name] = handle.read(MAX_FILE_BYTES + 1)
                total += len(files[name])
                if len(files) > MAX_FILES or total > MAX_TOTAL_BYTES + MAX_FILE_BYTES:
                    raise SkillError("the skill is too large. Nothing was taken.")
            return files
    except (*_BROKEN, EOFError, NotImplementedError, OSError) as error:
        raise broken from error
    except (RuntimeError, ValueError) as error:  # such as one with a password
        raise broken from error
