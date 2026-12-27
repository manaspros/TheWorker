"""Work that is done again: a result of an earlier run proves nothing about this one.

The answer of the last run still lies in the folder. A check that reads it would pass although this
run did nothing. So for the files that a check names we record how they are before the first run of
a task, and which of them its runs wrote. One rule follows from that: **a file that an earlier run
of the same work wrote counts again only when this one has written it**, also with the same content.
Nothing is deleted or moved.

- The same work is another run of the same schedule, or a task with the same goal in the same
  folder. A file that no run of ours wrote belongs to the person, and no run has to renew it.
- A file or receipt check names its file. What a command reads we cannot see, so we look for file
  names in the command and in the scripts it leads to. That is a good sign and no certainty, so
  there the person is asked, and nothing fails.
- A command that did not pass before the first run and passes now shows a change by itself. One that
  names no such file is about a state, such as "the tests pass". It counts, and the history says
  that it passed before too (`contracts.passed_before`).
- What a check writes itself is not the work of a run.

"Written" means another size or time of change. A name that is a link, or lies behind one, counts
only if the file it leads to is newer than the start of the task. An engine that moves an older
result there, or sets a new time without doing the work, is not found out by this.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import time
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence, Set
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from ..home import Home
from ..store.events import emit
from ..types import Check, CommandCheck, FileCheck, ReceiptCheck
from . import life
from .life import Task
from .workspace import files, inside

START = "results_before"
MADE = "results_made"
_WORD = re.compile(r"[^\s\"'`;,()\[\]{}<>|=]+")
_MAX_SCRIPT = 1_000_000
_MAX_SCRIPTS = 50

Seen = dict[str, str]  # file -> size and time of its last change
Named = Mapping[str, bool]  # file -> whether the check says where it is, and not only its last part


def begin(home: Home, task: Task) -> None:
    """Before the first run, and before the checks are tried: their files as they are now."""
    if _start(home.db.read(), task.id) is not None:
        return
    known = _earlier(home.db.read(), task)
    seen = _look(task.workspace, _all(_named(task.workspace, task.contract.checks, known)))
    began = str(time.time_ns())  # the clock that the files have, too long for a JSON number
    with home.db.tx() as tx:
        emit(tx, task.owner, START, {"files": seen, "began": began}, task_id=task.id)


@asynccontextmanager
async def checking(home: Home, task: Task) -> AsyncIterator[Mapping[int, list[str]]]:
    """Around the checks. Gives, by the number of the check, the files it names that an earlier run
    wrote and this one has not."""
    old, before, written = await asyncio.to_thread(_note_written, home, task)
    try:
        yield old
    finally:
        await asyncio.to_thread(_note_what_the_checks_wrote, home, task, before, written)


def _note_written(home: Home, task: Task) -> tuple[dict[int, list[str]], Seen, set[str]]:
    conn = home.db.read()
    earlier = _earlier(conn, task)
    named = _named(task.workspace, task.contract.checks, earlier)
    before = _look(task.workspace, _all(named))
    written = _written(conn, task, before)
    seen = {name: before[name] for name in sorted(written)}
    if any(noted_as(conn, task.id).get(name) != now for name, now in seen.items()):
        with home.db.tx() as tx:
            emit(tx, task.owner, MADE, {"files": sorted(written), "seen": seen}, task_id=task.id)
    old = {at: _old(names, before.keys() & earlier, written) for at, names in named.items()}
    return {at: names for at, names in old.items() if names}, before, written


def _note_what_the_checks_wrote(home: Home, task: Task, before: Seen, written: set[str]) -> None:
    conn = home.db.read()
    start = _start(conn, task.id)
    known = _earlier(conn, task)
    after = _look(task.workspace, _all(_named(task.workspace, task.contract.checks, known)))
    moved = {n: seen for n, seen in after.items() if n not in written and seen != before.get(n)}
    if start is not None and moved:
        with home.db.tx() as tx:
            data = start | {"files": start["files"] | moved}
            emit(tx, task.owner, START, data, task_id=task.id)


def left(home: Home, task: Task) -> list[str]:
    """The files that this work has to write again."""
    conn = home.db.read()
    earlier = _earlier(conn, task)
    named = _named(task.workspace, task.contract.checks, earlier)
    now = _look(task.workspace, _all(named))
    written = _written(conn, task, now)
    return sorted(
        {n for names in named.values() for n in _old(names, now.keys() & earlier, written)}
    )


def _old(names: Named, earlier: Set[str], written: set[str]) -> list[str]:
    """What an earlier run wrote and this one did not. Where a script says only `answer.txt`, one
    that is new is enough, whatever lies in the folders of other days."""
    new = {_last(name) for name in written}
    left = (name for name in names if name in earlier and name not in written)
    return sorted(name for name in left if names[name] or _last(name) not in new)


def said(names: Sequence[str]) -> str:
    """For a person and for the next run."""
    if len(names) == 1:
        return f"{names[0]} is still the one from an earlier run. This run did not write it."
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    shown = f"{', '.join(names[:5])}{more}"
    return f"{shown} are still from an earlier run. This run did not write them."


def _written(conn: sqlite3.Connection, task: Task, now: Seen) -> set[str]:
    start = _start(conn, task.id)
    if start is None:
        return set()
    began = int(start.get("began", 0))
    changed = (name for name, seen in now.items() if start["files"].get(name) != seen)
    return {name for name in changed if not _leads_to_older(task.workspace, name, began)}


def _leads_to_older(workspace: Path, name: str, began: int) -> bool:
    try:
        real = inside(workspace, name)
        if _same(real, workspace.resolve() / name):
            return False
        info = real.stat()
    except (OSError, ValueError):
        return False
    # The second is the time it was made (Windows) or put there (elsewhere). A file that was fetched
    # may keep an old time of change.
    return max(info.st_mtime_ns, info.st_ctime_ns) < began


def _start(conn: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq DESC LIMIT 1",
        (task_id, START),
    ).fetchone()
    found: dict[str, Any] | None = json.loads(row["data"]) if row else None
    return found


def made(conn: sqlite3.Connection, task_id: str) -> set[str]:
    """The files named by its checks that its runs wrote."""
    rows = conn.execute("SELECT data FROM events WHERE task_id = ? AND type = ?", (task_id, MADE))
    return {name for row in rows for name in json.loads(row["data"])["files"]}


def noted_as(conn: sqlite3.Connection, task_id: str) -> Seen:
    """Size and time of the files that its runs wrote, as they were last noted."""
    rows = conn.execute(
        "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq", (task_id, MADE)
    )
    return {k: v for row in rows for k, v in json.loads(row["data"]).get("seen", {}).items()}


def _earlier(conn: sqlite3.Connection, task: Task) -> set[str]:
    """What other runs of the same work wrote in this folder."""
    above = life.load(conn, task.parent_id) if task.parent_id else None
    rows = conn.execute(
        "SELECT DISTINCT f.value AS name FROM tasks t JOIN events e ON e.task_id = t.id"
        " AND e.type = ?, json_each(e.data, '$.files') f"
        " WHERE t.owner = ? AND t.workspace = ? AND t.id <> ? AND (t.goal = ? OR t.parent_id = ?)",
        (
            MADE,
            task.owner,
            str(task.workspace),
            task.id,
            task.goal,
            above.id if above and above.repeats else None,
        ),
    )
    return {row["name"] for row in rows}


# --- Which files a check names --------------------------------------------------------------------


def _last(name: str) -> str:
    return name.rpartition("/")[2].casefold()


def _all(named: Mapping[int, Iterable[str]]) -> set[str]:
    return {name for names in named.values() for name in names}


def _look(workspace: Path, names: Iterable[str]) -> Seen:
    seen: Seen = {}
    for name in sorted(names):
        try:
            info = inside(workspace, name).stat()
        except (OSError, ValueError):  # it is not there, or the check says what is wrong with it
            continue
        seen[name] = f"{info.st_size} {info.st_mtime_ns}"
    return seen


def _named(workspace: Path, checks: Sequence[Check], known: Iterable[str]) -> dict[int, Named]:
    """The files of each check, by its number. `known` are names that may lie behind a link now, so
    that a look through the folder does not find them."""
    found: dict[int, Named] = {}
    for at, check in enumerate(checks):
        if isinstance(check, FileCheck | ReceiptCheck):
            found[at] = {_plain(workspace, check.path): True}
    commands = {at: c.argv for at, c in enumerate(checks) if isinstance(c, CommandCheck)}
    if commands:
        there = {name for name, _ in files(workspace.resolve())}.union(known)
        for at, argv in commands.items():
            words = _words(workspace, argv)
            # Without a dot or a folder it may be any word of a script.
            exact = {n for n in there if n in argv or ("/" in n and n.casefold() in words)}
            loose = {n for n in there if "." in _last(n) and _last(n) in words}
            found[at] = {name: name in exact or "/" not in name for name in exact | loose}
    return found


def _plain(workspace: Path, path: str) -> str:
    """One name for one file, however the check writes it. A link keeps its own name."""
    try:
        root = workspace.resolve()
        real, given = inside(root, path), Path(os.path.normpath(root / path))
        return (real if _same(real, given) else given).relative_to(root).as_posix()
    except (OSError, ValueError):
        return path


def _same(one: Path, other: Path) -> bool:
    return os.path.normcase(one) == os.path.normcase(other)


def _words(workspace: Path, argv: Sequence[str]) -> set[str]:
    """The paths and file names in a command, and in the scripts that it leads to."""
    words: set[str] = set()
    texts = ["\n".join(argv)]
    tried: set[str] = set(argv)
    scripts = [workspace / part for part in argv]  # the person may name one outside the folder
    read = 0
    while texts or scripts:
        for path in scripts:
            if read < _MAX_SCRIPTS and (text := _script(path)):
                read += 1
                texts.append(text)
        scripts = []
        for text in texts:
            for word in _WORD.findall(text):
                plain = word.replace("\\", "/").removeprefix("./")
                words |= {plain.casefold(), plain.rpartition("/")[2].casefold()}
                if "." in word and word not in tried and not Path(word).is_absolute():
                    tried.add(word)
                    with suppress(OSError, ValueError):
                        scripts.append(inside(workspace, word))
        texts = []
    return words


def _script(path: Path) -> str:
    """Its text, if it is one. A program or data in another form names nothing."""
    try:
        if not path.is_file() or path.stat().st_size > _MAX_SCRIPT:
            return ""
        raw = path.read_bytes()
    except (OSError, ValueError):
        return ""
    return "" if b"\0" in raw else raw.decode("utf-8", errors="replace")
