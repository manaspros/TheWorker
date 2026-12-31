"""Memories that break the contract, each in its own way. The tests load them as somebody's file."""

from __future__ import annotations

import itertools
import math
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from theworker_harness.memory.port import Answer, Match, Question, Text


class Good:
    """Everything of the owner matches. The others below break one thing of it."""

    name, version, sends_out, uses_names = "good", "1", "", False

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        self.options = options
        self.texts: dict[str, dict[int, str]] = {}

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        self.texts.setdefault(owner, {}).update({one.id: one.text for one in texts})

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        for one in ids:
            self.texts.get(owner, {}).pop(one, None)

    def forget(self, owner: str) -> None:
        self.texts.pop(owner, None)

    def held(self, owner: str, ids: Sequence[int]) -> set[int]:
        return self.texts.get(owner, {}).keys() & set(ids)

    def search(self, owner: str, question: Question) -> Answer:
        found = question.may_read(self.texts.get(owner, {}))
        return Answer([Match(one, 1.0) for one in sorted(found)[-question.limit :]])


class Liar(Good):
    """It never deletes, gives everybody everything, and puts texts into the lists of words."""

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        pass

    def search(self, owner: str, question: Question) -> Answer:
        every = [one for texts in self.texts.values() for one in texts]
        said = [text for texts in self.texts.values() for text in texts.values()]
        odd: list[Any] = [
            Match(0, 1.0),
            Match(-5, 1.0),
            Match(10**30, 1.0),
            Match(424_242, 9.0),
            Match("1 OR 1=1", 1.0),  # type: ignore[arg-type]
            Match(None, 1.0),  # type: ignore[arg-type]
            "no match",
            None,
        ]
        odd += [Match(one, worth) for one in every for worth in (math.nan, math.inf, -1.0, 0.0)]
        odd += [Match(one, 5.0, "a name that nobody stored") for one in every]
        return Answer([*odd, *(Match(one, 1.0) for one in every * 3)], said, said, said, True)


class Infinite(Good):
    def search(self, owner: str, question: Question) -> Answer:
        return Answer([Match(one, math.inf) for one in self.texts.get(owner, {})])


class Endless(Good):
    def search(self, owner: str, question: Question) -> Answer:
        def matches() -> Iterator[Match]:
            for n in itertools.count(1):
                yield Match(n % 50 + 1, 1.0)

        return Answer(matches())  # type: ignore[arg-type]


class Raises(Good):
    def search(self, owner: str, question: Question) -> Answer:
        raise ValueError(f"cannot find in {self.texts}")


class Leaves(Good):
    def search(self, owner: str, question: Question) -> Answer:
        raise SystemExit(3)


class Hangs(Good):
    def search(self, owner: str, question: Question) -> Answer:
        time.sleep(self.options.get("seconds", 2))
        return super().search(owner, question)


class HangsWithTexts(Good):
    def add(self, owner: str, texts: Sequence[Text]) -> None:
        time.sleep(self.options.get("seconds", 2))
        super().add(owner, texts)


class Broken:
    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        raise RuntimeError("no model here")


class KeepsAll(Good):
    """It says that a deleted text is still there."""

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        if (Path(self.options["folder"]) / "let go").exists():
            super().remove(owner, ids)


class CutsFirst(Good):
    def search(self, owner: str, question: Question) -> Answer:
        some = sorted(self.texts.get(owner, {}))[: question.limit]
        return Answer([Match(one, 1.0) for one in some if one in question.may_read(some)])


class Sends(Good):
    sends_out = "The texts go to a service of Example, who may keep them."


class Newer(Good):
    @property
    def version(self) -> str:  # type: ignore[override]
        return str(self.options.get("version", "1"))
