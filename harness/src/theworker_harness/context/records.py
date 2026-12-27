"""The searchable record: what a person and the agents said, found again by its words.

One text index for each person, so that nobody's words change what another one finds, or its order.
The triggers of the database say what there is to index (`records`); its words are read here, just
before a search. Only this module reads or writes these tables, and every reader names an owner.

What an agent wrote in a task or chat after it had used a connection is left out: it may repeat
what somebody's account showed. So are our own notices. What a program gave, with `worker do` for
example, is not said to be the person's.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ..store.db import Db
from . import clean, names
from .findings import READING, Findings
from .messages import tokens
from .names import Names, Other
from .place import Reach, project_of
from .search import TOKENS, pieces, word_parts, words

_log = logging.getLogger(__name__)
QUESTION = 1_000  # characters of a question that are looked at
PROGRAM = "program"  # as `said_by`: it came from a program at this computer, not from the person
TOLD_TOKENS = 2_000
PAGE_TOKENS = 6_000  # for a person, who reads it without paying
_BATCH = 500
_AT_ONCE_S = 5.0  # how long a search waits for words that are not in the index yet
_PAGES = 500  # of an index that are written in one step
_COMMON = 20_000  # a word in more texts than this is left out
_READ = 30_000  # places in the index that are read for one search, and as many for other names
_GOOD = 0.6  # of the best match: these come first, the newest at the top
_SOME = 0.25  # of the best match: less than this is no match
_LOOKED = 300  # of the best that are put in order
_EVERYWHERE = 0.1  # of the texts: a word in more of them is no name
_ENOUGH = 500  # texts, to tell that
_OWN = 0.2  # of the room, for the words that were asked for, when no text has the name among them
_MISSED = 3  # lines that do not fit into what is left, before it stops
_FEW = 3  # hits. With fewer it says that another name may help
_WHOLE = 320  # characters. Of a longer text the part around the words is shown
_ASKED = 200  # characters of the question that a short answer belongs to
_SHORT = 80  # an answer this short says nothing without its question
_AROUND = 200  # tokens for the words before and after the hits

Term = tuple[str, int]  # a word, and how many texts have it


@dataclass(frozen=True)
class Hit:
    at: str
    kind: str  # goal, person, agent, run, note, finding or kept
    text: str  # a part of it, if it is long
    work: str  # the task or chat
    title: str
    ref: str
    project: str
    times: int = 1  # the same words again and again: this is the newest
    first_at: str = ""
    mark: str = ""  # what code knows about it now
    by_program: bool = False
    found_as: str = ""  # the other name that found it. '': the words that were asked for


@dataclass(frozen=True)
class Found:
    hits: list[Hit]
    more: int  # that match and did not fit
    general: list[str]  # words left out because they are nearly everywhere
    withheld: int  # said by agents of other engines
    behind: int  # texts whose words are not in the index yet
    cut: bool = False  # the question was longer than QUESTION
    nowhere: tuple[str, ...] = ()  # words of the question that nothing found has


type _Key = tuple[bool, str]  # the whole text, apart when a program gave it
type _Read = tuple[_Key, Hit]


class Records:
    def __init__(self, db: Db) -> None:
        self._db = db

    # --- Keeping the index -------------------------------------------------------------------

    def catch_up(self, owner: str, seconds: float = _AT_ONCE_S) -> int:
        """Put the words of new texts into the index, and take out those of deleted ones. Returns
        how many are left for the next time."""
        until = time.monotonic() + seconds
        if self._db.read().in_transaction:
            return self._behind(owner)
        projects: dict[str, str] = {}
        while self._is_behind(owner):
            if time.monotonic() >= until:
                return self._behind(owner)
            self._look_up(owner, projects)
            with self._db.tx() as tx:
                self._some(tx, owner, projects)
        return 0

    def _look_up(self, owner: str, projects: dict[str, str]) -> None:
        """The projects of the next texts. Not while we hold the lock of the database: a folder on
        a network can take long to answer, and nobody else could write."""
        conn = self._db.read()
        for row in _next(conn, owner):
            folder = _folder(conn, row)
            if folder is not None and folder not in projects:
                projects[folder] = _project(self._db, owner, folder)

    def _is_behind(self, owner: str) -> bool:
        query = (
            "SELECT 1 FROM records INDEXED BY records_new WHERE owner = ? AND project IS NULL"
            " UNION ALL SELECT 1 FROM records_gone WHERE owner = ? LIMIT 1"
        )
        return self._db.read().execute(query, (owner, owner)).fetchone() is not None

    def owners_behind(self) -> list[str]:
        rows = self._db.read().execute(
            "SELECT owner FROM records INDEXED BY records_new WHERE project IS NULL"
            " UNION SELECT owner FROM records_gone ORDER BY owner"
        )
        return [r["owner"] for r in rows]

    def _behind(self, owner: str) -> int:
        row = (
            self._db.read()
            .execute(
                "SELECT (SELECT count(*) FROM records INDEXED BY records_new"
                "  WHERE owner = ? AND project IS NULL)"
                " + (SELECT count(*) FROM records_gone WHERE owner = ?)",
                (owner, owner),
            )
            .fetchone()
        )
        return int(row[0])

    def _some(self, tx: sqlite3.Connection, owner: str, projects: Mapping[str, str]) -> None:
        index = _index_of(tx, owner, make=True)
        take_out(tx, owner)
        keys = clean.redactor()
        for row in _next(tx, owner):
            folder = _folder(tx, row)
            if folder is not None and folder not in projects:
                continue  # it came just now: the next time
            text = None if _repeats_a_service(tx, row) else _read(tx, row)
            if text is None or folder is None:
                tx.execute("DELETE FROM records WHERE seq = ? AND owner = ?", (row["seq"], owner))
                continue
            text = unicodedata.normalize("NFC", keys.text(text))
            tx.execute(
                f"INSERT INTO {index}(rowid, body, parts) VALUES (?,?,?)",  # noqa: S608
                (row["seq"], text, word_parts(text)),
            )
            tx.execute(
                "UPDATE records SET project = ? WHERE seq = ?", (projects[folder], row["seq"])
            )

    # --- Finding -----------------------------------------------------------------------------

    def search(
        self,
        owner: str,
        query: str,
        reach: Reach,
        *,
        limit: int = TOLD_TOKENS,
    ) -> Found:
        """The newest first among the good matches, then the weaker ones, inside `limit` tokens.
        Stored names that mean the same as one in the question are looked for too."""
        query, cut = query[:QUESTION], len(query) > QUESTION
        behind = self.catch_up(owner)
        conn = self._db.read()
        index = _index_of(conn, owner)
        asked = _asked(conn, index, query) if index else _Asked([], [], [])
        if index is None or not (asked.terms or asked.absent):
            return Found([], 0, asked.general, 0, behind, cut)
        others = names.meant(query, Names(self._db).used(owner, reach))
        best = _best(conn, index, owner, asked, others, reach)
        general = asked.general + best.general

        def found(hits: list[Hit]) -> Found:
            more = max(0, best.count - sum(h.times for h in hits))
            return Found(hits, more, general, best.withheld, behind, cut, best.nowhere)

        lines = _Lines(self, owner, best, asked.terms)
        lines.take(best.rows, limit - _AROUND)
        lines.beside(best.beside, lambda hits: tokens(render(found(hits))) <= limit)
        return found(lines.shown())

    def is_everywhere(self, owner: str, name: str) -> bool:
        """Whether so many texts of this person have it that it says nothing as a name."""
        self.catch_up(owner)
        conn = self._db.read()
        index = _index_of(conn, owner)
        if index is None:
            return False
        query = "SELECT count(*) FROM records WHERE owner = ?"
        size = conn.execute(query, (owner,)).fetchone()[0]
        count = _count(conn, index, names.phrase(name))
        return bool(count > _COMMON or (size >= _ENOUGH and count > size * _EVERYWHERE))

    def _hit(self, owner: str, row: sqlite3.Row, terms: Sequence[Term], name: str) -> _Read | None:
        """What a line shows, and the whole text, to know it again."""
        conn = self._db.read()
        text = _read(conn, row)
        if text is None:
            return None
        text = clean.redactor().text(text)
        by_name = [*((word, 1) for word in words(name)), *terms]
        hit = Hit(
            row["at"],
            row["kind"],
            passage(text, by_name),
            row["work"],
            _title(conn, row["work"]),
            row["ref"],
            row["project"],
            first_at=row["at"],
            by_program=row["said_by"] == PROGRAM,
            found_as=name,
        )
        if hit.kind == "finding":
            hit = replace(hit, mark=self._mark(owner, hit))
        return (hit.by_program, " ".join(text.split())), hit

    def _mark(self, owner: str, hit: Hit) -> str:
        """A finding is compared with its files each time that it is shown."""
        known = Findings(self._db).get(owner, Path(hit.project), hit.ref, watch_folder=False)
        if known is None or known.stale:
            return "STALE, a file changed since"
        if known.status != "found":
            return "nobody has looked again since"
        return f"its quotes are in the files, {READING}"


class _Lines:
    """The hits that fit. The same words again and again are one line."""

    def __init__(self, records: Records, owner: str, best: _Best, terms: Sequence[Term]) -> None:
        self._records, self._owner, self._terms = records, owner, terms
        self._best = best
        self._hits: dict[_Key, Hit] = {}
        self._place: dict[_Key, int] = {}
        self._seen: dict[int, _Key] = {}

    def _read(self, row: sqlite3.Row, name: str) -> _Read | None:
        return self._records._hit(self._owner, row, self._terms, name)

    def take(self, rows: Sequence[sqlite3.Row], room: int) -> None:
        """As many as fit in this order."""
        used = 0
        for row in rows:
            name = self._best.by.get(row["seq"], "")
            if (read := self._read(row, name)) is None:
                continue
            new = read[0] not in self._hits
            used += tokens(line(read[1])) + 1 if new else 0
            if used > room:
                break
            self._put(row, read)
        while self._hits and sum(tokens(line(h)) + 1 for h in self._hits.values()) > room:
            self._hits.popitem()  # "5 times since" came later

    def beside(self, rows: Sequence[sqlite3.Row], fits: Callable[[list[Hit]], bool]) -> None:
        """What another name found, as long as nothing of what is there has to go for it."""
        missed = 0
        for row in rows:
            name, before = self._best.beside_by[row["seq"]], dict(self._hits)
            if (key := self._seen.get(row["seq"])) in self._hits:
                self._hits[key] = replace(self._hits[key], found_as=name)
            elif read := self._read(row, name):
                self._put(row, read)
            if not fits(self.shown()):
                self._hits, missed = before, missed + 1
            if missed == _MISSED:
                break

    def _put(self, row: sqlite3.Row, read: _Read) -> None:
        key, hit = read
        self._seen[row["seq"]] = key
        if old := self._hits.get(key):
            at, first = max(old.at, hit.at), min(old.first_at, hit.at)
            self._hits[key] = replace(old, times=old.times + 1, at=at, first_at=first)
        else:
            self._hits[key], self._place[key] = hit, self._best.place[row["seq"]]

    def shown(self) -> list[Hit]:
        return [self._hits[key] for key in sorted(self._hits, key=self._place.__getitem__)]


def by_program(tx: sqlite3.Connection, ref: str) -> None:
    """A program gave this task or message, in the transaction that stores it. The words may be an
    agent's, so they are not said to be the person's, and no agent of another engine gets them."""
    tx.execute("UPDATE records SET said_by = ? WHERE ref = ?", (PROGRAM, ref))


def take_out(tx: sqlite3.Connection, owner: str | None = None) -> None:
    """Remove the words of deleted texts from the index, in the transaction that deleted them.
    Without an owner: for everybody."""
    query = "SELECT DISTINCT owner FROM records_gone WHERE owner = coalesce(?, owner)"
    for (one,) in tx.execute(query, (owner,)).fetchall():
        if index := _index_of(tx, one):
            tx.execute(
                f"DELETE FROM {index} WHERE rowid IN"  # noqa: S608
                " (SELECT seq FROM records_gone WHERE owner = ?)",
                (one,),
            )
        tx.execute("DELETE FROM records_gone WHERE owner = ?", (one,))


def pack(db: Db) -> None:
    """Write every index anew, in short steps between which others can write. An index keeps the
    beginnings of some words to find its pages, and deleting a word leaves those."""
    names = [
        row["name"]
        for row in db.read().execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
            " AND name GLOB 'words_*' AND sql LIKE 'CREATE VIRTUAL TABLE%'"
        )
    ]
    for name in names:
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


def forget_owner(tx: sqlite3.Connection, owner: str) -> None:
    tx.execute("DELETE FROM records WHERE owner = ?", (owner,))
    tx.execute("DELETE FROM records_gone WHERE owner = ?", (owner,))
    if index := _index_of(tx, owner):
        tx.execute(f"DROP TABLE {index}")


def _index_of(conn: sqlite3.Connection, owner: str, *, make: bool = False) -> str | None:
    """The name of this person's index. It is made with the first text."""
    name = f"words_{hashlib.sha256(owner.encode()).hexdigest()[:24]}"
    query = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
    if conn.execute(query, (name,)).fetchone():
        return name
    if not make:
        return None
    conn.execute(f"CREATE VIRTUAL TABLE {name} USING fts5(body, parts, {TOKENS})")
    # Without this a deleted word stays in the file.
    conn.execute(f"INSERT INTO {name}({name}, rank) VALUES ('secure-delete', 1)")  # noqa: S608
    return name


# --- What a row stands for ------------------------------------------------------------------------


def _next(conn: sqlite3.Connection, owner: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM records INDEXED BY records_new"
        " WHERE owner = ? AND project IS NULL ORDER BY seq LIMIT ?",
        (owner, _BATCH),
    ).fetchall()


def _project(db: Db, owner: str, folder: str) -> str:
    """A folder that cannot be one stays as it is stored, so that its texts are found by the
    person, and by no run."""
    try:
        return project_of(db, owner, Path(folder)) if folder else ""
    except (OSError, ValueError, RuntimeError) as error:
        _log.warning("a folder in the record cannot be looked up: %s", error)
        return folder


def _read(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """Like `_words_of`, but a text that cannot be read counts as gone. The rest goes on."""
    try:
        return _words_of(conn, row)
    except Exception as error:
        if getattr(error, "sqlite_errorcode", None) is not None:
            raise  # it is the database, not this row
        _log.warning("%s %s cannot be searched: %s", row["kind"], row["ref"], type(error).__name__)
        return None


def _words_of(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """The text itself, read where it is kept. None: it is not there any more."""
    kind, ref = row["kind"], (row["ref"],)
    if kind == "goal":
        found = conn.execute("SELECT title, goal FROM tasks WHERE id = ?", ref).fetchone()
        if found is None:
            return None
        first = (found["goal"].strip().splitlines() or [""])[0][:120]
        same = found["title"] == first.strip()
        return str(found["goal"] if same else f"{found['title']}\n{found['goal']}")
    if kind in ("person", "agent"):
        return _message(conn, row)
    if kind == "finding":
        found = conn.execute("SELECT question, answer FROM findings WHERE id = ?", ref).fetchone()
        return f"{found['question']}\n{found['answer']}" if found else None
    table, column = {
        "run": ("runs", "summary"),
        "note": ("blobs", "text"),
        "kept": ("notes", "text"),
    }[kind]
    query = f"SELECT {column} AS text FROM {table} WHERE id = ?"  # noqa: S608
    found = conn.execute(query, ref).fetchone()
    return str(found["text"]) if found and found["text"] else None


def _message(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    found = conn.execute(
        "SELECT rowid AS n, text, chat_id, task_id FROM messages WHERE id = ?", (row["ref"],)
    ).fetchone()
    if found is None:
        return None
    text = str(found["text"])
    if row["kind"] == "agent" or len(text) > _SHORT:
        return text
    column = "task_id" if found["task_id"] else "chat_id"
    asked = conn.execute(
        f"SELECT role, text FROM messages WHERE {column} = ? AND rowid < ?"  # noqa: S608
        " AND role <> 'harness' ORDER BY rowid DESC LIMIT 1",
        (row["work"], found["n"]),
    ).fetchone()
    if asked is None or asked["role"] != "agent" or _repeats_a_service(conn, row, always=True):
        return text
    question = " ".join(asked["text"].split())
    return f"(asked: {question[-_ASKED:]}) {text}"


def _repeats_a_service(conn: sqlite3.Connection, row: sqlite3.Row, *, always: bool = False) -> bool:
    if not always and row["kind"] in ("goal", "person"):
        return False
    query = (
        "SELECT 1 FROM calls WHERE (task_id = ? OR chat_id = ?) AND created_at <= ?"
        " AND status IN ('sent','ok','error','unknown')"
        " UNION ALL SELECT 1 FROM used_service WHERE work = ? AND at <= ? LIMIT 1"
    )
    work, at = row["work"], row["at"]
    return conn.execute(query, (work, work, at, work, at)).fetchone() is not None


def _folder(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    if row["kind"] == "finding":
        query, ident = "SELECT workspace FROM findings WHERE id = ?", row["ref"]
        found = conn.execute(query, (ident,)).fetchone()
    else:
        found = conn.execute(
            "SELECT workspace FROM tasks WHERE id = ? UNION ALL"
            " SELECT workspace FROM chats WHERE id = ? UNION ALL"
            " SELECT folder FROM notes WHERE id = ?",
            (row["work"], row["work"], row["work"]),
        ).fetchone()
    return str(found["workspace"]) if found else None


def _title(conn: sqlite3.Connection, work: str) -> str:
    found = conn.execute(
        "SELECT title FROM tasks WHERE id = ? UNION ALL SELECT title FROM chats WHERE id = ?",
        (work, work),
    ).fetchone()
    return " ".join(found["title"].split())[:80] if found else ""


# --- Matching -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Asked:
    terms: list[Term]  # the words to look for, the rarest first
    general: list[str]  # left out, as they are in too many texts
    absent: list[str]  # in no text at all


@dataclass(frozen=True)
class _List:
    """What one name found: the good matches by date, then the others by how good they are."""

    rows: list[sqlite3.Row]
    scores: dict[int, float]  # of these rows
    best: float
    theirs: set[int]  # left out for their engine


@dataclass(frozen=True)
class _Best:
    rows: list[sqlite3.Row]  # in the order in which they take the room
    by: dict[int, str]  # the other name that found one of them
    beside: list[sqlite3.Row]  # that get only what is left
    beside_by: dict[int, str]
    place: dict[int, int]  # of a row, in what is shown
    count: int
    general: list[str]  # other names that are in too many texts
    withheld: int  # left out for their engine
    nowhere: tuple[str, ...]


def _asked(conn: sqlite3.Connection, index: str, query: str) -> _Asked:
    found: dict[str, int] = {}
    general: list[str] = []
    absent: list[str] = []
    for word in dict.fromkeys(p for w in words(query) for p in (w, *pieces(w))):
        count = _count(conn, index, f'"{word}"')
        if count > _COMMON:
            general.append(word)
        elif count:
            found[word] = count
        else:
            absent.append(word)
    kept: list[Term] = []
    read = 0
    for word, count in sorted(found.items(), key=lambda one: one[1]):
        if kept and read + count > _READ:
            general.append(word)
            continue
        kept.append((word, count))
        read += count
    return _Asked(kept, general, absent)


def _count(conn: sqlite3.Connection, index: str, match: str) -> int:
    """How many texts have it. More than _COMMON are not counted further."""
    query = f"SELECT count(*) FROM (SELECT 1 FROM {index} WHERE {index} MATCH ? LIMIT ?)"  # noqa: S608
    return int(conn.execute(query, (match, _COMMON + 1)).fetchone()[0])


def _matches(conn: sqlite3.Connection, index: str, match: str) -> set[int]:
    query = f"SELECT rowid FROM {index} WHERE {index} MATCH ?"  # noqa: S608
    return {seq for (seq,) in conn.execute(query, (match,))}


def _inside(
    conn: sqlite3.Connection, owner: str, found: set[int], projects: frozenset[str]
) -> set[int]:
    """A stored name counts for the texts of its own folder."""
    query = (
        "SELECT seq FROM records WHERE seq IN (SELECT value FROM json_each(?)) AND owner = ?"
        " AND project IN (SELECT value FROM json_each(?))"
    )
    rows = conn.execute(query, (json.dumps(list(found)), owner, json.dumps(sorted(projects))))
    return {seq for (seq,) in rows}


def _best(
    conn: sqlite3.Connection,
    index: str,
    owner: str,
    asked: _Asked,
    others: Sequence[Other],
    reach: Reach,
) -> _Best:
    """The rows that have the most of the question, its rare words counting most: the good ones by
    date, then the others by how good they are.

    Another name counts for the words of the question that a row does not have, and never for more
    than them. So a row that has the name that was asked for is not worth less than another one."""
    size = conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM records WHERE owner = ? LIMIT ?)", (owner, _COMMON)
    ).fetchone()[0]
    weights = {word: math.log(1 + size / count) for word, count in asked.terms}
    has = {word: _matches(conn, index, f'"{word}"') for word in weights}
    scores: dict[int, float] = {}
    for word, weight in weights.items():
        for seq in has[word]:
            scores[seq] = scores.get(seq, 0.0) + weight
    weights |= dict.fromkeys(asked.absent, math.log(1 + size))
    weights |= dict.fromkeys(asked.general, math.log(1 + size / _COMMON))
    lists = {"": _reachable(conn, owner, scores, reach)}  # by name. '': what was asked for
    general, read = [], 0
    of_name: dict[str, list[Other]] = {}  # one name can stand for two in the question
    for other in others:
        of_name.setdefault(other.name, []).append(other)
    for name, meant in of_name.items():
        match = names.phrase(name)
        count = _count(conn, index, match)
        if count > _COMMON or (read and read + count > _READ):
            general.append(name)
            continue
        read += count
        named: dict[int, float] = {}
        matches = _matches(conn, index, match)
        for other in meant:
            slot = [w for w in weights if w in other.stands_for]
            for seq in _inside(conn, owner, matches, other.projects):
                missing = sum(weights[w] for w in slot if seq not in has.get(w, ()))
                if missing:
                    worth = scores.get(seq, 0.0) + min(math.log(1 + size / count), missing)
                    named[seq] = max(worth, named.get(seq, 0.0))
        lists[name] = _reachable(conn, owner, named, reach)
    held = [w for w in words(" ".join(weights)) if w not in asked.general]
    own = lists[""].scores.keys()

    def known(name: frozenset[str]) -> bool:
        """Whether a text that the asker may read has this name of the question, all of it."""
        there = [
            set[int]().union(*(has.get(p, ()) for p in (w, *pieces(w)))) & own
            for w in held
            if w in name
        ]
        return not there or bool(set.intersection(*there))

    turns, by, place = _in_turn(lists)
    rows = {row["seq"]: row for one in lists.values() for row in one.rows}
    theirs = {seq for one in lists.values() for seq in one.theirs}
    nowhere = tuple(
        w for w in held if not any(has.get(p, set()) & rows.keys() for p in (w, *pieces(w)))
    )
    count, withheld = len(rows), len(theirs)
    if others and not any(known(other.stands_for) for other in others):
        return _Best(turns, by, [], {}, place, count, general, withheld, nowhere)
    # Texts have the name that was asked for. All that it finds by itself stays, so that a wrong
    # pair costs no answer. Of the others only a few lines fit, those that have the most first.
    beside = sorted(
        (row for row in turns if row["seq"] in by),
        key=lambda row: lists[by[row["seq"]]].scores[row["seq"]],
        reverse=True,
    )
    return _Best(lists[""].rows, {}, beside, by, place, count, general, withheld, nowhere)


def _in_turn(
    lists: Mapping[str, _List],
) -> tuple[list[sqlite3.Row], dict[int, str], dict[int, int]]:
    """In which order the rows take the room, the other name that found each, and its place in what
    is shown.

    The names take turns, so that one of them with many texts does not crowd out the right one. The
    words that were asked for have `_OWN` of the turns. What is shown is in the order of how good it
    is."""
    own = lists[""]
    top = max(one.best for one in lists.values())
    fits = own.best >= _GOOD * top
    well = {seq for seq, score in own.scores.items() if fits and score >= _GOOD * own.best}
    by: dict[int, str] = {}
    worth = dict(own.scores)
    for name, one in lists.items():
        for seq, score in one.scores.items() if name else ():
            if seq not in well and score > worth.get(seq, 0.0):
                worth[seq], by[seq] = score, name

    def fit(row: sqlite3.Row) -> tuple[float, bool, str, int]:
        """All good matches count the same, the name that was asked before the others. Of the weaker
        ones, one with the rarer word is first."""
        seq = row["seq"]
        good = _GOOD * top
        return good if seq in well else min(worth[seq], good), seq not in by, row["at"], seq

    waiting = {
        name: [row for row in one.rows if by.get(row["seq"], "") == name]
        for name, one in lists.items()
    }

    def waits(row: sqlite3.Row) -> bool:
        """The weaker matches of another name come after the good ones of every name."""
        return row["seq"] in by and worth[row["seq"]] < _GOOD * top

    waiting = {name: rows[::-1] for name, rows in waiting.items() if rows}
    names_ = max(1, len(waiting) - ("" in waiting))
    turns = {name: (1 - _OWN) / names_ if name else _OWN for name in waiting}
    had = dict.fromkeys(waiting, 0)

    def turn(name: str) -> tuple[bool, float]:
        return waits(waiting[name][-1]), (had[name] + 1) / turns[name]

    taken = []
    while waiting:
        name = min(waiting, key=turn)
        had[name] += 1
        taken.append(waiting[name].pop())
        if not waiting[name]:
            del waiting[name]
    shown = sorted(taken, key=fit, reverse=True)
    return taken, by, {row["seq"]: at for at, row in enumerate(shown)}


def _reachable(
    conn: sqlite3.Connection, owner: str, scores: Mapping[int, float], reach: Reach
) -> _List:
    """The best rows that the asker may read."""
    ordered = sorted(scores, key=lambda seq: (scores[seq], seq), reverse=True)
    bots = None if reach.bots is None else json.dumps(reach.bots)
    found: dict[int, sqlite3.Row] = {}
    best, theirs = 0.0, set()
    for start in range(0, len(ordered), _LOOKED):
        rows = {
            row["seq"]: row
            for row in conn.execute(
                "SELECT * FROM records WHERE seq IN (SELECT value FROM json_each(?))"
                " AND owner = ? AND (? IS NULL OR project = ?)"
                " AND (? IS NULL OR bot_id IN (SELECT value FROM json_each(?)))",
                (
                    json.dumps(ordered[start : start + _LOOKED]),
                    owner,
                    reach.project,
                    reach.project,
                    bots,
                    bots,
                ),
            )
        }
        for seq in ordered[start : start + _LOOKED]:
            if seq not in rows:
                continue
            if reach.engine is not None and rows[seq]["said_by"] not in ("", "any", reach.engine):
                theirs.add(seq)
                continue
            best = best or scores[seq]
            if scores[seq] >= _SOME * best and len(found) < _LOOKED:
                found[seq] = rows[seq]
        if len(found) >= _LOOKED or (best and scores[ordered[start]] < _SOME * best):
            break
    # All good matches count the same. Of the others, one with the rarer word is first.
    rows_ = sorted(
        found.values(),
        key=lambda r: (min(scores[r["seq"]], _GOOD * best), r["at"], r["seq"]),
        reverse=True,
    )
    return _List(rows_, {seq: scores[seq] for seq in found}, best, theirs)


def passage(text: str, terms: Sequence[Term]) -> str:
    """One line: the whole text, or the part of it with the most of these words."""
    flat = " ".join(text.split())
    if len(flat) <= _WHOLE:
        return flat
    places = sorted(
        (m.start(), n)
        for n, (word, _) in enumerate(terms)
        for m in re.finditer(re.escape(_stem(word)), flat, re.IGNORECASE)
    )
    start, most = 0, 0
    for at, _ in places:
        those = {n for other, n in places if at <= other < at + _WHOLE * 3 // 4}
        if len(those) > most:
            start, most = at, len(those)
    start = max(0, start - _WHOLE // 5)
    if start:  # at the beginning of a sentence or a word
        cut = [m.end() for m in re.finditer(r"[.!?;:] |\s", flat[start : start + _WHOLE // 5])]
        start += cut[0] if cut else 0
    part = flat[start : start + _WHOLE]
    if start + _WHOLE < len(flat):
        part = part.rsplit(" ", 1)[0] + " …"
    return ("… " if start else "") + part


def _stem(word: str) -> str:
    """The index finds `ports` by `port` and the other way round, so the place is looked up by the
    beginning of the word."""
    return word if len(word) < 5 else word[: max(4, len(word) - 3)]


# --- Words ----------------------------------------------------------------------------------------

_WHO = {
    "goal": "the person gave the task",
    "person": "the person said in",
    "agent": "an agent said in",
    "run": "an agent said at the end of a run of",
    "note": "an agent noted in",
    "finding": "an agent found in",
    "kept": "the person wrote down",
}
HEAD = (
    "From the record of what was said, the newest first among the good matches. Each line says when"
    " it was said and by whom. It may have changed since, and what an agent said nobody checked."
)


def line(hit: Hit, *, you: bool = False) -> str:
    """`you`: the person themself reads it."""
    where = f' "{hit.title}" ({hit.work[:13]})' if hit.title else ""
    whose = "a program" if hit.by_program else "you" if you else "the person"
    who = _WHO[hit.kind].replace("the person", whose)
    said = f"{hit.at[:10]} {who}{where}"
    if hit.times > 1:
        said += f", {hit.times} times since {hit.first_at[:10]}"
    if hit.found_as:
        said += f", found as {hit.found_as}"
    if hit.mark:
        said += f", {hit.ref}: {hit.mark}"
    return f"- {said}: {hit.text}"


def render(found: Found, *, you: bool = False) -> str:
    """Without a match it says why."""
    parts = ["Nothing in the record matches."]
    if found.hits:
        parts = [HEAD, *(line(hit, you=you) for hit in found.hits)]
    if found.general and not found.hits:
        parts = [
            f"Too general: {', '.join(found.general)} is in too many texts. Use rarer words, such"
            " as a name."
        ]
    if found.more:
        parts.append(f"At least {found.more} more match. Use more or rarer words.")
    if found.withheld:
        parts.append(f"{found.withheld} more were said by agents of other engines or by a program.")
    if hint := _another_name(found):
        parts.append(hint)
    if found.cut:
        parts.append(f"Only the first {QUESTION:,} characters of the question were looked for.")
    if found.behind:
        parts.append(f"{found.behind} texts are not searchable yet. Try again later.")
    return "\n".join(parts)


def _another_name(found: Found) -> str:
    """The search knows words and no meaning, so whoever asks may know better."""
    if any(hit.found_as for hit in found.hits) or not (
        found.nowhere or found.more + len(found.hits) < _FEW
    ):
        return ""
    missing = ", ".join(f'"{word[:40]}"' for word in found.nowhere[:3])
    why = f"No text found has {missing}." if missing else "Little was found."
    return f"{why} If the thing has another name, search for that one."
