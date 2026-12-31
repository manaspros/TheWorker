"""After a forget: search what TheWorker keeps for what should be gone.

It looks for the ids and for a few sentences of the deleted texts, in every table, in the index of
the record, and in every file under the home folder, in the forms in which they are written there:
plain, in JSON with escapes, as UTF-16, or packed by git. Finding nothing means only that these
searches found nothing. Encrypted values are not read; they were deleted by their ids.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
import zlib
from collections.abc import Iterable, Iterator
from pathlib import Path

from ..home import Home

_PHRASES = 60
_WORDS = 7
SHORTEST = 16  # characters. A shorter text says too little to search for
_LARGEST = 64 * 2**20  # bytes of a file that are read
_SHOWN = 10
_ESCAPE = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")
_ID = re.compile(r"[A-Za-z0-9_-]{8,}")
_PACKED = re.compile(r"[0-9a-f]{38}")  # an object of git
_SKIPPED = ("packages",)  # programs from npm and PyPI


def phrases(texts: Iterable[str]) -> list[str]:
    """One piece from the middle of a text, for the longest texts: the most likely to be unique."""
    found = []
    for text in sorted(set(texts), key=len, reverse=True):
        # A piece must stand in one line, as it is searched for as it is written.
        line = max(text.splitlines(), key=len, default="").strip()
        words = line.split(" ")
        start = max(0, (len(words) - _WORDS) // 2)
        piece = " ".join(words[start : start + _WORDS]).strip()
        if len(piece) >= SHORTEST:
            found.append(piece)
    return list(dict.fromkeys(found))[:_PHRASES]


def look(home: Home, ids: set[str], words: list[str]) -> list[str]:
    """Where something is still found, as sentences."""
    needles = Needles(ids, words)
    places: dict[str, str] = {}
    for place, text in _database(home.db.read()):
        if place not in places and (hit := needles.found(text)):
            places[place] = hit
    for place, hit in _index(home.db.read(), words):
        places.setdefault(place, hit)
    for place, raw in _files(home.path):
        if place not in places and (hit := needles.in_bytes(raw)):
            places[place] = hit
    said = [f"{place}: {hit!r}" for place, hit in places.items()]
    said += [
        f"{path.name}: a link to another place, so nobody looked there"
        for path in sorted(home.path.iterdir())
        if path.is_junction() or path.is_symlink()
    ]
    more = len(said) - _SHOWN
    return said[:_SHOWN] + ([f"and in {more} more places"] if more > 0 else [])


class Needles:
    def __init__(self, ids: set[str], words: list[str]) -> None:
        self._ids = {i for i in ids if len(i) >= 8}
        forms = {form(w) for w in words for form in (str, _composed, _taken_apart)}
        self._words = sorted(f for f in forms if f)

    def found(self, text: str) -> str | None:
        hit = self._plain(text)
        if hit is None and "\\" in text:
            hit = self._plain(_unescaped(text))
        return hit

    def in_bytes(self, raw: bytes) -> str | None:
        hit = self.found(raw.decode("utf-8", "replace"))
        if hit is None and b"\0" in raw:  # it may begin at an odd place
            wide = (raw[at:].decode("utf-16-le", "replace") for at in (0, 1))
            hit = next((found for text in wide if (found := self._plain(text))), None)
        return hit

    def _plain(self, text: str) -> str | None:
        for one in _ID.findall(text):
            if one in self._ids:
                return str(one)
        return next((w for w in self._words if w in text), None)


def _composed(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _taken_apart(text: str) -> str:
    return unicodedata.normalize("NFD", text)


def _unescaped(text: str) -> str:
    """JSON writes `é` as `\\u00e9`, and JSON inside JSON doubles the backslash."""
    text = re.sub(r"\\+u(?=[0-9a-fA-F]{4})", r"\\u", text)

    def plain(match: re.Match[str]) -> str:
        return str(json.loads(f'"{match[0]}"'))

    return _ESCAPE.sub(plain, text).replace('\\"', '"').replace("\\\\", "\\")


def _tables(conn: sqlite3.Connection) -> list[str]:
    query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'"
    return [r[0] for r in conn.execute(query)]


def _database(conn: sqlite3.Connection) -> Iterator[tuple[str, str]]:
    inside = re.compile(r"words_[0-9a-f]+(_data|_idx|_docsize|_config)?")  # searched by `_index`
    for table in _tables(conn):
        if inside.fullmatch(table):
            continue
        for row in conn.execute(f"SELECT * FROM {table}"):  # noqa: S608
            for value in row:
                if isinstance(value, str):
                    yield f"the table {table}", value


def _index(conn: sqlite3.Connection, words: list[str]) -> Iterator[tuple[str, str]]:
    for table in _tables(conn):
        if not re.fullmatch(r"words_[0-9a-f]+", table):
            continue
        for phrase in words:
            asked = '"' + _composed(phrase).replace('"', '""') + '"'
            query = f"SELECT 1 FROM {table} WHERE {table} MATCH ? LIMIT 1"  # noqa: S608
            try:
                found = conn.execute(query, (asked,)).fetchone()
            except sqlite3.OperationalError:
                if table in _tables(conn):
                    raise
                break  # another memory is used since just now, and the whole index went
            if found:
                yield "the index of the record", phrase


def _files(home: Path) -> Iterator[tuple[str, bytes]]:
    """Every file under the home folder but the database and its old copies. Links are not
    followed."""
    for folder, names, files in os.walk(home):
        names[:] = [n for n in names if not Path(folder, n).is_junction() and n not in _SKIPPED]
        for name in files:
            path = Path(folder, name)
            if name.startswith("worker.db") or path.is_symlink():
                continue
            try:
                with path.open("rb") as file:
                    raw = file.read(_LARGEST)
                if _PACKED.fullmatch(name):
                    raw = zlib.decompress(raw)
            except (OSError, zlib.error):
                continue  # a lock that is held, or no object of git after all
            yield str(path.relative_to(home)), str(path.name).encode() + b"\n" + raw
