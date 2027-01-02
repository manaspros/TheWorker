"""Put an approved skill where Claude Code and Codex read skills, and take it away again.

Each placed file is recorded with its hash. Removal deletes a file only while it still has that
hash, so nothing the person changed or made is touched.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from ..home import Home
from ..store.db import canonical
from . import package as packages
from . import registry
from .package import SkillError

Target = Literal["claude", "codex"]
_FOLDERS: dict[str, str] = {"claude": ".claude/skills", "codex": ".agents/skills"}
_SETTING = "skills.placements"


@dataclass(frozen=True)
class Placement:
    path: Path
    digest: str
    withheld: tuple[str, ...]  # scripts left out because the person has not allowed them


@dataclass(frozen=True)
class Removal:
    removed: list[Path]
    kept: list[Path]  # changed or added by someone else


def place(
    home: Home,
    ref: str,
    target: Target,
    *,
    project: Path | None = None,
    user_folder: Path | None = None,
) -> Placement:
    """Give `project` for that folder, or `user_folder` (the person's home) when they ask for it."""
    base = _base(project, user_folder)
    skill = registry.show(home, ref)
    if problem := registry.unusable(skill):
        raise SkillError(f"{skill.name} cannot be placed: {problem}.")
    if not skill.active:
        raise SkillError(f"{skill.name} {skill.version} is not the version in use.")
    package = registry.stored(home, skill.digest)
    grants = packages.run_grants(package)
    if grants and not skill.scripts_allowed:
        raise SkillError(
            f"{skill.name} has {', '.join(grants)}, which another agent would act on. Placing it "
            "needs your permission to allow its scripts."
        )
    files = {
        path: data
        for path, data in package.files.items()
        if skill.scripts_allowed or not packages.is_script(path, data)
    }
    destination = base / _FOLDERS[target] / skill.name
    _check_inside(base, destination)
    old = _records(home).get(str(destination))
    if old is not None:
        if _changed(destination, old["files"]):
            raise SkillError(f"{destination} has your own changes. Move it away, then place again.")
        remove_at(home, destination)
    if os.path.lexists(destination):
        raise SkillError(f"{destination} already exists and was not placed by worker.")
    created = _missing_parents(base, destination, files)
    record = {
        "digest": skill.digest,
        "base": str(base),
        "files": {p: hashlib.sha256(d).hexdigest() for p, d in files.items()},
        "created": [str(p) for p in created],
    }
    # Recorded before writing, so that a half written folder can still be removed.
    _update(home, lambda all_: all_.__setitem__(str(destination), record))
    for folder in created:
        folder.mkdir(exist_ok=True)
    for path, data in files.items():
        with open(destination / path, "xb") as handle:
            handle.write(data)
    withheld = tuple(p for p in package.files if p not in files)
    return Placement(destination, skill.digest, withheld)


def remove(
    home: Home,
    name: str,
    target: Target,
    *,
    project: Path | None = None,
    user_folder: Path | None = None,
) -> Removal:
    base = _base(project, user_folder)
    return remove_at(home, base / _FOLDERS[target] / name)


def placed(home: Home) -> dict[Path, str]:
    return {Path(p): r["digest"] for p, r in _records(home).items()}


def unchanged(home: Home, destination: Path) -> str | None:
    """The digest of what was placed there, while every file of it is as it was placed."""
    for written, record in _records(home).items():
        if _one_name(Path(written)) != _one_name(destination):
            continue
        folder, files = Path(written), record["files"]
        if _changed(folder, files) or not all(_same(folder / p, files[p]) for p in files):
            return None
        return str(record["digest"])
    return None


def _one_name(path: Path) -> str:
    return os.path.normcase(os.path.realpath(path))


def withdraw(home: Home, digest: str) -> list[Removal]:
    """Remove every placed copy of a skill that may no longer run."""
    return [remove_at(home, path) for path, found in placed(home).items() if found == digest]


def remove_at(home: Home, destination: Path) -> Removal:
    record = _records(home).get(str(destination))
    if record is None:
        raise SkillError(f"worker did not place anything at {destination}.")
    removed: list[Path] = []
    kept: list[Path] = []
    for relative, wanted in record["files"].items():
        file = destination / relative
        if not os.path.lexists(file):
            continue
        if _same(file, wanted) and _plain_way(Path(record["base"]), file):
            file.unlink()
            removed.append(file)
        else:
            kept.append(file)
    for folder in sorted((Path(p) for p in record["created"]), key=lambda p: -len(p.parts)):
        if (
            folder.is_dir()
            and _plain_way(Path(record["base"]), folder)
            and not any(folder.iterdir())
        ):
            folder.rmdir()
    if destination.is_dir():
        kept += [p for p in destination.rglob("*") if not p.is_dir() and p not in kept]
    _update(home, lambda all_: all_.pop(str(destination), None))
    return Removal(removed, kept)


def _base(project: Path | None, user_folder: Path | None) -> Path:
    chosen = project if user_folder is None else user_folder
    if chosen is None or (project is not None and user_folder is not None):
        raise SkillError("name either the project folder or the user folder.")
    if not chosen.is_dir():
        raise SkillError(f"{chosen} is not a folder.")
    return chosen.resolve()


def _check_inside(base: Path, destination: Path) -> None:
    """A link in a project must not send files somewhere else."""
    if not _plain_way(base, destination):
        raise SkillError(f"a folder on the way to {destination} is a link. Nothing was written.")


def _plain_way(base: Path, path: Path) -> bool:
    current = base
    for part in path.relative_to(base).parts:
        current = current / part
        try:
            if packages.is_link(os.lstat(current)):
                return False
        except OSError:
            return True
    return True


def _missing_parents(base: Path, destination: Path, files: dict[str, bytes]) -> list[Path]:
    wanted: set[Path] = set()
    for relative in files:
        folder = (destination / relative).parent
        while folder != base and not folder.exists():
            wanted.add(folder)
            folder = folder.parent
    return sorted(wanted, key=lambda p: len(p.parts))


def _same(file: Path, wanted: str) -> bool:
    try:
        if packages.is_link(os.lstat(file)):
            return False
        return hashlib.sha256(file.read_bytes()).hexdigest() == wanted
    except OSError:
        return False


def _changed(destination: Path, files: dict[str, str]) -> bool:
    if not destination.exists():
        return False
    present = {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()}
    return bool(present - set(files)) or any(not _same(destination / p, files[p]) for p in present)


def _records(home: Home) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(home.setting(_SETTING) or "{}")
    return found


def _update(home: Home, change: Callable[[dict[str, Any]], object]) -> None:
    with home.db.tx() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (_SETTING,)).fetchone()
        records = json.loads(row["value"]) if row else {}
        change(records)
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_SETTING, canonical(records)),
        )
