"""Which memory a person uses: what it is, whether one keeps the contract, and changing to it."""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ..context import records
from ..context.records import Records, Used
from ..home import Home
from ..memory import load
from ..memory.check import Point, run
from ..memory.load import WORDS, Guarded, NotAnswered, Said, Settings
from ..memory.words import Words
from ..store.db import new_id
from . import notices
from .errors import CoreError


@dataclass(frozen=True)
class State:
    settings: Settings
    used: Used
    has: int  # texts of this person
    to_come: int


def state(home: Home) -> State:
    try:
        settings = load.settings(home.path)
    except NotAnswered as error:
        raise CoreError(str(error)) from error
    now = records.used(home.db.read())
    if now.use == WORDS:
        now = Used(version=Words.version)
    return State(settings, now, *Records(home.db).counts(home.owner))


def check(home: Home, use: str) -> tuple[Said, list[Point]]:
    """Loads it and tries it with made-up texts, in a folder that is deleted afterwards."""
    options = _options(home)
    with tempfile.TemporaryDirectory(prefix="worker-memory-", ignore_cleanup_errors=True) as folder:
        place = Path(folder) / "first"
        place.mkdir()
        first = Guarded(use, load.maker(use, place, options))
        try:
            said = replace(first.said(), options=load.fingerprint(options))
        except NotAnswered as error:
            cause = error.failed
            why = f"{type(cause).__name__}: {cause}" if cause else str(error)
            raise CoreError(f"The memory {use} could not be loaded. {why}") from None
        finally:
            first.end(2)
        return said, run(use, Path(folder), options)


def choose(home: Home, use: str, said: Said | None) -> list[str]:
    """After a person agreed to what the memory `said`. The words need no yes. All texts are given
    to it anew, little by little, and what the one before has of them is deleted.

    They agreed to its name, its version, who else gets the texts, and its options. If one of these
    is another one later, it gets nothing before they agree again: `Records._other`. Returns
    what was no setting in config.toml and is a comment now, so that the words always work."""
    unknown = _write(home.config_file, use)
    now = records.used(home.db.read())
    to = Used()
    if said:
        to = Used(use, said.version, said.sends_out, now.folder, said.name, said.options)
        if to != now or not (home.path / "memory" / now.folder).is_dir():
            to = replace(to, folder=new_id("m"))
            (home.path / "memory" / to.folder).mkdir(parents=True)
    if to == now:
        return unknown
    records.switch(home.db, to, instead_of=now)
    load.close(home.path, 2)
    with home.db.tx() as tx:
        told = f"The memory is {use} now. To go back: worker memory use words"
        notices.tell(tx, home.owner, "program", told)
    return unknown


def wrong_setting(home: Home) -> str:
    """Why a search does not work with what stands in config.toml. "": nothing is wrong."""
    try:
        load.settings(home.path)
    except NotAnswered as error:
        return str(error)
    return ""


def _options(home: Home) -> dict[str, Any]:
    try:
        return load.settings(home.path).options
    except NotAnswered as error:
        raise CoreError(str(error)) from error


def absolute(use: str) -> str:
    """A file is named with its whole path, as it is loaded from wherever `worker` runs."""
    place, colon, name = use.rpartition(":")
    if colon and place.endswith(".py"):
        return f"{Path(place).expanduser().resolve().as_posix()}:{name}"
    return use


def _write(path: Path, use: str) -> list[str]:
    """Change one line of config.toml and leave the rest as it is, also the comments. On the way
    back to the words, what is no setting becomes a comment, and is returned."""
    try:
        old = path.read_bytes().decode("utf-8-sig") if path.exists() else ""
        before = tomllib.loads(old)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise CoreError(
            f"{path} could not be read: {error}. Put that line right by hand, then type again:"
            f" worker memory use {use}"
        ) from error
    there = before.get("memory", {})
    if not isinstance(there, dict):
        raise CoreError(f"{path}: `memory` has to be a part of its own, [memory].")
    unknown = sorted(there.keys() - Settings.__dataclass_fields__) if use == WORDS else []
    if there.get("use", WORDS) == use and not unknown:
        return []
    lines, line = old.splitlines(keepends=True), f"use = {json.dumps(use)}\n"
    head = next((n for n, one in enumerate(lines) if re.match(r"\s*\[memory\]", one)), None)
    if head is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines += ["\n", "[memory]\n", line]
    else:
        inside = range(head + 1, _end(lines, head + 1))
        at = next((n for n in inside if re.match(r"\s*use\s*=", lines[n])), None)
        if at is None:
            lines.insert(head + 1, line)
        else:
            lines[at] = line
        for n in range(head + 1, _end(lines, head + 1)):
            if lines[n].partition("=")[0].strip() in unknown:
                lines[n] = f"# {lines[n]}"
    new = "".join(lines)
    left = {key: value for key, value in there.items() if key not in unknown}
    wanted = before | {"memory": left | {"use": use}}
    try:
        right = tomllib.loads(new) == wanted
    except tomllib.TOMLDecodeError:
        right = False
    if not right:
        out = f" Take out what is no setting: {', '.join(unknown)}." if unknown else ""
        raise CoreError(
            f"Write this into {path} by hand, then try again:\n[memory]\n{line}{out}".rstrip()
        )
    part = path.with_name(path.name + ".part")
    part.write_text(new, "utf-8", newline="")
    os.replace(part, path)
    return unknown


def _end(lines: list[str], start: int) -> int:
    return next(
        (n for n in range(start, len(lines)) if lines[n].lstrip().startswith("[")), len(lines)
    )
