"""What a person wrote down: a dated text about a folder, which the record finds again.

There were single facts with one present value each. They did not find enough more than the search
alone (bench/RESULTS-MEMORY.md), so a note is only a text. A newer one does not close an older one:
the search shows both with their dates, the newer first. Only when the person says that it replaces
a certain older one does that one stand behind everything else.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..context import clean
from ..context.place import project_of
from ..home import Home
from ..store.db import new_id, now
from . import notices
from .errors import CoreError

MAX_CHARS = 2_000


def remember(home: Home, owner: str, folder: Path, text: str, replaces: str | None = None) -> str:
    """The id of the note. The person is told of each one, as the command line is no proof that a
    person typed it. `replaces`: a note about the same folder, which stays and stands behind."""
    text = text.strip()
    if not text:
        raise CoreError("Say what to write down.")
    if len(text) > MAX_CHARS:
        raise CoreError(f"A note has at most {MAX_CHARS:,} characters. Put more into a file.")
    if clean.has_key(text):
        raise CoreError("This looks like it holds a password or a key. A note must not.")
    note = new_id("note")
    place = project_of(home.db, owner, folder)
    with home.db.tx() as tx:
        also = ""
        if replaces:
            _can_be_replaced(tx, owner, place, replaces)
            also = f" It replaces {replaces}."
        tx.execute(
            "INSERT INTO notes(id, owner, folder, text, created_at, replaces) VALUES (?,?,?,?,?,?)",
            (note, owner, place, text, now(), replaces),
        )
        told = f"A note was written down as yours.{also} To take it back: worker forget note {note}"
        notices.tell(tx, owner, "note", told)
    return note


def _can_be_replaced(tx: sqlite3.Connection, owner: str, folder: str, note: str) -> None:
    query = "SELECT 1 FROM notes WHERE id = ? AND owner = ? AND folder = ?"
    if tx.execute(query, (note, owner, folder)).fetchone() is None:
        raise CoreError(f"There is no note {note} of yours about this folder.")
    newer = tx.execute("SELECT id FROM notes WHERE replaces = ?", (note,)).fetchone()
    if newer:
        raise CoreError(f"{note} is replaced already, by {newer['id']}. Replace that one.")
