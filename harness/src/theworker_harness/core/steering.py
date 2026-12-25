"""Settings that steer a command check without being named by it.

An engine that may write in the folder can make a failing `pytest` pass by adding a hook to
`conftest.py`. What can do this cannot be listed completely, because any code that a command starts
may read any file. So this does not prove that nothing steered a check. It asks the person about
the cases it knows, and stays quiet about ordinary work: a question that comes up for each new
dependency is soon answered without reading.

1. **Only tools that the check uses.** Their names are looked for in the command, and in what it
   leads to: the scripts of package.json, a Makefile, a script in the workspace.
2. **Only the tool's settings, not the file around them** (see settings.py). A new dependency or a
   new test is none. A changed `[tool.pytest]` table or `test` script is one.
3. **Modules at the top of the workspace that take the place of a standard module or of a part of
   the tool.** Python looks there first. Any other module there is the work.

What was there before the task's first run counts as the person's. So do changes that the check
itself made when it was tried before that run, new files that copy one that was there, and what the
parent task has in its last commit. The rest waits for the person's yes, if the command passes.

Not covered: files in the folders of `CACHES`, such as `node_modules`; plugins and presets that a
setting names; a script that the check runs and that starts the tool under another name. The person
can protect such files in the contract, and reads the command's output in the proof.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path

from ..home import Home
from ..store.events import emit
from ..types import CommandCheck, Contract
from . import settings
from .workspace import files

RECORDED = "steering_files"
_MAX_FILE = 1_000_000
_MAX_FOLLOWED = 50
_MAX_PATHS = 2_000

Seen = dict[str, dict[str, str]]  # file -> setting -> hash


def look(workspace: Path) -> Seen:
    """Every setting of every tool we know, as it is now."""
    return {
        name: {label: _hash(text) for label, text in found.items()}
        for name, found in _read_all(workspace).items()
    }


def _read_all(workspace: Path) -> dict[str, dict[str, str]]:
    root = workspace.resolve(strict=True)
    paths = {name: path for name, path in files(root) if settings.known(path.name)}
    for entry in root.iterdir():
        inner = entry.glob("__init__.*") if entry.is_dir() else [entry]
        found = ((p.relative_to(root).as_posix(), p) for p in inner)
        paths |= {name: path for name, path in found if settings.module(name)}
    read = {name: settings.read(name, _text(path)) for name, path in sorted(paths.items())}
    return {name: found for name, found in read.items() if found}


def remember(tx: sqlite3.Connection, owner: str, task_id: str, found: Seen) -> None:
    emit(tx, owner, RECORDED, {"files": found}, task_id=task_id)


def remember_first(home: Home, owner: str, task_id: str, workspace: Path) -> None:
    """For a task whose folder was not looked at when it was made. After a run it is too late: what
    is there then may be the engine's, so all of it counts as new."""
    if _ran(home, task_id) or _recorded(home.db.read(), task_id) is not None:
        return
    found = look(workspace)
    with home.db.tx() as tx:
        remember(tx, owner, task_id, found)


def remember_what_the_check_made(home: Home, owner: str, task_id: str, before: Seen) -> None:
    """Call it after the checks were tried and before an engine starts, with a look from before."""
    if _ran(home, task_id):
        return
    now = look(_workspace(home, task_id))
    made = {name for name in before.keys() | now.keys() if before.get(name) != now.get(name)}
    if not made:
        return
    known = _recorded(home.db.read(), task_id) or {}
    kept = {name: found for name, found in known.items() if name not in made}
    with home.db.tx() as tx:
        remember(tx, owner, task_id, kept | {name: now[name] for name in made if name in now})


def _workspace(home: Home, task_id: str) -> Path:
    row = home.db.read().execute("SELECT workspace FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return Path(row["workspace"])


def _ran(home: Home, task_id: str) -> bool:
    """Whether an engine worked. One that was refused before any model call changed nothing."""
    query = (
        "SELECT 1 FROM runs WHERE task_id = ? AND status <> 'running' AND NOT (status = 'error'"
        " AND coalesce(cost_microusd, 1) = 0"
        " AND coalesce(json_extract(usage, '$.output_tokens'), 0) = 0)"
    )
    return home.db.read().execute(query, (task_id,)).fetchone() is not None


def _recorded(conn: sqlite3.Connection, task_id: str) -> Seen | None:
    row = conn.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq DESC LIMIT 1",
        (task_id, RECORDED),
    ).fetchone()
    found: Seen | None = json.loads(row["data"])["files"] if row else None
    return found


def changes(
    conn: sqlite3.Connection,
    task_id: str,
    workspace: Path,
    contract: Contract,
    parents: Callable[[str], str | None] = lambda name: None,
) -> str:
    """The settings that differ from before the first run, in words. Empty when none do.
    `parents` gives the text of a file as the parent task has it."""
    commands = [c.argv for c in contract.checks if isinstance(c, CommandCheck)]
    if not commands:
        return ""
    before = _recorded(conn, task_id) or {}
    now = _read_all(workspace)
    words = _words(workspace.resolve(), commands, now)
    copies = {(Path(name).name, k, v) for name, found in before.items() for k, v in found.items()}
    changed = []
    for name in sorted(before.keys() | now.keys()):
        old, new = before.get(name, {}), {k: _hash(v) for k, v in now.get(name, {}).items()}
        differ = [
            label
            for label in sorted(old.keys() | new.keys())
            if old.get(label) != new.get(label)
            and settings.steers(label, words)
            and (name in before or (Path(name).name, label, new.get(label)) not in copies)
        ]
        if not differ:
            continue
        text = parents(name)
        theirs = {k: _hash(v) for k, v in settings.read(name, text).items()} if text else {}
        for label in differ:
            if text is not None and theirs.get(label) == new.get(label):
                continue
            how = "removed" if label not in new else "changed" if label in old else "new"
            changed.append(f"{settings.shown(name, label)} ({how})")
    more = f" and {len(changed) - 10} more" if len(changed) > 10 else ""
    return ", ".join(changed[:10]) + more


def _words(root: Path, commands: list[list[str]], now: dict[str, dict[str, str]]) -> set[str]:
    """The words of the commands, and of the scripts and files that these words lead to."""
    words: set[str] = set()
    texts = [" ".join(argv) for argv in commands]
    paths = [part for argv in commands for part in argv]
    followed: set[tuple[str, str]] = set()
    tried: set[str] = set()
    files_read = 0
    while texts:
        words = words.union(*map(settings.words, texts))
        texts = []
        for file, found in now.items():
            for label, text in found.items():
                if (file, label) not in followed and settings.leads(label, words):
                    followed.add((file, label))
                    texts.append(text)
        for part in paths:
            part = part.strip("\"'`;(),[]")
            if part in tried or len(tried) >= _MAX_PATHS or files_read >= _MAX_FOLLOWED:
                continue
            tried.add(part)
            path = root / part
            if path.is_relative_to(root) and _is_file(path):
                files_read += 1
                texts.append(_text(path))
        paths = [part for text in texts for part in text.split()]
    return words


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def _text(path: Path) -> str:
    try:
        with path.open("rb") as file:
            raw = file.read(_MAX_FILE + 1)
    except OSError as error:
        return f"unreadable {type(error).__name__}"
    if len(raw) > _MAX_FILE:
        return f"large {path.stat().st_size} {path.stat().st_mtime_ns}"
    return raw.decode("utf-8", errors="replace").replace("\r\n", "\n")


def _hash(text: str) -> str:
    return sha256(text.strip().encode("utf-8", "replace")).hexdigest()[:32]
