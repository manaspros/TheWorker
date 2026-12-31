"""Other names for a thing, so that a search by words finds what was said under another one.

They are stored: a person said that two names mean the same. An agent can only propose that, and
what it proposed is not used before the person's yes, which `core/names.py` takes. What the person
refused is kept, so that it is not proposed again. A pair counts inside its folder and, like
everything that was said through a bot that others use, only for that bot and for the person.
"""

from __future__ import annotations

import contextlib
import sqlite3
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import groupby

from ..store.db import Db, new_id, now
from ..store.events import emit
from ..types import ToolContext, ToolError
from . import clean
from .place import Reach, reach_of
from .search import TOKENS, pieces, words

MOST_MEANT = 6  # that stored pairs add to a question
_STEPS = 3  # from one name to the next, and to the next
MAX_CHARS = 60
MOST_OPEN = 5  # proposals that wait for the person, in one folder
MOST_PAIRS = 300  # in one folder

# With the words that every search leaves out. As a name, one of them would find nearly everything.
_GENERAL_WORDS = """
all any app bad big bot chat code day everything first folder good it job last long me my new next
no nothing now ok old one other our own part place project run service short small some something
stuff system task text that them they thing things this time today tomorrow two us we work yes
yesterday you your
"""
_GENERAL = frozenset(_GENERAL_WORDS.split())


@dataclass(frozen=True)
class Other:
    name: str
    stands_for: frozenset[str]  # words of the question
    projects: frozenset[str]  # where it counts


@dataclass(frozen=True)
class Pair:
    id: str
    folder: str
    bot_id: str
    name: str
    other: str
    status: str  # proposed, yes or no
    work: str | None  # the task or chat whose agent proposed it
    at: str


def one_line(name: str) -> str:
    return " ".join(name.split())


# --- What is stored -------------------------------------------------------------------------------


class Names:
    def __init__(self, db: Db) -> None:
        self._db = db

    def all(self, owner: str) -> list[Pair]:
        """What waits for the person first, then what counts, then what they refused. The newest
        first."""
        query = (
            "SELECT * FROM same_names WHERE owner = ? ORDER BY CASE status"
            " WHEN 'proposed' THEN 0 WHEN 'yes' THEN 1 ELSE 2 END, created_at DESC, id"
        )
        return [_pair(r) for r in self._db.read().execute(query, (owner,))]

    def used(self, owner: str, reach: Reach) -> list[Pair]:
        """The pairs that a person agreed to and that this reader may know of, the oldest first."""
        return [p for p in within(self._db.read(), owner, reach) if p.status == "yes"]

    def propose(self, ctx: ToolContext, name: str, other: str) -> str:
        """Asked by an agent. It hears nothing about pairs that it does not reach."""
        name, other = one_line(name), one_line(other)
        if why := why_not(name, other):
            raise ToolError(why)
        reach = replace(reach_of(self._db, ctx), engine=None)
        folder = reach.project or ""
        with self._db.tx() as tx:
            known = within(tx, ctx.owner, reach)
            states = {p.status for p in alike(known, name, other) if p.folder == folder}
            if "yes" in states:
                return "This pair is stored already."
            if "proposed" in states:
                return "This pair is proposed already."
            if "no" in states:
                return "The person said no to this pair. Do not propose it again."
            if sum(p.status == "proposed" for p in known) >= MOST_OPEN:
                raise ToolError(f"{MOST_OPEN} pairs of names wait for the person already.")
            row = tx.execute(
                "SELECT bot_id FROM tasks WHERE id = ? UNION ALL"
                " SELECT bot_id FROM chats WHERE id = ?",
                (ctx.task_id, ctx.chat_id),
            ).fetchone()
            bot = (row["bot_id"] if row else None) or ""
            pair = put(tx, ctx.owner, folder, bot, name, other, "proposed", ctx.scope)
            told = (
                f"An agent proposes that {called(name, other)}. It counts only after your yes:"
                f" `worker names yes {pair}`. To see them: `worker names`."
            )
            theirs = called(name, other)
            data = {"about": "name", "text": told, "theirs": theirs, "folder": folder}
            emit(tx, ctx.owner, "notice", data, task_id=ctx.task_id)
        return f"Proposed: {name!r} is {other!r}. It counts only after the person's yes."


def within(conn: sqlite3.Connection, owner: str, reach: Reach) -> list[Pair]:
    """The stored and proposed pairs of this owner inside a reach."""
    query = (
        "SELECT * FROM same_names WHERE owner = ? AND (? IS NULL OR folder = ?)"
        " ORDER BY created_at, rowid"
    )
    rows = conn.execute(query, (owner, reach.project, reach.project))
    return [_pair(r) for r in rows if reach.bots is None or r["bot_id"] in reach.bots]


def _pair(row: sqlite3.Row) -> Pair:
    at = row["decided_at"] or row["created_at"]
    return Pair(
        row["id"],
        row["folder"],
        row["bot_id"],
        row["name"],
        row["other"],
        row["status"],
        row["work"],
        at,
    )


def put(
    tx: sqlite3.Connection,
    owner: str,
    folder: str,
    bot_id: str,
    name: str,
    other: str,
    status: str,
    work: str | None = None,
) -> str:
    ident, at = new_id("same"), now()
    tx.execute(
        "INSERT INTO same_names(id, owner, folder, bot_id, name, other, status, work, created_at,"
        " decided_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (ident, owner, folder, bot_id, name, other, status, work, at, at if work is None else None),
    )
    return ident


def why_not(name: str, other: str) -> str | None:
    """What two names cannot be. It rests on the names alone, so that it tells an agent nothing."""
    for one in (name, other):
        if not one or not words(one):
            return f"{one!r} is no name to search for. Use a name with a word that says something."
        if len(one) > MAX_CHARS:
            return f"A name has at most {MAX_CHARS} characters."
        if any(map(_unseen, one)):
            return "A name cannot have characters that nobody sees or that turn the text around."
        if clean.has_key(one):
            return "One of these looks like a password or a key."
        if all(word.casefold() in _GENERAL for word in words(one)):
            return f"{one!r} is too common for a name. It would find nearly everything."
    first, second = stems([name, other])
    if not first or not second:
        return "One of these has no word to search for."
    if places(first, second) or places(second, first):
        return "One of these names is inside the other, so a search finds both already."
    return None


def _unseen(char: str) -> bool:
    """Control, direction and format characters, and those that look like nothing."""
    code = ord(char)
    return (
        unicodedata.category(char)[0] == "C"
        or char in "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"
        or 0x180B <= code <= 0x180F
        or 0xFE00 <= code <= 0xFE0F
        or 0xE0100 <= code <= 0xE01EF
    )


def called(name: str, other: str) -> str:
    return f"{name!r} is also called {other!r}"


def alike(pairs: Sequence[Pair], name: str, other: str) -> list[Pair]:
    """The pairs with the same two names, in any order and spelling."""
    texts = [name, other, *(n for p in pairs for n in (p.name, p.other))]
    wanted, *known = map(frozenset, _two_by_two(stems(texts)))
    return [p for p, both in zip(pairs, known, strict=True) if both == wanted]


def joined(name: str, other: str, pairs: Sequence[Pair]) -> bool:
    """Whether a search for one of two names finds the other by these pairs."""
    (wanted, *found) = stems([other, *(o.name for o in meant(name, pairs))])
    return wanted in found


def _two_by_two[T](found: Sequence[T]) -> list[tuple[T, T]]:
    return list(zip(found[::2], found[1::2], strict=True))


def meant(question: str, pairs: Sequence[Pair]) -> list[Other]:
    """What else the names in this question are called, the nearest first. Names lead to names,
    for a few steps and to a few names, each folder by itself."""
    if not pairs:
        return []
    asked = words(question)
    texts = [question, *(n for p in pairs for n in (p.name, p.other)), *asked]
    spelled: dict[tuple[str, ...], str] = {}  # one name in two spellings is one name
    text, *stem = stems(texts)
    ends = _two_by_two(stem[: 2 * len(pairs)])
    of_word = dict(zip(asked, stem[2 * len(pairs) :], strict=True))
    found: dict[tuple[tuple[str, ...], frozenset[str]], tuple[int, int, str, set[str]]] = {}
    for folder in dict.fromkeys(p.folder for p in pairs):
        links: dict[tuple[str, ...], list[tuple[tuple[str, ...], int, str]]] = {}
        for at, (pair, (one, two)) in enumerate(zip(pairs, ends, strict=True)):
            if pair.folder == folder:
                links.setdefault(one, []).append((two, at, pair.other))
                links.setdefault(two, []).append((one, at, pair.name))
        for name in _longest(links, text):
            slot = frozenset(w for w, own in of_word.items() if own and set(own) <= set(name))
            seen, edge = {name}, [name]
            for step in range(1, _STEPS + 1):
                following = []
                for here in edge:
                    for there, at, shown in links[here]:
                        if there in seen:
                            continue
                        seen.add(there)
                        following.append(there)
                        if places(there, text):
                            continue
                        old = found.setdefault(
                            (there, slot), (step, at, spelled.setdefault(there, shown), set())
                        )
                        old[3].add(folder)
                edge = following
    nearest = sorted(found.items(), key=lambda one: one[1][:2])[:MOST_MEANT]
    return [Other(shown, slot, frozenset(where)) for (_, slot), (_, _, shown, where) in nearest]


def _longest(names: Iterable[tuple[str, ...]], text: tuple[str, ...]) -> list[tuple[str, ...]]:
    """The names that stand in the text, but not one that is only a part of a longer one there."""
    at = {name: places(name, text) for name in names}
    return [
        name
        for name, mine in at.items()
        if any(
            not any(
                len(longer) > len(spot) and spot[0] in longer and spot[-1] in longer
                for theirs in at.values()
                for longer in theirs
            )
            for spot in mine
        )
    ]


def instead(question: str, name: str, stands_for: frozenset[str]) -> str:
    """The question with another name in the place of the words that it stands for."""
    text = _composed(question)
    said, put = [], False
    for in_word, chars in groupby(text, lambda c: unicodedata.category(c)[0] in "LNM" or c == "_"):
        part = "".join(chars)
        if in_word and part in stands_for:
            part, put = "" if put else name, True
        said.append(part)
    return "".join(said)


# --- Words ----------------------------------------------------------------------------------------


def phrase(name: str) -> str:
    """As the text index wants it: these words, one after the other. `frontDoor` also as two."""
    plain = "".join(c if unicodedata.category(c)[0] in "LNM" else " " for c in _composed(name))
    apart = " ".join(" ".join(pieces(word) or [word]) for word in plain.split())
    return " OR ".join(f'"{form}"' for form in dict.fromkeys((" ".join(plain.split()), apart)))


def stems(texts: Sequence[str]) -> list[tuple[str, ...]]:
    """The words of each text as the index of the record has them: `Invoices` is `invoic`."""
    with contextlib.closing(sqlite3.connect(":memory:")) as conn:
        conn.execute(f"CREATE VIRTUAL TABLE said USING fts5(body, {TOKENS})")
        conn.execute("CREATE VIRTUAL TABLE stems USING fts5vocab(said, instance)")
        conn.executemany(
            "INSERT INTO said(rowid, body) VALUES (?,?)",
            ((at, _composed(text)) for at, text in enumerate(texts)),
        )
        found: list[list[str]] = [[] for _ in texts]
        for at, term in conn.execute('SELECT doc, term FROM stems ORDER BY doc, "offset"'):
            found[at].append(term)
    return [tuple(one) for one in found]


def places(name: tuple[str, ...], text: tuple[str, ...]) -> list[range]:
    """Where a name stands in a text, both as `stems` gives them."""
    size = len(name)
    return [
        range(at, at + size)
        for at in range(len(text) - size + 1)
        if size and text[at : at + size] == name
    ]


def _composed(text: str) -> str:
    return unicodedata.normalize("NFC", text)
