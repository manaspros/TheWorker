"""What a person decides about names that mean the same: store a pair, agree to one that an agent
proposed, or take one back. How the search uses them is in `context/names.py`."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..context import names
from ..context.names import MOST_PAIRS, Pair
from ..context.place import Reach, project_of
from ..context.records import Records
from ..home import Home
from ..memory.load import NotAnswered
from ..store.db import now
from . import notices
from .errors import CoreError, NotFound


@dataclass(frozen=True)
class Undone:
    pair: Pair
    still: list[Pair]  # with the same two names, that count somewhere else
    joined: bool  # other pairs of this folder still lead from one name to the other


def add(home: Home, owner: str, folder: Path, name: str, other: str) -> str:
    """The id of the pair. Like a note, each one is told, as a command is no proof of a person."""
    name, other = names.one_line(name), names.one_line(other)
    if why := names.why_not(name, other):
        raise CoreError(why)
    _not_everywhere(home, owner, name, other)
    place = project_of(home.db, owner, folder)
    with home.db.tx() as tx:
        known = names.within(tx, owner, Reach(place, ("",)))
        old = names.alike(known, name, other)
        for pair in old:
            if pair.status == "yes":
                return pair.id
        # What an agent proposed is the person's own now, and stays when that work goes. An earlier
        # no is over.
        _delete(tx, owner, old)
        if sum(p.status != "no" for p in known) >= MOST_PAIRS:
            raise CoreError(f"This folder has {MOST_PAIRS} pairs already. Take some back first.")
        ident = names.put(tx, owner, place, "", name, other, "yes")
        _tell(tx, owner, _one(tx, owner, ident))
    return ident


def yes(home: Home, owner: str, ident: str) -> None:
    """The person agrees to what an agent proposed, also after a no."""
    pair = _one(home.db.read(), owner, ident)
    _not_everywhere(home, owner, pair.name, pair.other)
    with home.db.tx() as tx:
        done = tx.execute(
            "UPDATE same_names SET status = 'yes', decided_at = ?"
            " WHERE id = ? AND owner = ? AND status <> 'yes'",
            (now(), ident, owner),
        )
        if done.rowcount:
            _tell(tx, owner, pair)


def undo(home: Home, owner: str, ident: str) -> Undone:
    """Take a pair back, or say no to a proposal. A person means the two names, so it ends every
    pair of them in this folder, whichever bot it came through. The no is kept, and no agent there
    can propose it again. Undoing a no deletes it.

    A no to a proposal leaves what the person had agreed to before."""
    with home.db.tx() as tx:
        pair = _one(tx, owner, ident)
        same = names.alike(names.within(tx, owner, Reach()), pair.name, pair.other)
        ends = {"proposed": ("proposed",), "yes": ("yes", "proposed"), "no": ("no",)}[pair.status]
        gone = [p for p in same if p.folder == pair.folder and p.status in ends]
        if pair.status == "no":
            _delete(tx, owner, gone)
        for one in gone if pair.status != "no" else ():
            tx.execute(
                "UPDATE same_names SET status = 'no', decided_at = ? WHERE id = ? AND owner = ?",
                (now(), one.id, owner),
            )
        used = [p for p in names.within(tx, owner, Reach()) if p.status == "yes"]
    left = {p.id for p in used}
    here = [p for p in used if p.folder == pair.folder]
    return Undone(
        pair,
        [p for p in same if p.id in left],
        names.joined(pair.name, pair.other, here),
    )


def _delete(tx: sqlite3.Connection, owner: str, pairs: list[Pair]) -> None:
    """With what was told about them, as that has the names in it."""
    for pair in pairs:
        tx.execute("DELETE FROM same_names WHERE id = ? AND owner = ?", (pair.id, owner))
        notices.take_back(tx, owner, "name", pair.id)


def folders(home: Home, owner: str) -> list[str]:
    """Where this person has work or notes, for a page that asks for which folder a pair is."""
    rows = home.db.read().execute(
        "SELECT workspace FROM tasks WHERE owner = :me AND parent_id IS NULL"
        " UNION SELECT workspace FROM chats WHERE owner = :me"
        " UNION SELECT folder FROM notes WHERE owner = :me ORDER BY 1",
        {"me": owner},
    )
    return [r[0] for r in rows if r[0]]


def _one(conn: sqlite3.Connection, owner: str, ident: str) -> Pair:
    found = next((p for p in names.within(conn, owner, Reach()) if p.id == ident), None)
    if found is None:
        raise NotFound("pair of names")
    return found


def _not_everywhere(home: Home, owner: str, *both: str) -> None:
    for one in both:
        try:
            everywhere = Records(home.db).is_everywhere(owner, one)
        except NotAnswered as error:
            raise CoreError(str(error)) from error
        if everywhere:
            raise CoreError(f"{one!r} is in too many texts for a name. It would find them all.")


def _tell(tx: sqlite3.Connection, owner: str, pair: Pair) -> None:
    theirs = names.called(pair.name, pair.other)
    undo = f"To take it back: `worker names undo {pair.id}`."
    told = f"As you said, {theirs}, and a search for one finds the other. {undo}"
    notices.tell(tx, owner, "name", told, theirs=theirs, folder=pair.folder)
