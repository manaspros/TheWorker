"""The memory that is used if nobody chooses another one: it finds texts by their words.

It stands in the harness's own database, so a text and its words are stored and deleted in one
transaction. There is one text index (SQLite FTS5) for each person, so that nobody's words change
what another one finds, or its order.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from ..context import names
from ..context.search import TOKENS, pieces, word_parts, words
from ..store.db import Db
from .port import Answer, Match, Name, Question, Text

_PAGES = 500  # of an index that are written in one step
_COMMON = 20_000  # a word in more texts than this is left out
_READ = 30_000  # places in the index that are read for one search, and as many for other names
_SOME = 0.25  # of the best match: less than this is no match
_EVERYWHERE = 0.1  # of the texts: a word in more of them is no name
_ENOUGH = 500  # texts, to tell that


class Words:
    """For one connection. Whoever makes it says where a transaction begins and ends."""

    name = "words"
    version = "1"
    sends_out = ""
    uses_names = True

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    # --- Keeping -----------------------------------------------------------------------------

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        index = self._index(owner) or self._make(owner)
        self._conn.executemany(
            f"INSERT OR REPLACE INTO {index}(rowid, body, parts) VALUES (?,?,?)",  # noqa: S608
            ((one.id, one.text, word_parts(one.text)) for one in texts),
        )

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        if index := self._index(owner):
            query = f"DELETE FROM {index} WHERE rowid IN (SELECT value FROM json_each(?))"  # noqa: S608
            self._conn.execute(query, (json.dumps(ids),))

    def forget(self, owner: str) -> None:
        if index := self._index(owner):
            self._conn.execute(f"DROP TABLE {index}")

    def held(self, owner: str, ids: Sequence[int]) -> set[int]:
        if not (index := self._index(owner)):
            return set()
        query = f"SELECT rowid FROM {index} WHERE rowid IN (SELECT value FROM json_each(?))"  # noqa: S608
        return {ident for (ident,) in self._conn.execute(query, (json.dumps(ids),))}

    def _index(self, owner: str) -> str | None:
        name = _name_of(owner)
        query = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
        return name if self._conn.execute(query, (name,)).fetchone() else None

    def _make(self, owner: str) -> str:
        name = _name_of(owner)
        self._conn.execute(f"CREATE VIRTUAL TABLE {name} USING fts5(body, parts, {TOKENS})")
        # Without this a deleted word stays in the file.
        self._conn.execute(f"INSERT INTO {name}({name}, rank) VALUES ('secure-delete', 1)")  # noqa: S608
        return name

    # --- Finding -----------------------------------------------------------------------------

    def is_everywhere(self, owner: str, name: str) -> bool:
        """Whether so many texts of this person have it that it says nothing as a name."""
        if not (index := self._index(owner)):
            return False
        query = f"SELECT count(*) FROM {index}_docsize"  # noqa: S608
        size = self._conn.execute(query).fetchone()[0]
        count = self._count(index, names.phrase(name))
        return bool(count > _COMMON or (size >= _ENOUGH and count > size * _EVERYWHERE))

    def search(self, owner: str, question: Question) -> Answer:
        """The texts that have the most of the question, its rare words counting most.

        Another name counts for the words of the question that a text does not have, and never for
        more than them. So a text that has the name that was asked for is not worth less than
        another one."""
        if not (index := self._index(owner)):
            return Answer(())
        asked = self._asked(index, question.text)
        if not (asked.terms or asked.absent):
            return Answer((), asked.general)
        query = f"SELECT count(*) FROM (SELECT 1 FROM {index}_docsize LIMIT ?)"  # noqa: S608
        size = self._conn.execute(query, (_COMMON,)).fetchone()[0]
        weights = {word: math.log(1 + size / count) for word, count in asked.terms.items()}
        has = {word: self._matches(index, f'"{word}"') for word in weights}
        scores: dict[int, float] = {}
        for word, weight in weights.items():
            for ident in has[word]:
                scores[ident] = scores.get(ident, 0.0) + weight
        weights |= dict.fromkeys(asked.absent, math.log(1 + size))
        weights |= dict.fromkeys(asked.general, math.log(1 + size / _COMMON))
        lists = {"": _readable(scores, question)}  # by name. '': what was asked for
        general, read = [], 0
        of_name: dict[str, list[Name]] = {}  # one name can stand for two in the question
        for other in question.names:
            of_name.setdefault(other.name, []).append(other)
        for name, meant in of_name.items():
            match = names.phrase(name)
            count = self._count(index, match)
            if count > _COMMON or (read and read + count > _READ):
                general.append(name)
                continue
            read += count
            named: dict[int, float] = {}
            matches = self._matches(index, match)
            for other in meant:
                slot = [w for w in weights if w in other.stands_for]
                for ident in other.counts_for(matches):
                    missing = sum(weights[w] for w in slot if ident not in has.get(w, ()))
                    if missing:
                        worth = scores.get(ident, 0.0) + min(math.log(1 + size / count), missing)
                        named[ident] = max(worth, named.get(ident, 0.0))
            lists[name] = _readable(named, question)
        held = [w for w in words(" ".join(weights)) if w not in asked.general]
        own = lists[""].keys()

        def known(name: frozenset[str]) -> bool:
            """Whether a text that the asker may read has this name of the question, all of it."""
            there = [
                set[int]().union(*(has.get(p, ()) for p in (w, *pieces(w)))) & own
                for w in held
                if w in name
            ]
            return not there or bool(set.intersection(*there))

        found = {ident for one in lists.values() for ident in one}
        return Answer(
            [Match(i, score, name) for name, one in lists.items() for i, score in one.items()],
            asked.general + general,
            [w for w in held if not any(has.get(p, set()) & found for p in (w, *pieces(w)))],
            list(asked.terms),
            any(known(other.stands_for) for other in question.names) or not question.names,
        )

    def _asked(self, index: str, question: str) -> _Asked:
        found: dict[str, int] = {}
        general: list[str] = []
        absent: list[str] = []
        for word in dict.fromkeys(p for w in words(question) for p in (w, *pieces(w))):
            count = self._count(index, f'"{word}"')
            if count > _COMMON:
                general.append(word)
            elif count:
                found[word] = count
            else:
                absent.append(word)
        kept: dict[str, int] = {}
        read = 0
        for word, count in sorted(found.items(), key=lambda one: one[1]):
            if kept and read + count > _READ:
                general.append(word)
                continue
            kept[word] = count
            read += count
        return _Asked(kept, general, absent)

    def _count(self, index: str, match: str) -> int:
        """How many texts have it. More than _COMMON are not counted further."""
        query = f"SELECT count(*) FROM (SELECT 1 FROM {index} WHERE {index} MATCH ? LIMIT ?)"  # noqa: S608
        return int(self._conn.execute(query, (match, _COMMON + 1)).fetchone()[0])

    def _matches(self, index: str, match: str) -> set[int]:
        query = f"SELECT rowid FROM {index} WHERE {index} MATCH ?"  # noqa: S608
        return {ident for (ident,) in self._conn.execute(query, (match,))}


@dataclass(frozen=True)
class _Asked:
    terms: Mapping[str, int]  # the words to look for and how many texts have each, the rarest first
    general: list[str]  # left out, as they are in too many texts
    absent: list[str]  # in no text at all


def _readable(scores: Mapping[int, float], question: Question) -> dict[int, float]:
    """The best that the asker may read."""
    ordered = sorted(scores, key=lambda ident: (scores[ident], ident), reverse=True)
    found: dict[int, float] = {}
    best = 0.0
    for start in range(0, len(ordered), question.limit):
        some = ordered[start : start + question.limit]
        may = question.may_read(some)
        for ident in some:
            if ident not in may:
                continue
            best = best or scores[ident]
            if scores[ident] >= _SOME * best and len(found) < question.limit:
                found[ident] = scores[ident]
        if len(found) >= question.limit or (best and scores[some[0]] < _SOME * best):
            break
    return found


def _name_of(owner: str) -> str:
    return f"words_{hashlib.sha256(owner.encode()).hexdigest()[:24]}"


def drop_all(conn: sqlite3.Connection) -> None:
    """Another memory has the texts now."""
    for name in _all(conn):
        conn.execute(f"DROP TABLE {name}")


def _all(conn: sqlite3.Connection) -> Collection[str]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name GLOB 'words_*' AND sql LIKE 'CREATE VIRTUAL TABLE%'"
        )
    ]


def pack(db: Db) -> None:
    """Write every index anew, in short steps between which others can write. An index keeps the
    beginnings of some words to find its pages, and deleting a word leaves those."""
    for name in _all(db.read()):
        step = -_PAGES  # the first step says that all parts become one
        while True:
            with db.tx() as tx:
                if step < 0:
                    # An index in one part would be left as it is. With this row it has two.
                    tx.execute(f"DELETE FROM {name} WHERE rowid = 0")  # noqa: S608
                    tx.execute(f"INSERT INTO {name}(rowid, body, parts) VALUES (0,'x','')")  # noqa: S608
                before = tx.total_changes
                tx.execute(f"INSERT INTO {name}({name}, rank) VALUES ('merge', ?)", (step,))  # noqa: S608
                if tx.total_changes - before < 2:  # as SQLite says that nothing is left to do
                    tx.execute(f"DELETE FROM {name} WHERE rowid = 0")  # noqa: S608
                    break
            step = _PAGES
