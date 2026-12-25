"""Files that steer a command check without being named by it.

An engine that may write in the folder can make `pytest` pass by adding a `conftest.py`. The files
that can do this cannot be listed completely: any code that a command starts may read any file. So
this does not prove that nothing steered a check. It knows two kinds, and leaves the rest to the
person, who can protect files in the contract and reads the command's output in the proof:

1. Settings that common tools look up by themselves, in any folder: see `_LOOKED_UP`.
2. Python modules at the top of the workspace that take the place of a standard module, or of the
   module a check starts with `-m`. Python looks there first.

What was there before the task's first run counts as the person's. If one of these files is new,
changed or gone since, the commands' pass waits for the person's yes. Not covered are files in the
folders of `CACHES`, such as `node_modules` and `.venv`, and the files that a command names, such
as `check.py` in `python check.py`. Those are often the work itself: protect them if they are not.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from itertools import pairwise
from pathlib import Path

from ..home import Home
from ..store.events import emit
from ..types import CommandCheck, Contract
from .workspace import file_hash, files

RECORDED = "steering_files"
_LOOKED_UP = frozenset(
    {"conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "pyproject.toml"}
    | {"setup.cfg", "tox.ini", "package.json", "makefile", "gnumakefile"}
)
_STANDARD = sys.stdlib_module_names - {"test"}  # no tool imports it, and projects use the name
_MODULE = (".py", ".pyc", ".pyd", ".so")


def look(workspace: Path) -> dict[str, str]:
    """Every file that could be of either kind, with its hash."""
    root = workspace.resolve(strict=True)
    found = {name: path for name, path in files(root) if path.name.lower() in _LOOKED_UP}
    for entry in root.iterdir():
        inner = entry.glob("__init__.*") if entry.is_dir() else [entry]
        found |= {p.relative_to(root).as_posix(): p for p in inner if p.suffix.lower() in _MODULE}
    return {name: _hash(path) for name, path in sorted(found.items())}


def remember(tx: sqlite3.Connection, owner: str, task_id: str, found: dict[str, str]) -> None:
    emit(tx, owner, RECORDED, {"files": found}, task_id=task_id)


def remember_first(home: Home, owner: str, task_id: str, workspace: Path) -> None:
    """For a task whose folder was not looked at when it was made. After a run it is too late: what
    is there then may be the engine's, so all of it counts as new."""
    known = (
        home.db.read()
        .execute(
            "SELECT 1 FROM events WHERE task_id = ? AND type = ? UNION ALL"
            " SELECT 1 FROM runs WHERE task_id = ? AND status <> 'running'",
            (task_id, RECORDED, task_id),
        )
        .fetchone()
    )
    if known is None:
        found = look(workspace)
        with home.db.tx() as tx:
            remember(tx, owner, task_id, found)


def changes(conn: sqlite3.Connection, task_id: str, workspace: Path, contract: Contract) -> str:
    """The files that differ from before the first run, in words. Empty when none do."""
    commands = [c.argv for c in contract.checks if isinstance(c, CommandCheck)]
    if not commands:
        return ""
    row = conn.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq LIMIT 1",
        (task_id, RECORDED),
    ).fetchone()
    before: dict[str, str] = json.loads(row["data"])["files"] if row else {}
    now = look(workspace)
    started = {
        module.partition(".")[0]
        for argv in commands
        for option, module in pairwise(argv)
        if option == "-m"
    }
    found = [
        f"{name} ({'removed' if name not in now else 'changed' if name in before else 'new'})"
        for name in sorted(before.keys() | now.keys())
        if before.get(name) != now.get(name) and _steers(name, started)
    ]
    more = f" and {len(found) - 10} more" if len(found) > 10 else ""
    return ", ".join(found[:10]) + more


def _steers(name: str, started: set[str]) -> bool:
    path = Path(name)
    if path.name.lower() in _LOOKED_UP:
        return True
    module = path.parts[0].partition(".")[0]
    return module in _STANDARD or module in started


def _hash(path: Path) -> str:
    try:
        return file_hash(path)
    except OSError as error:
        return f"unreadable {type(error).__name__}"
