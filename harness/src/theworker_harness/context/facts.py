"""A notebook of decisions: what a person said holds, since when, and what it replaced.

A fact comes only from a person who says that it is one. Each scope, name and relation has one
present value, which the database keeps. A value is never changed: a new one closes the old one.
Only this module reads or writes the table, and every reader names an owner.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, get_args

from ..store.db import Db, new_id, now
from ..store.events import emit
from ..types import ToolError
from . import clean
from .messages import tokens
from .place import Reach
from .search import words

Relation = Literal["is", "decided", "depends_on"]
TOLD_TOKENS = 400
MAX_NAME, MAX_VALUE = 80, 400
_ENOUGH = 0.6  # of the best match
_COMMON = 0.5  # a word in more than this part of the names brings no fact in by itself
_FEW = 4  # with so few names every word is rare


@dataclass(frozen=True)
class Fact:
    id: str
    project: str
    bot_id: str
    name: str
    relation: Relation
    value: str
    source_ref: str
    true_from: str | None
    true_to: str | None
    learned_at: str
    closed_at: str | None
    closed_why: str | None
    closed_by: str | None

    @property
    def present(self) -> bool:
        return self.closed_at is None and self.true_to is None


class Facts:
    def __init__(self, db: Db) -> None:
        self._db = db

    def would_close(
        self, owner: str, name: str, relation: Relation = "is", *, project: str = "", bot: str = ""
    ) -> Fact | None:
        """What a new value takes the place of. Shown before it is stored."""
        query = f"{_MINE} AND project = ? AND bot_id = ? AND key = ? AND relation = ?{_PRESENT}"
        row = self._db.read().execute(query, (owner, project, bot, key_of(name), relation))
        found = row.fetchone()
        return _fact(found) if found else None

    def remember(
        self,
        owner: str,
        name: str,
        value: str,
        relation: Relation = "is",
        *,
        project: str = "",
        bot: str = "",
        source: str = "",
        since: str | None = None,
        until: str | None = None,
        wrong: bool = False,
        at: str | None = None,
    ) -> Fact:
        """Store what the person said. The old value is closed as replaced, or as wrong when they
        say that it never held. With `until` it is past already and closes nothing."""
        name, value = " ".join(name.split()), " ".join(value.split())
        at = at or now()
        _check(name, value, relation, since, until, at)
        old = self.would_close(owner, name, relation, project=project, bot=bot)
        if old and until is None and old.value == value:
            return old
        ident = new_id("fact")
        with self._db.tx() as tx:
            if old and until is None:
                tx.execute(
                    "UPDATE facts SET closed_at = ?, closed_why = ?, closed_by = ?"
                    " WHERE id = ? AND owner = ?",
                    (at, "wrong" if wrong else "replaced", ident, old.id, owner),
                )
            tx.execute(
                "INSERT INTO facts(id, owner, project, bot_id, name, key, relation, value,"
                " source_ref, true_from, true_to, learned_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *(ident, owner, project, bot, name, key_of(name), relation, value),
                    *(source, since, until, at),
                ),
            )
            told = f"The notebook has a new line: {name}, {value}."
            emit(tx, owner, "notice", {"about": "fact", "text": told, "fact": ident})
        return self.get(owner, ident)

    def get(self, owner: str, ident: str) -> Fact:
        row = self._db.read().execute(f"{_MINE} AND id = ?", (owner, ident)).fetchone()
        if row is None:
            raise ToolError(f"There is no fact {ident!r}.")
        return _fact(row)

    def undo(self, owner: str, ident: str) -> None:
        """Take a line back, as if it had never been written. What it replaced holds again."""
        fact = self.get(owner, ident)
        if fact.closed_at is not None:
            raise ToolError("A newer line replaced this one. Take the newer one back first.")
        with self._db.tx() as tx:
            closed = tx.execute(
                "SELECT id FROM facts WHERE closed_by = ? AND owner = ?", (ident, owner)
            ).fetchall()
            tx.execute("DELETE FROM facts WHERE id = ? AND owner = ?", (ident, owner))
            for row in closed:
                tx.execute(
                    "UPDATE facts SET closed_at = NULL, closed_why = NULL"
                    " WHERE id = ? AND owner = ?",
                    (row["id"], owner),
                )

    def all(self, owner: str, reach: Reach, *, closed: bool = False) -> list[Fact]:
        """The folder's own before what holds everywhere."""
        bots = None if reach.bots is None else json.dumps(reach.bots)
        rows = self._db.read().execute(
            f"{_MINE} AND (? IS NULL OR project IN ('', ?))"  # noqa: S608
            " AND (? IS NULL OR bot_id IN (SELECT value FROM json_each(?)))"
            f"{'' if closed else _PRESENT}"
            " ORDER BY key, relation, project DESC, learned_at DESC, id",
            (owner, reach.project, reach.project, bots, bots),
        )
        return [_fact(row) for row in rows]

    def search(
        self, owner: str, query: str, reach: Reach, *, limit: int = TOLD_TOKENS
    ) -> list[Fact]:
        """Present facts whose names share rarer words with the text, best first."""
        facts = self.all(owner, reach)
        names = [_stems(fact.name) for fact in facts]
        spread = Counter(stem for stems in names for stem in stems)
        asked = {stem for word in words(query) for stem in _stems(word)}
        total = len({fact.name for fact in facts})
        scored = []
        for fact, stems in zip(facts, names, strict=True):
            shared = stems & asked
            if any(total <= _FEW or spread[s] <= _COMMON * total for s in shared):
                scored.append((sum(math.log(1 + total / spread[s]) for s in shared), fact))
        best = max((score for score, _ in scored), default=0.0)
        scored.sort(key=lambda one: -one[0])  # equal ones keep their order: the nearer first
        shown, room = [], limit - tokens(HEAD) - 1
        for score, fact in scored:
            size = tokens(line(fact, facts)) + 1
            if score < _ENOUGH * best or size > room:
                break
            shown.append(fact)
            room -= size
        return shown


def projects(conn: sqlite3.Connection, owner: str) -> list[tuple[str, str]]:
    """Every fact with its folder, for a forget."""
    rows = conn.execute("SELECT id, project FROM facts WHERE owner = ?", (owner,))
    return [(r["id"], r["project"]) for r in rows]


# --- Rules ----------------------------------------------------------------------------------------

_MINE = "SELECT * FROM facts WHERE owner = ?"
_PRESENT = " AND closed_at IS NULL AND true_to IS NULL"


def key_of(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def _fact(row: sqlite3.Row) -> Fact:
    return Fact(**{name: row[name] for name in Fact.__dataclass_fields__})


def _check(
    name: str, value: str, relation: str, since: str | None, until: str | None, at: str
) -> None:
    if not name or not value:
        raise ToolError("Give a name and what holds for it.")
    if len(name) > MAX_NAME or len(value) > MAX_VALUE:
        raise ToolError(
            f"A name has at most {MAX_NAME} characters and a value {MAX_VALUE}. Keep it to one"
            " decision."
        )
    if relation not in get_args(Relation):
        raise ToolError(f"{relation!r} is no relation.")
    if clean.has_key(f"{name}\n{value}"):
        raise ToolError("This looks like a password or a key. The notebook must not hold one.")
    if any(day is not None and day > at for day in (since, until)):
        raise ToolError("Write down what holds now or held before, not what will be.")
    if since and until and since > until:
        raise ToolError("It cannot end before it began.")


def _stems(text: str) -> set[str]:
    found = re.findall(r"[^\W_]+", key_of(text))
    return {re.sub(r"(?<=\w{3})(ings?|ed|es|s)$", "", word) for word in found}


# --- Words ----------------------------------------------------------------------------------------

HEAD = "Noted by the person as decided or true, with the day on which they said it:"
_SAYS = {"is": "", "decided": "decided: ", "depends_on": "depends on "}


def line(fact: Fact, among: Sequence[Fact] = ()) -> str:
    """`among`: facts that are shown or known with it. Of two scopes both are said."""
    since = f", true since {fact.true_from[:10]}" if fact.true_from else ""
    other = any(key_of(f.name) == key_of(fact.name) and f.project != fact.project for f in among)
    where = (" in this folder" if fact.project else " everywhere else") if other else ""
    said = f"- {fact.name}{where}: {_SAYS[fact.relation]}{fact.value} (said {fact.learned_at[:10]}"
    if fact.present:
        return f"{said}{since})"
    if fact.closed_at is None:
        return f"{said}{since}; it held until {str(fact.true_to)[:10]})"
    why = {"replaced": "replaced", "wrong": "was wrong"}[str(fact.closed_why)]
    gone = "" if fact.closed_by else "; the newer value was forgotten"
    return f"{said}; NO LONGER, {why} on {fact.closed_at[:10]}{gone})"


def render(facts: Sequence[Fact]) -> str:
    """Nothing at all when there are none."""
    return "\n".join([HEAD, *(line(f, facts) for f in facts)]) if facts else ""
