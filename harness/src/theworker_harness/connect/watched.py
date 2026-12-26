"""The files that a command runs, as they were when a person said yes to it.

Only what the command itself names is known here: its program, its script, module and settings. What
those load is not looked at, and the view of a command says so.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import forms, packages
from .forms import Brought, Form
from .model import Refused

# In place of a digest.
MISSING = "missing"  # it was not there, so there was nothing to say yes to
ABSENT = "absent"  # if it comes, it is run in place of the one that was approved


@dataclass
class Looked:
    files: dict[str, str] = field(default_factory=dict)  # path -> digest, or one of the two above
    loose: str = ""  # why these files do not say what will run


def look(form: Form, words: Sequence[str], started: Sequence[str], folder: Path) -> Looked:
    """`started` is what `words[0]` is on this computer: a program, or node and a script."""
    out = Looked()
    known = forms.is_runtime(words[0]) and forms.is_runtime(started[0])
    for path in started[1:] if known else started:
        out.files[path] = _digest(path)
    named: set[str] = set()
    for part in form.brings:
        named.add(part.name)
        if forms.far(part.name):
            raise Refused(
                f"{part.name[:200]} is on another computer, so it could change at any time. Copy"
                " it to this one."
            )
        _brought(part, folder, out)
    for at, word in enumerate(words):
        if at == 0 or at in form.code:
            continue
        value = word.partition("=")[2] if word.startswith("-") else word
        if value and value not in named and "${" not in value and not forms.far(value):
            path = os.path.normpath(folder / value)
            if os.path.isfile(path):
                out.files.setdefault(path, _digest(path))
    return out


def _brought(part: Brought, folder: Path, out: Looked) -> None:
    path = os.path.normpath(folder / part.name)
    if part.kind == "module":
        _module(part.name, folder, out)
    elif os.path.isfile(path):
        out.files[path] = _digest(path)
        if manager := _manager(Path(path)):
            out.loose = forms.WHY_A_MANAGER.format(manager)
    elif os.path.isdir(path):
        if part.runtime == "python":
            main = os.path.join(path, "__main__.py")
            out.files[main] = _digest(main) if os.path.isfile(main) else MISSING
        else:
            out.loose = (
                f"{part.name[:200]} is a folder, and this app does not know which of its files is"
                " run. Name the file."
            )
    else:
        longer = [path + end for end in (".js", ".json", ".node")] if part.runtime == "node" else []
        found = next((p for p in longer if os.path.isfile(p)), None)
        out.files[path] = MISSING if found is None else ABSENT
        if found is not None:
            out.files[found] = _digest(found)


def _manager(script: Path) -> str | None:
    """By the package.json above it, whatever the file itself is called."""
    for folder in list(script.parents)[:6]:
        try:
            with (folder / "package.json").open(encoding="utf-8-sig") as file:
                name = str(json.loads(file.read(1_000_000)).get("name") or "")
        except (OSError, ValueError, AttributeError, RecursionError):
            continue
        if name:
            return forms.manager_of("yarn" if name.startswith("@yarnpkg/cli") else name)
    return None


def _module(name: str, folder: Path, out: Looked) -> None:
    """`python -m name` looks in the folder where it starts before all others."""
    *above, last = name.split(".")
    place = folder
    before: list[str] = []
    for part in above:
        place /= part
        before.append(str(place / "__init__.py"))
    inside, single = place / last, str(place / f"{last}.py")
    init, main = str(inside / "__init__.py"), str(inside / "__main__.py")
    if os.path.isfile(init):
        found, absent = [init, main], []
    elif os.path.isfile(single):
        found, absent = [single], [init]
    elif os.path.isfile(main):
        found, absent = [main], [init, single]
    else:
        out.loose = (
            f"Python takes {name[:200]} from its own packages, which can be updated or replaced."
            " This app does not check them."
        )
        return
    for path in before + found:
        there = os.path.isfile(path)
        out.files[path] = _digest(path) if there else MISSING if path == main else ABSENT
    out.files |= dict.fromkeys(absent, ABSENT)


def _digest(path: str) -> str:
    try:
        return packages.digest_of(path)
    except OSError as error:
        raise Refused(f"{Path(path).name} cannot be read, so nobody can check it.") from error


@dataclass(frozen=True)
class Changed:
    file: str
    was_there: bool  # when the command was approved


def changed(files: Mapping[str, str], *, only_names: bool = False) -> Changed | None:
    """The first file that is not as it was approved. `only_names` does not read what is in them."""
    for path, known in files.items():
        name = Path(path).name
        if known == MISSING or (known == ABSENT and os.path.lexists(path)):
            return Changed(name, False)
        if known == ABSENT:
            continue
        try:
            same = os.path.isfile(path) if only_names else packages.digest_of(path) == known
        except OSError:
            same = False
        if not same:
            return Changed(name, True)
    return None


def missing(files: Mapping[str, str]) -> list[str]:
    return [path for path, known in files.items() if known == MISSING]


def there(files: Mapping[str, str]) -> list[str]:
    return [path for path, known in files.items() if known not in (MISSING, ABSENT)]


def within_reach(conn: sqlite3.Connection, places: Sequence[str]) -> Iterator[tuple[str, str]]:
    """Which of these lie in a folder where the work of a bot is done, so that it can write them."""
    rows = conn.execute("SELECT workspace FROM tasks UNION SELECT workspace FROM chats").fetchall()
    work = [_real(row["workspace"]) for row in rows if not forms.far(row["workspace"])]
    for place in places:
        # Where it lies, and where it leads to: a link can be replaced as well.
        reals = {_real(place), _real(os.path.dirname(place)) / os.path.basename(place)}
        inside = next((w for w in work for r in reals if r == w or r.is_relative_to(w)), None)
        if inside is not None:
            yield place, str(inside)


def _real(path: str) -> Path:
    try:
        return Path(path).resolve()
    except (OSError, RuntimeError):
        return Path(path)
