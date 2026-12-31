"""A whole memory for TheWorker in one file. It compares pieces of words, three letters each, so it
also finds `biling` when the text says `billing`. It reads every text for each question, which is
fine for some thousands of them.

    worker memory check docs/example_memory.py:Pieces
    worker memory use docs/example_memory.py:Pieces
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from theworker_harness.memory.port import Answer, Match, Question, Text


class Pieces:
    name = "pieces"
    version = "1"  # with another one the person is asked again, and all texts are given to it anew
    sends_out = ""  # nobody else gets the texts
    uses_names = False  # TheWorker asks again for each other name that a person stored

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        self.least = float(options.get("least", 0.3))  # of the pieces of the question
        self.db = sqlite3.connect(folder / "texts.db", isolation_level=None)
        self.db.execute("PRAGMA secure_delete=ON")  # what is deleted is overwritten
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS texts"
            " (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, text TEXT NOT NULL)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS texts_of ON texts(owner)")

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        rows = [(one.id, owner, one.text) for one in texts]
        self.db.executemany("INSERT OR REPLACE INTO texts VALUES (?,?,?)", rows)

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        rows = [(owner, one) for one in ids]
        self.db.executemany("DELETE FROM texts WHERE owner = ? AND id = ?", rows)

    def forget(self, owner: str) -> None:
        self.db.execute("DELETE FROM texts WHERE owner = ?", (owner,))

    def held(self, owner: str, ids: Sequence[int]) -> set[int]:
        rows = self.db.execute("SELECT id FROM texts WHERE owner = ?", (owner,))
        return {one for (one,) in rows} & set(ids)

    def search(self, owner: str, question: Question) -> Answer:
        asked = pieces(question.text)
        found = []
        for one, text in self.db.execute("SELECT id, text FROM texts WHERE owner = ?", (owner,)):
            share = len(asked & pieces(text)) / max(1, len(asked))
            if share and share >= self.least:
                found.append(Match(one, share))
        may_read = question.may_read([match.id for match in found])
        found = [match for match in found if match.id in may_read]
        found.sort(key=lambda match: (match.relevance, match.id), reverse=True)
        return Answer(found[: question.limit])

    def close(self) -> None:
        self.db.close()


def pieces(text: str) -> set[str]:
    words = "".join(c if c.isalnum() else " " for c in text.casefold()).split()
    return {f" {word} "[at : at + 3] for word in words for at in range(len(word))}
