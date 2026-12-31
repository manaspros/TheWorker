"""The searchable record: what a person and the agents said, found again by its words.

A memory (`memory/`) finds the texts, by their words or as somebody else's does it. Everything that
must hold whichever one is used is here: what is stored, without keys, whose it is, who may read it,
its order, its room, how it is shown and that it goes. So a memory gets texts and returns numbers,
and each number is looked up here again.

The triggers of the database say what there is to find (`records`); a memory gets it just before a
search. Only this module reads or writes these tables, and every reader names an owner.

What an agent wrote in a task or chat after it had used a connection is left out: it may repeat
what somebody's account showed. So are our own notices. What a program gave, with `worker do` for
example, is not said to be the person's.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import time
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from ..memory.port import Answer, Name, Question, Text
from ..memory.words import Words
from ..store.db import Db
from . import clean, names
from .findings import READING, Findings
from .messages import tokens
from .names import Names, Other
from .place import Reach, project_of
from .search import pieces, words

_log = logging.getLogger(__name__)
QUESTION = 1_000  # characters of a question that are looked at
PROGRAM = "program"  # as `said_by`: it came from a program at this computer, not from the person
TOLD_TOKENS = 2_000
PAGE_TOKENS = 6_000  # for a person, who reads it without paying
_BATCH = 500
_AT_ONCE_S = 5.0  # how long a search waits for words that are not in the index yet
_GOOD = 0.6  # of the best match: these come first, the newest at the top
_FAR = 0.15  # of the best match: less than this is no match, whatever the memory says
_LOOKED = 300  # of the best that are put in order
_OWN = 0.2  # of the room, for the words that were asked for, when no text has the name among them
_MISSED = 3  # lines that do not fit into what is left, before it stops
_FEW = 3  # hits. With fewer it says that another name may help
_WHOLE = 320  # characters. Of a longer text the part around the words is shown
_ASKED = 200  # characters of the question that a short answer belongs to
_SHORT = 80  # an answer this short says nothing without its question
_AROUND = 200  # tokens for the words before and after the hits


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
        take_out(tx, owner)
        keys = clean.redactor()
        texts = []
        for row in _next(tx, owner):
            folder = _folder(tx, row)
            if folder is not None and folder not in projects:
                continue  # it came just now: the next time
            text = None if _repeats_a_service(tx, row) else _read(tx, row)
            if text is None or folder is None:
                tx.execute("DELETE FROM records WHERE seq = ? AND owner = ?", (row["seq"], owner))
                continue
            text = unicodedata.normalize("NFC", keys.text(text))
            texts.append(Text(row["seq"], text, row["at"]))
            tx.execute(
                "UPDATE records SET project = ? WHERE seq = ?", (projects[folder], row["seq"])
            )
        Words(tx).add(owner, texts)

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
        reader = _Reader(self._db, owner, reach)
        others = names.meant(query, Names(self._db).used(owner, reach))
        named = [
            Name(o.name, o.stands_for, partial(reader.inside, projects=o.projects)) for o in others
        ]
        answer = Words(self._db.read()).search(
            owner, Question(query, _LOOKED, reader.may_read, named)
        )
        best = _best(reader, answer, others)
        general = _of_question(answer.too_common, query, others)
        nowhere = tuple(_of_question(answer.missing, query, others))

        def found(hits: list[Hit]) -> Found:
            more = max(0, best.count - sum(h.times for h in hits))
            return Found(hits, more, general, len(reader.theirs), behind, cut, nowhere)

        terms = words(query) if answer.looked_for is None else answer.looked_for
        lines = _Lines(self, owner, best, _of_question(terms, query, others))
        lines.take(best.rows, limit - _AROUND)
        lines.beside(best.beside, lambda hits: tokens(render(found(hits))) <= limit)
        return found(lines.shown())

    def is_everywhere(self, owner: str, name: str) -> bool:
        """Whether so many texts of this person have it that it says nothing as a name."""
        self.catch_up(owner)
        return Words(self._db.read()).is_everywhere(owner, name)

    def _hit(self, owner: str, row: sqlite3.Row, terms: Sequence[str], name: str) -> _Read | None:
        """What a line shows, and the whole text, to know it again."""
        conn = self._db.read()
        text = _read(conn, row)
        if text is None:
            return None
        text = clean.redactor().text(text)
        hit = Hit(
            row["at"],
            row["kind"],
            passage(text, [*words(name), *terms]),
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

    def __init__(self, records: Records, owner: str, best: _Best, terms: Sequence[str]) -> None:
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
        gone = tx.execute("SELECT seq FROM records_gone WHERE owner = ?", (one,))
        Words(tx).remove(one, [seq for (seq,) in gone])
        tx.execute("DELETE FROM records_gone WHERE owner = ?", (one,))


def forget_owner(tx: sqlite3.Connection, owner: str) -> None:
    tx.execute("DELETE FROM records WHERE owner = ?", (owner,))
    tx.execute("DELETE FROM records_gone WHERE owner = ?", (owner,))
    Words(tx).forget(owner)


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


class _Reader:
    """What one asker may read. A memory asks it, and each number that it returns is looked up here
    again."""

    def __init__(self, db: Db, owner: str, reach: Reach) -> None:
        self._db, self._owner, self._reach = db, owner, reach
        self.theirs: set[int] = set()  # left out for their engine

    def rows(self, idents: Collection[int]) -> dict[int, sqlite3.Row]:
        reach, found = self._reach, {}
        bots = None if reach.bots is None else json.dumps(reach.bots)
        for row in self._db.read().execute(
            "SELECT * FROM records WHERE seq IN (SELECT value FROM json_each(?))"
            " AND owner = ? AND (? IS NULL OR project = ?)"
            " AND (? IS NULL OR bot_id IN (SELECT value FROM json_each(?)))",
            (json.dumps(list(idents)), self._owner, reach.project, reach.project, bots, bots),
        ):
            if reach.engine is None or row["said_by"] in ("", "any", reach.engine):
                found[row["seq"]] = row
            else:
                self.theirs.add(row["seq"])
        return found

    def may_read(self, idents: Collection[int]) -> set[int]:
        return set(self.rows(idents))

    def inside(self, idents: Collection[int], projects: frozenset[str]) -> set[int]:
        """A stored name counts for the texts of its own folder."""
        query = (
            "SELECT seq FROM records WHERE seq IN (SELECT value FROM json_each(?)) AND owner = ?"
            " AND project IN (SELECT value FROM json_each(?))"
        )
        values = (json.dumps(list(idents)), self._owner, json.dumps(sorted(projects)))
        return {seq for (seq,) in self._db.read().execute(query, values)}


@dataclass(frozen=True)
class _List:
    """What one name found: the good matches by date, then the others by how good they are."""

    rows: list[sqlite3.Row]
    scores: dict[int, float]  # of these rows
    best: float


@dataclass(frozen=True)
class _Best:
    rows: list[sqlite3.Row]  # in the order in which they take the room
    by: dict[int, str]  # the other name that found one of them
    beside: list[sqlite3.Row]  # that get only what is left
    beside_by: dict[int, str]
    place: dict[int, int]  # of a row, in what is shown
    count: int


def _of_question(said: Sequence[str], question: str, others: Sequence[Other]) -> list[str]:
    """A memory says which words it left out. Only words of the question are repeated, as any other
    one could be from a text that the asker may not read."""
    asked = {p for w in words(question) for p in (w, *pieces(w))} | {o.name for o in others}
    return [word for word in dict.fromkeys(said) if word in asked]


def _best(reader: _Reader, answer: Answer, others: Sequence[Other]) -> _Best:
    """The good matches by date, then the others by how good they are."""
    folders: dict[str, set[str]] = {}
    for other in others:
        folders.setdefault(other.name, set()).update(other.projects)
    worth: dict[str, dict[int, float]] = {"": {}} | {name: {} for name in folders}
    for one in answer.matches:
        if one.found_as in worth and 0 < one.relevance < math.inf:
            mine = worth[one.found_as]
            mine[one.id] = max(one.relevance, mine.get(one.id, 0.0))
    lists = {}  # by name. '': what was asked for
    for name, scores in worth.items():
        rows = reader.rows(scores)
        if name:
            rows = {seq: row for seq, row in rows.items() if row["project"] in folders[name]}
        lists[name] = _list(rows, scores)
    turns, by, place = _in_turn(lists)
    count = len({row["seq"] for one in lists.values() for row in one.rows})
    if others and not answer.knows_name:
        return _Best(turns, by, [], {}, place, count)
    # Texts have the name that was asked for. All that it finds by itself stays, so that a wrong
    # pair costs no answer. Of the others only a few lines fit, those that have the most first.
    beside = sorted(
        (row for row in turns if row["seq"] in by),
        key=lambda row: lists[by[row["seq"]]].scores[row["seq"]],
        reverse=True,
    )
    return _Best(lists[""].rows, {}, beside, by, place, count)


def _list(rows: Mapping[int, sqlite3.Row], said: Mapping[int, float]) -> _List:
    best = max((said[seq] for seq in rows), default=0.0)
    fit = [seq for seq in rows if said[seq] >= _FAR * best]
    most = sorted(fit, key=lambda seq: (said[seq], seq), reverse=True)[:_LOOKED]
    scores = {seq: said[seq] for seq in most}
    # All good matches count the same. Of the others, one with the rarer word is first.
    ordered = sorted(
        (rows[seq] for seq in scores),
        key=lambda r: (min(scores[r["seq"]], _GOOD * best), r["at"], r["seq"]),
        reverse=True,
    )
    return _List(ordered, scores, best)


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


def passage(text: str, terms: Sequence[str]) -> str:
    """One line: the whole text, or the part of it with the most of these words."""
    flat = " ".join(text.split())
    if len(flat) <= _WHOLE:
        return flat
    places = sorted(
        (m.start(), n)
        for n, word in enumerate(terms)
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
