"""What the harness tells a person about its own state, such as a provider that does not answer.

A notice is an event of type `notice`. It is not a message of a task, because an engine reads those.
The same thing is told once: `tell_once` keeps a mark of what it told last about a subject.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from ..home import Home
from ..store.db import parse_time
from ..store.events import emit

About = Literal[  # two of connect
    "engine",
    "watch",
    "cap",
    "schedule",
    "ask",
    "model",
    "program",
    "skill",
    "note",
    "forget",
    "name",
    "claim",
    "undo",
]
_TYPE = "notice"


@dataclass(frozen=True)
class Notice:
    seq: int
    at: datetime
    about: About
    text: str
    task_id: str | None
    theirs: str = ""  # the part that a program or an agent wrote
    folder: str = ""  # which one it is about. A hosted page does not show it


def tell(
    tx: sqlite3.Connection,
    owner: str,
    about: About,
    text: str,
    task_id: str | None = None,
    *,
    theirs: str = "",
    folder: str = "",
) -> None:
    """`theirs`: the part of the text that a program printed. The page shows it as it is."""
    more = {"theirs": theirs, "folder": folder}
    data = {"about": about, "text": text} | {key: value for key, value in more.items() if value}
    emit(tx, owner, _TYPE, data, task_id=task_id)


def tell_once(
    tx: sqlite3.Connection,
    owner: str,
    about: About,
    subject: str,
    mark: str,
    text: str,
    task_id: str | None = None,
    *,
    theirs: str = "",
) -> None:
    """`mark` says which time this is, such as the day. The same mark is not told again."""
    key = f"told.{about}.{subject}"
    row = tx.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is not None and row["value"] == mark:
        return
    tx.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, mark))
    tell(tx, owner, about, text, task_id, theirs=theirs)


def take_back(tx: sqlite3.Connection, owner: str, about: About, ident: str) -> None:
    """Delete what was told about this one thing."""
    tx.execute(
        "DELETE FROM events WHERE owner = ? AND type = ? AND json_extract(data, '$.about') = ?"
        " AND instr(data, ?)",
        (owner, _TYPE, about, ident),
    )


def recent(home: Home, owner: str, limit: int = 20, *, about: About | None = None) -> list[Notice]:
    """Newest first."""
    rows = home.db.read().execute(
        "SELECT * FROM events WHERE owner = ? AND type = ?"
        " AND coalesce(?, json_extract(data, '$.about')) = json_extract(data, '$.about')"
        " ORDER BY seq DESC LIMIT ?",
        (owner, _TYPE, about, limit),
    )
    found = []
    for r in rows:
        data = json.loads(r["data"])
        at = parse_time(r["at"])
        theirs, folder = data.get("theirs", ""), data.get("folder", "")
        found.append(
            Notice(r["seq"], at, data["about"], data["text"], r["task_id"], theirs, folder)
        )
    return found
