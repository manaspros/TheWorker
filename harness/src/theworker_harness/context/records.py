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
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from ..engines.redact import Redactor
from ..memory import load
from ..memory.load import WORDS, Changed, Guarded, NotAnswered, Settings
from ..memory.port import Answer, Match, Memory, Name, Question, Text
from ..memory.words import Words, drop_all
from ..store.db import Db, parse_time
from ..store.locks import held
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
_FOR_OTHERS = 20  # texts at once for a memory of somebody else, which may be slow with each
_GONE = 500  # deleted texts at once
_AT_ONCE_S = 5.0  # how long a search waits for words that are not in the index yet
_GOOD = 0.6  # of the best match: these come first, the newest at the top
_FAR = 0.15  # of the best match: less than this is no match, whatever the memory says
_LOOKED = 300  # of the best that are put in order
_WITH_OLD = 2_000  # the same with age: 300 newer ones that fit as well may hide an old answer
_LOOKED_INTO, _READ = 50, 4_000  # texts, and characters of each, to see whether a name is there
CHANGE_S = 5.0  # to wait for a change of the memory that another program makes
_FIRST_LAYER = 60.0  # days, of the time back from now. Each next one is twice as long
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


type _Key = tuple[bool, bool, str]  # by a program or not, replaced or not, and the whole text
type _Read = tuple[_Key, Hit]
type _Knows = Callable[[Sequence[sqlite3.Row]], bool]


@dataclass(frozen=True)
class Used:
    """The memory that has the texts, as it is stored with them. A person agreed to it."""

    use: str = WORDS
    version: str = ""
    sends_out: str = ""
    folder: str = ""  # under `memory` in the home folder. "": in the database
    name: str = ""
    options: str = ""  # their `fingerprint`


class Records:
    """`home`: the folder with config.toml, which says which memory is used."""

    def __init__(self, db: Db, home: Path | None = None) -> None:
        self._db = db
        self._home = home or db.path.parent

    # --- Which memory ------------------------------------------------------------------------

    def _other(self) -> Guarded | None:
        """The memory of somebody else, if one is used. None: the words."""
        chosen, now = load.settings(self._home), used(self._db.read())
        if chosen.use != now.use:
            chosen, now = self._after_the_change()
        if chosen.use == WORDS:
            load.close(self._home)
            return None
        if chosen.use != now.use:
            raise NotAnswered(
                f"config.toml names the memory {chosen.use}, but nobody has agreed to it here."
                f" A person does that at a terminal: worker memory use {chosen.use}. Or go back:"
                " worker memory use words"
            )
        if load.fingerprint(chosen.options) != now.options:  # it is not even started with them
            raise _another(now, ["what stands under [memory.options] in config.toml"])
        other = load.guarded(
            self._home, now.use, self._home / "memory" / now.folder, chosen.options
        )
        said = other.said()
        changed = [
            f"its {what}, {before} before and {after} now"
            for what, before, after in (
                ("name", now.name, said.name),
                ("version", now.version, said.version),
            )
            if before != after
        ]
        if said.sends_out != now.sends_out:
            changed.append(f"who else gets the texts, now: {said.sends_out or 'nobody'}")
        if changed:
            raise _another(now, changed)
        return other

    def _after_the_change(self) -> tuple[Settings, Used]:
        """config.toml and the database name two memories. Either one is being changed to the other
        just now, or a person wrote the words into the file by hand, which always works."""
        try:
            with held(change_lock(self._home), CHANGE_S):
                chosen, now = load.settings(self._home), used(self._db.read())
                if chosen.use == WORDS != now.use:
                    switch(self._db, Used(), instead_of=now)
                    now = Used()
                return chosen, now
        except TimeoutError:
            raise NotAnswered(
                "The memory is being changed just now, in another program. Ask again in a moment."
            ) from None

    # --- Keeping the index -------------------------------------------------------------------

    def catch_up(self, owner: str, seconds: float = _AT_ONCE_S) -> int:
        """Give new texts to the memory, and take out the deleted ones. Returns how many are left
        for the next time."""
        until = time.monotonic() + seconds
        if self._db.read().in_transaction:
            return self._behind(owner)
        other = self._other()
        if other is not None and self._has_gone(owner):
            other.call(self._alone(other, partial(self._take_out_of, owner=owner)))
        projects: dict[str, str] = {}
        while self._is_behind(owner) if other is None else self._has_new(owner):
            if time.monotonic() >= until:
                break
            self._look_up(owner, projects)
            if other is not None:
                give = partial(self._give, owner=owner, projects=projects)
                if not other.call(self._alone(other, give)):
                    break  # another program gives them just now, or it is not used any more
                continue
            with self._db.tx() as tx:
                if used(tx).use != WORDS:
                    break
                self._some(tx, owner, projects)
        return self._behind(owner) if other is None else self._new(owner)

    def _alone(self, other: Guarded, do: Callable[[Memory, str], bool]) -> Callable[[Memory], bool]:
        """For the thread of a memory: only one program at a time changes what is in it, from the
        reading of a text until it is noted that the memory has it. So nothing that is deleted
        meanwhile can stay there. False: another program does it now, or the texts belong to another
        memory by now. `do` gets the folder, to look again when it notes something."""

        def alone(memory: Memory) -> bool:
            with ExitStack() as after:
                after.callback(self._db.close)  # the connection of this thread
                try:
                    after.enter_context(held(_texts_lock(self._home, other.folder), 1))
                except TimeoutError:
                    return False
                return do(memory, other.folder)

        return alone

    def _give(self, memory: Memory, folder: str, owner: str, projects: Mapping[str, str]) -> bool:
        """What was given to one that is not used any more goes with its folder."""
        conn = self._db.read()
        texts, gone, places = self._texts(conn, owner, projects, _FOR_OTHERS)
        if used(conn).folder != folder:
            return False
        if texts:
            memory.add(owner, texts)
        with self._db.tx() as tx:
            if used(tx).folder != folder:
                return False
            _note(tx, owner, gone, places)
        return True

    def _take_out_of(self, memory: Memory, folder: str, owner: str) -> bool:
        """A deleted text stays noted until the memory has said that it does not have it."""
        conn = self._db.read()
        if used(conn).folder != folder:
            return False
        query = "SELECT seq FROM records_gone WHERE owner = ? ORDER BY seq"
        gone = [seq for (seq,) in conn.execute(query, (owner,))]
        nothing_left = not conn.execute(
            "SELECT 1 FROM records WHERE owner = ? LIMIT 1", (owner,)
        ).fetchone()
        if nothing_left:
            memory.forget(owner)
        for start in range(0, len(gone), _GONE):
            some = gone[start : start + _GONE]
            if not nothing_left:
                memory.remove(owner, some)
            out = list(set(some) - set(memory.held(owner, some)))
            with self._db.tx() as tx:
                if used(tx).folder != folder:
                    return False
                tx.execute(
                    "DELETE FROM records_gone WHERE owner = ?"
                    " AND seq IN (SELECT value FROM json_each(?))",
                    (owner, json.dumps(out)),
                )
        return True

    def _look_up(self, owner: str, projects: dict[str, str]) -> None:
        """The projects of the next texts. Not while we hold the lock of the database: a folder on
        a network can take long to answer, and nobody else could write."""
        conn = self._db.read()
        for row in _next(conn, owner, _BATCH):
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

    def _has_gone(self, owner: str) -> bool:
        query = "SELECT 1 FROM records_gone WHERE owner = ? LIMIT 1"
        return self._db.read().execute(query, (owner,)).fetchone() is not None

    def _has_new(self, owner: str) -> bool:
        return bool(_next(self._db.read(), owner, 1))

    def _new(self, owner: str) -> int:
        query = (
            "SELECT count(*) FROM records INDEXED BY records_new"
            " WHERE owner = ? AND project IS NULL"
        )
        return int(self._db.read().execute(query, (owner,)).fetchone()[0])

    def counts(self, owner: str) -> tuple[int, int]:
        """How many texts of this person the memory has, and how many are still to come."""
        query = "SELECT count(*) FROM records WHERE owner = ?"
        new = self._new(owner)
        return int(self._db.read().execute(query, (owner,)).fetchone()[0]) - new, new

    def _some(self, tx: sqlite3.Connection, owner: str, projects: Mapping[str, str]) -> None:
        take_out(tx, owner)
        texts, gone, places = self._texts(tx, owner, projects, _BATCH)
        Words(tx).add(owner, texts)
        _note(tx, owner, gone, places)

    def _texts(
        self, conn: sqlite3.Connection, owner: str, projects: Mapping[str, str], count: int
    ) -> tuple[list[Text], list[int], list[tuple[str, int]]]:
        """The next texts without keys, those that there is nothing to find of, and the project of
        each of the first."""
        keys = clean.redactor()
        texts, gone, places = [], [], []
        for row in _next(conn, owner, count):
            folder = _folder(conn, row)
            if folder is not None and folder not in projects:
                continue  # it came just now: the next time
            text = None if _repeats_a_service(conn, row) else _read(conn, row)
            if text is None or folder is None:
                gone.append(row["seq"])
                continue
            text = _clean(text, keys)
            texts.append(Text(row["seq"], text, row["at"]))
            places.append((projects[folder], row["seq"]))
        return texts, gone, places

    # --- Finding -----------------------------------------------------------------------------

    def search(
        self,
        owner: str,
        query: str,
        reach: Reach,
        *,
        limit: int = TOLD_TOKENS,
        now: datetime | None = None,
    ) -> Found:
        """The newest first among the good matches, then the weaker ones, inside `limit` tokens.
        Stored names that mean the same as one in the question are looked for too. `now`: only for
        a simulated time."""
        before = used(self._db.read())
        try:
            return self._search(owner, query, reach, limit, now)
        except (NotAnswered, sqlite3.OperationalError) as error:  # the second: its tables are gone
            if not isinstance(error, Changed) and used(self._db.read()) == before:
                raise
        return self._search(owner, query, reach, limit, now)  # now the new memory is asked

    def _search(
        self, owner: str, query: str, reach: Reach, limit: int, now: datetime | None
    ) -> Found:
        behind = self.catch_up(owner)
        chosen, age = load.settings(self._home), None
        if chosen.use != WORDS:  # it may send the question away, so before a key in it is cut
            query = _clean(query)
        query, cut = query[:QUESTION], len(query) > QUESTION
        if chosen.half_life_days:
            age = _Age(now or datetime.now(UTC), chosen.half_life_days, chosen.least)
        most = _WITH_OLD if age else _LOOKED
        reader = _Reader(self._db, owner, reach)
        others = names.meant(query, Names(self._db).used(owner, reach))
        answer = self._answer(owner, query, others, reader, most)
        best = _best(reader, answer, others, partial(self._knows, others), age)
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

    def _answer(
        self, owner: str, query: str, others: Sequence[Other], reader: _Reader, most: int
    ) -> Answer:
        """What the memory finds, for the question and for each other name in it."""
        other = self._other()
        inside = [partial(reader.inside, projects=o.projects) for o in others]
        whole = Question(
            query,
            most,
            reader.may_read,
            [Name(o.name, o.stands_for, one) for o, one in zip(others, inside, strict=True)],
        )
        if other is None:
            neighbours = load.settings(self._home).neighbours
            return Words(self._db.read(), neighbours=neighbours).search(owner, whole)

        def ask(question: Question) -> Answer:
            def search(memory: Memory) -> Answer | None:
                try:
                    if used(self._db.read()).folder != other.folder:
                        return None
                    return load.plain(memory.search(owner, question))
                finally:
                    self._db.close()  # also `may_read` opens a connection in that thread

            answer = other.call(search)
            if answer is None:
                raise other.changed()
            return answer

        if other.said().uses_names or not others:
            return ask(replace(whole, names=[n for n in whole.names if _clean(n.name) == n.name]))
        # It knows nothing of names, so it is asked once more with each in the place of the word.
        answer = ask(replace(whole, names=()))
        matches = [replace(one, found_as="") for one in answer.matches]
        for one, its in zip(others, inside, strict=True):

            def may_read(idents: Collection[int], its: Any = its) -> set[int]:
                return reader.may_read(its(idents))

            instead = _clean(names.instead(query, one.name, one.stands_for))
            said = ask(Question(instead, most, may_read))
            matches += [Match(m.id, m.relevance, one.name) for m in said.matches]
        return replace(answer, matches=matches, knows_name=None)

    def is_everywhere(self, owner: str, name: str) -> bool:
        """Whether so many texts of this person have it that it says nothing as a name."""
        if load.settings(self._home).use != WORDS:
            return False  # somebody else's memory may know nothing of words
        self.catch_up(owner)
        return Words(self._db.read()).is_everywhere(owner, name)

    def _knows(self, others: Sequence[Other], rows: Sequence[sqlite3.Row]) -> bool:
        """Whether one of these texts has a name as it was asked for, all of it. For a memory that
        does not say so."""
        conn = self._db.read()
        said = [_read(conn, row) or "" for row in rows[:_LOOKED_INTO]]
        asked, texts = [" ".join(o.stands_for) for o in others], [text[:_READ] for text in said]
        stems = names.stems([*asked, *texts])
        wanted, there = stems[: len(asked)], stems[len(asked) :]
        return any(set(name) <= set(text) for name in wanted for text in there)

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
        if row["newer"]:
            hit = replace(hit, mark=f"replaced on {row['newer_at'][:10]} by {row['newer']}")
        return (hit.by_program, bool(row["newer"]), " ".join(text.split())), hit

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
            # An old one may have had its turn before the newest, whose line it is.
            newest, first = max(old, hit, key=lambda h: h.at), min(old.first_at, hit.at)
            self._hits[key] = replace(newest, times=old.times + 1, first_at=first)
            self._place[key] = min(self._place[key], self._best.place[row["seq"]])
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
    Without an owner: for everybody. A memory of somebody else is not in the database, so there it
    is done after this transaction: `let_go`."""
    if used(tx).use != WORDS:
        return
    query = "SELECT DISTINCT owner FROM records_gone WHERE owner = coalesce(?, owner)"
    for (one,) in tx.execute(query, (owner,)).fetchall():
        gone = tx.execute("SELECT seq FROM records_gone WHERE owner = ?", (one,))
        Words(tx).remove(one, [seq for (seq,) in gone])
        tx.execute("DELETE FROM records_gone WHERE owner = ?", (one,))


def forget_owner(tx: sqlite3.Connection, owner: str) -> None:
    tx.execute("DELETE FROM records WHERE owner = ?", (owner,))
    if used(tx).use == WORDS:
        tx.execute("DELETE FROM records_gone WHERE owner = ?", (owner,))
        Words(tx).forget(owner)


def let_go(db: Db) -> str | None:
    """Take what is deleted out of a memory of somebody else. None: nothing of it is there any
    more, as the memory says. Else why not. It goes on with the next search or by itself."""
    now = used(db.read())
    load.close(db.path.parent, 2, but=now.folder)  # else the old one keeps its folder open here
    if now.use == WORDS:
        return None
    why = ""
    records = Records(db)
    query = "SELECT DISTINCT owner FROM records_gone"
    for (owner,) in db.read().execute(query).fetchall():
        try:
            records.catch_up(owner, 0)
        except NotAnswered as error:
            why = f" {error}"
    left = db.read().execute("SELECT count(*) FROM records_gone").fetchone()[0]
    if not left:
        return None
    return (
        f"{left} of the deleted texts are still in the memory {used(db.read()).use}. This is tried"
        " again by itself. If it stays so, end the other programs that use this memory, or go back"
        f" with `worker memory use words`, which deletes the folder of this memory.{why}"
    )


# --- Which memory has the texts -------------------------------------------------------------------


def used(conn: sqlite3.Connection) -> Used:
    row = conn.execute("SELECT value FROM settings WHERE key = 'memory'").fetchone()
    return Used(**json.loads(row["value"])) if row else Used()


def change_lock(home: Path) -> Path:
    """For a whole change to another memory, in config.toml and in the database."""
    return home / "locks" / "memory-change"


def _texts_lock(home: Path, folder: str) -> Path:
    """For who gives texts to the memory with this folder, or takes some out. Each has its own, so
    an old one that hangs does not hold up the new one."""
    return home / "locks" / f"memory-{folder}-texts"


def switch(db: Db, to: Used, *, instead_of: Used) -> None:
    """Another memory gets all texts, little by little as after an update, and what the old one has
    is deleted. Nothing happens if another program was quicker. The new folder is made here, so that
    nobody finds the new memory without it, or it without the new memory: `note_unused`."""
    place = db.path.parent / "memory"
    with db.tx() as tx:
        if used(tx) != instead_of:
            return
        if to.folder:
            (place / to.folder).mkdir(parents=True, exist_ok=True)
        if instead_of.folder:
            _note_folder(tx, place / instead_of.folder)
        drop_all(tx)
        tx.execute("DELETE FROM records_gone")
        tx.execute("UPDATE records SET project = NULL WHERE project IS NOT NULL")
        tx.execute(
            "INSERT OR REPLACE INTO settings(key, value) VALUES ('memory', ?)",
            (json.dumps(asdict(to)),),
        )


def _note_folder(tx: sqlite3.Connection, folder: Path) -> None:
    """`core/forget.py` deletes it, and tries again while a memory may still write there."""
    tx.execute("INSERT INTO forget_todo(what, path) VALUES ('file', ?)", (str(folder),))


def note_unused(db: Db) -> None:
    """The folders of memories that are not used and that nobody has noted, as after a program that
    ended in the middle of a change."""
    place = db.path.parent / "memory"
    there = {folder.name for folder in place.glob("m_*")}

    def unused(conn: sqlite3.Connection) -> list[Path]:
        noted = {r["path"] for r in conn.execute("SELECT path FROM forget_todo WHERE path <> ''")}
        folders = [place / name for name in sorted(there - {used(conn).folder})]
        return [folder for folder in folders if str(folder) not in noted]

    if unused(db.read()):
        with db.tx() as tx:  # after a change that is just being made
            for folder in unused(tx):
                _note_folder(tx, folder)


@contextmanager
def nobody_uses(home: Path, folder: str) -> Iterator[None]:
    """Nothing of the memory that had this folder runs any more, in no program, and none starts.
    Raises `TimeoutError` while a call of it still runs."""
    lock = load.lock_of(home, folder)
    with held(lock, 1):
        yield
    if not (home / "memory" / folder).exists():
        for one in (lock, _texts_lock(home, folder)):
            with suppress(OSError):  # somebody looks at it just now
                one.unlink(missing_ok=True)


def _another(now: Used, changed: list[str]) -> NotAnswered:
    return NotAnswered(
        f"The memory {now.use} is not the one that a person agreed to. Changed since then:"
        f" {'; '.join(changed)}. It got no text and no question. To agree to it as it is now, at a"
        f" terminal: worker memory use {now.use}. Or go back: worker memory use words"
    )


def _clean(text: str, keys: Redactor | None = None) -> str:
    """As a memory gets a text and a question: without keys."""
    return unicodedata.normalize("NFC", (keys or clean.redactor()).text(text))


def _note(
    tx: sqlite3.Connection, owner: str, gone: Sequence[int], places: Sequence[tuple[str, int]]
) -> None:
    """The memory has these texts now."""
    query = "DELETE FROM records WHERE seq = ? AND owner = ?"
    tx.executemany(query, [(seq, owner) for seq in gone])
    tx.executemany("UPDATE records SET project = ? WHERE seq = ?", places)


# --- What a row stands for ------------------------------------------------------------------------


def _next(conn: sqlite3.Connection, owner: str, count: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM records INDEXED BY records_new"
        " WHERE owner = ? AND project IS NULL ORDER BY seq LIMIT ?",
        (owner, count),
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
            "SELECT r.*, n.id AS newer, n.created_at AS newer_at FROM records r"
            " LEFT JOIN notes n ON r.kind = 'kept' AND n.replaces = r.ref"
            " WHERE r.seq IN (SELECT value FROM json_each(?))"
            " AND r.owner = ? AND (? IS NULL OR r.project = ?)"
            " AND (? IS NULL OR r.bot_id IN (SELECT value FROM json_each(?)))",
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


def _best(
    reader: _Reader, answer: Answer, others: Sequence[Other], knows: _Knows, age: _Age | None
) -> _Best:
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
        lists[name] = _list(rows, scores, age)
    turns, by, place = _in_turn(lists)
    count = len({row["seq"] for one in lists.values() for row in one.rows})
    known = answer.knows_name
    if others and not (knows(lists[""].rows) if known is None else known):
        return _Best(turns, by, [], {}, place, count)
    # Texts have the name that was asked for. All that it finds by itself stays, so that a wrong
    # pair costs no answer. Of the others only a few lines fit, those that have the most first.
    beside = sorted(
        (row for row in turns if row["seq"] in by),
        key=lambda row: (_holds(row), lists[by[row["seq"]]].scores[row["seq"]]),
        reverse=True,
    )
    return _Best(lists[""].rows, {}, beside, by, place, count)


def _holds(row: sqlite3.Row) -> bool:
    """Not a note that a later one replaced. Those stand behind everything else."""
    return row["newer"] is None


def _list(rows: Mapping[int, sqlite3.Row], said: Mapping[int, float], age: _Age | None) -> _List:
    best = max((said[seq] for seq in rows), default=0.0)
    fit = [seq for seq in rows if said[seq] >= _FAR * best]
    most = sorted(fit, key=lambda seq: (said[seq], seq), reverse=True)
    most = most[: _WITH_OLD if age else _LOOKED]
    # A good match is a good one however old it is. Of the weaker ones an older one counts less.
    good = _GOOD * best
    scores = {
        seq: said[seq] * (age.weight(rows[seq]["at"]) if age and said[seq] < good else 1)
        for seq in most
    }
    if age:
        return _List(
            _room_by_age([(said[seq], rows[seq]) for seq in most], good, age), scores, best
        )
    # All good matches count the same. Of the others, one with the rarer word is first.
    ordered = sorted(
        (rows[seq] for seq in most),
        key=lambda r: (_holds(r), min(said[r["seq"]], good), r["at"], r["seq"]),
        reverse=True,
    )
    return _List(ordered, scores, best)


@dataclass(frozen=True)
class _Age:
    """How much less an older text counts."""

    now: datetime
    half_life: float  # days
    least: float

    def _days(self, at: str) -> float:
        try:
            return max(0.0, (self.now - parse_time(at)) / timedelta(days=1))
        except ValueError:
            return 0.0

    def weight(self, at: str) -> float:
        return self._after(self._days(at))

    def _after(self, days: float) -> float:
        """With `least = 0` it may come to nothing. Such a text is still a match, and the last."""
        return max(1e-9, self.least + (1 - self.least) * 0.5 ** (days / self.half_life))

    def share(self, layer: int) -> float:
        """Of the room: as much as a text counts that is as old as the newest of this layer."""
        return self._after(_FIRST_LAYER * (2**layer - 1))

    def layer(self, at: str) -> int:
        """The time back from now in parts, each twice as long as the one before."""
        return int(math.log2(1 + self._days(at) / _FIRST_LAYER))


def _room_by_age(
    found: Sequence[tuple[float, sqlite3.Row]], good: float, age: _Age
) -> list[sqlite3.Row]:
    """In which order the rows take the room, so that later talk with the same words does not take
    all of it from an old answer. The layers take turns, a newer one more often than an older one.
    Inside a layer the best is first, then the newest."""
    worth = {row["seq"]: value for value, row in found}
    layers: dict[int, list[sqlite3.Row]] = {}
    for _, row in sorted(
        found, key=lambda one: (_holds(one[1]), one[0], one[1]["at"], one[1]["seq"])
    ):
        layers.setdefault(age.layer(row["at"]), []).append(row)
    share = {layer: age.share(layer) for layer in layers}

    def waits(row: sqlite3.Row) -> float:
        """A weaker match comes after every better one, whatever their layers."""
        return -min(worth[row["seq"]], good) if _holds(row) else math.inf

    return _take_turns(layers, share, waits)


def _take_turns[K](
    waiting: dict[K, list[sqlite3.Row]],
    share: Mapping[K, float],
    waits: Callable[[sqlite3.Row], float],
) -> list[sqlite3.Row]:
    """All rows, each list from its end. A list gets its share of the turns, and what it does not
    use goes to the others. What `waits` more comes after all that waits less."""
    had = dict.fromkeys(waiting, 0)

    def turn(name: K) -> tuple[float, float]:
        return waits(waiting[name][-1]), (had[name] + 1) / share[name]

    waiting, taken = dict(waiting), []
    while waiting:
        name = min(waiting, key=turn)
        had[name] += 1
        taken.append(waiting[name].pop())
        if not waiting[name]:
            del waiting[name]
    return taken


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

    def fit(row: sqlite3.Row) -> tuple[bool, float, bool, str, int]:
        """All good matches count the same, the name that was asked before the others. Of the weaker
        ones, one with the rarer word is first."""
        seq = row["seq"]
        good = _GOOD * top
        fits_ = good if seq in well else min(worth[seq], good)
        return _holds(row), fits_, seq not in by, row["at"], seq

    waiting = {
        name: [row for row in one.rows if by.get(row["seq"], "") == name]
        for name, one in lists.items()
    }

    def waits(row: sqlite3.Row) -> int:
        """The weaker matches of another name come after the good ones of every name."""
        return int(row["seq"] in by and worth[row["seq"]] < _GOOD * top) if _holds(row) else 2

    waiting = {name: rows[::-1] for name, rows in waiting.items() if rows}
    names_ = max(1, len(waiting) - ("" in waiting))
    turns = {name: (1 - _OWN) / names_ if name else _OWN for name in waiting}
    taken = _take_turns(waiting, turns, waits)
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
