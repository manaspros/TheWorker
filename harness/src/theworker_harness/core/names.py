"""What a person decides about names that mean the same: store a pair, agree to one that an agent
proposed, or take one back. How the search uses them is in `context/names.py`."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..context import names
from ..context.names import MOST_PAIRS, Names, Pair
from ..context.place import Reach, project_of
from ..context.records import Records
from ..home import Home
from ..store.db import now
from . import notices
from .errors import CoreError, NotFound


def add(home: Home, owner: str, folder: Path, name: str, other: str) -> str:
    """The id of the pair. Like a note, each one is told, as a command is no proof of a person."""
    name, other = names.one_line(name), names.one_line(other)
    if why := names.why_not(name, other):
        raise CoreError(why)
    _not_everywhere(home, owner, name, other)
    place = project_of(home.db, owner, folder)
    with home.db.tx() as tx:
        known = names.within(tx, owner, Reach(place, ("",)))
        old = names.same(known, place, name, other)
        if old and old.status == "yes":
            return old.id
        if old:  # an agent proposed it. Now it is the person's own, and stays when that work goes
            tx.execute(
                "DELETE FROM same_names WHERE id = ? AND owner = ? AND status = 'proposed'",
                (old.id, owner),
            )
        if len(known) >= MOST_PAIRS:
            raise CoreError(f"This folder has {MOST_PAIRS} pairs already. Take some back first.")
        pair = names.put(tx, owner, place, "", name, other, "yes")
        _tell(tx, owner, pair)
    return pair


def yes(home: Home, owner: str, ident: str) -> None:
    """The person agrees to what an agent proposed."""
    pair = _one(home, owner, ident)
    _not_everywhere(home, owner, pair.name, pair.other)
    with home.db.tx() as tx:
        done = tx.execute(
            "UPDATE same_names SET status = 'yes', decided_at = ?"
            " WHERE id = ? AND owner = ? AND status = 'proposed'",
            (now(), ident, owner),
        )
        if done.rowcount:
            _tell(tx, owner, ident)


def undo(home: Home, owner: str, ident: str) -> None:
    """Take a pair back, or say no to a proposal."""
    with home.db.tx() as tx:
        done = tx.execute("DELETE FROM same_names WHERE id = ? AND owner = ?", (ident, owner))
    if not done.rowcount:
        raise NotFound("pair of names")


def folders(home: Home, owner: str) -> list[str]:
    """Where this person has work or notes, for a page that asks for which folder a pair is."""
    rows = home.db.read().execute(
        "SELECT workspace FROM tasks WHERE owner = :me AND parent_id IS NULL"
        " UNION SELECT workspace FROM chats WHERE owner = :me"
        " UNION SELECT folder FROM notes WHERE owner = :me ORDER BY 1",
        {"me": owner},
    )
    return [r[0] for r in rows if r[0]]


def _one(home: Home, owner: str, ident: str) -> Pair:
    found = next((p for p in Names(home.db).all(owner) if p.id == ident), None)
    if found is None:
        raise NotFound("pair of names")
    return found


def _not_everywhere(home: Home, owner: str, *both: str) -> None:
    for one in both:
        if Records(home.db).is_everywhere(owner, one):
            raise CoreError(f"{one!r} is in too many texts for a name. It would find them all.")


def _tell(tx: sqlite3.Connection, owner: str, pair: str) -> None:
    undo = f"To take it back: `worker names undo {pair}`."
    told = f"Two names count as the same now, as you said. {undo}"
    notices.tell(tx, owner, "name", told)
