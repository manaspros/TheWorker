"""Other names for a thing, so that a search by words finds what was said under another one."""

from __future__ import annotations

import contextlib
import sqlite3
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from .search import TOKENS, pieces, words

MOST_GIVEN = 5  # other names in one question
MAX_CHARS = 60


@dataclass(frozen=True)
class Other:
    name: str
    stands_for: frozenset[str] | None = None  # words of the question. None: nobody said which


def one_line(name: str) -> str:
    return " ".join(name.split())[:MAX_CHARS].strip()


def given(question: str, names: Sequence[str]) -> tuple[list[Other], int]:
    """The other names that the asker gave, without those that say nothing or stand in the question
    already. Also how many were too many."""
    names = [name for name in dict.fromkeys(map(one_line, names)) if words(name)]
    if not names:
        return [], 0
    asked, *others = stems([question, *names])
    kept = {
        stem: Other(name)
        for name, stem in zip(reversed(names), reversed(others), strict=True)
        if stem and not places(stem, asked)
    }
    found = list(kept.values())[::-1]
    return found[:MOST_GIVEN], len(found[MOST_GIVEN:])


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
