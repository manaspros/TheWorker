"""Which memory a person uses: what it is, whether one keeps the contract, and changing to it."""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass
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
        first = Guarded(use, load.maker(use, Path(folder) / "first", options))
        try:
            said = first.said()
        except NotAnswered as error:
            cause = error.__cause__
            why = f"{type(cause).__name__}: {cause}" if cause else str(error)
            raise CoreError(f"The memory {use} could not be loaded. {why}") from error
        finally:
            first.end(2)
        return said, run(use, Path(folder), options)


def choose(home: Home, use: str, said: Said | None) -> None:
    """After a person agreed to what the memory `said`. The words need no yes. All texts are given
    to it anew, little by little, and what the one before has of them is deleted."""
    _write(home.config_file, use)
    now = records.used(home.db.read())
    to = Used(use, said.version, said.sends_out, new_id("m")) if said else Used()
    if use == now.use and (to.version, to.sends_out) == (now.version, now.sends_out):
        return
    records.switch(home.db, to, instead_of=now)
    load.close(home.path, 2)
    with home.db.tx() as tx:
        told = f"The memory is {use} now. To go back: worker memory use words"
        notices.tell(tx, home.owner, "program", told)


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


def _write(path: Path, use: str) -> None:
    """Change one line of config.toml and leave the rest as it is, also the comments."""
    old = path.read_bytes().decode("utf-8-sig") if path.exists() else ""
    try:
        before = tomllib.loads(old)
    except tomllib.TOMLDecodeError as error:
        raise CoreError(f"{path} could not be read: {error}") from error
    there = before.get("memory", {})
    if not isinstance(there, dict):
        raise CoreError(f"{path}: `memory` has to be a part of its own, [memory].")
    if there.get("use", WORDS) == use:
        return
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
    new = "".join(lines)
    wanted = before | {"memory": there | {"use": use}}
    try:
        right = tomllib.loads(new) == wanted
    except tomllib.TOMLDecodeError:
        right = False
    if not right:
        raise CoreError(f"Write this into {path} by hand, then try again:\n[memory]\n{line}")
    part = path.with_name(path.name + ".part")
    part.write_text(new, "utf-8", newline="")
    os.replace(part, path)


def _end(lines: list[str], start: int) -> int:
    return next(
        (n for n in range(start, len(lines)) if lines[n].lstrip().startswith("[")), len(lines)
    )
