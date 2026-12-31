"""Memories that break the contract, each in its own way. The tests load them as somebody's file."""

from __future__ import annotations

import itertools
import math
import sqlite3
import tempfile
import threading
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


class Waits(Good):
    """It has taken the texts, and comes back from `add` only when it is told to."""

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        super().__init__(folder, options)
        self.at = Path(options["at"])

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        super().add(owner, texts)
        with (self.at / "given").open("a", encoding="utf-8") as file:
            file.writelines(f"{one.id}\n" for one in texts)
        until = time.monotonic() + 20
        while not (self.at / "go on").exists() and time.monotonic() < until:
            time.sleep(0.02)


class TellsQuestions(Good):
    def add(self, owner: str, texts: Sequence[Text]) -> None:
        super().add(owner, texts)
        self._tell("text", [one.text for one in texts])

    def search(self, owner: str, question: Question) -> Answer:
        self._tell("question", [question.text, *(one.name for one in question.names)])
        return super().search(owner, question)

    def _tell(self, kind: str, said: list[str]) -> None:
        with Path(self.options["to"]).open("a", encoding="utf-8") as file:
            file.writelines(f"{kind}: {one}\n" for one in said)


class TellsQuestionsAndNames(TellsQuestions):
    uses_names = True


class RaisesWithTexts(Good):
    def add(self, owner: str, texts: Sequence[Text]) -> None:
        try:
            raise KeyError(texts[0].text)
        except KeyError as error:
            raise ValueError(f"cannot take in {texts[0].text}") from error


class RaisesOurs(Good):
    """It uses the error of TheWorker for its own words."""

    def search(self, owner: str, question: Question) -> Answer:
        from theworker_harness.memory.load import NotAnswered

        raise NotAnswered(f"cannot find in {self.texts}")


class Closes(Good):
    """What it has open stands in a circle, so that only `close` lets go of it at once."""

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        super().__init__(folder, options)
        self.me = self
        self.thread = threading.get_ident()
        self.file = (folder / "open.txt").open("w", encoding="utf-8")

    def close(self) -> None:
        self.file.close()
        same = self.thread == threading.get_ident()
        Path(self.options["to"]).write_text(f"closed, same thread: {same}", "utf-8")
        if self.options.get("fails"):
            raise ValueError("the heron")


class ClosesNothing(Good):
    """It has no `close`, and what it has open stands in a circle."""

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        super().__init__(folder, options)
        self.me = self
        self.db = sqlite3.connect(folder / "open.db")
        self.db.execute("CREATE TABLE IF NOT EXISTS x(y)")


class NewEachTime(Good):
    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        super().__init__(folder, options)
        self.version = str(time.time_ns())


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


class SlowWithTexts(Good):
    """As many stores do: it opens its files only while it writes, and makes a folder that is not
    there. It writes when it is told to."""

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        super().__init__(folder, options)
        self.folder, self.at = folder / "data", Path(options["at"])

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        super().add(owner, texts)
        (self.at / "began").touch()
        self._wait()
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{texts[0].id}.txt").write_text("\n".join(t.text for t in texts), "utf-8")

    def _wait(self) -> None:
        until = time.monotonic() + 30
        while not (self.at / "go on").exists() and time.monotonic() < until:
            time.sleep(0.02)


class WritesAtTheEnd(SlowWithTexts):
    """It keeps the texts, and writes them only when it is closed."""

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        Good.add(self, owner, texts)

    def close(self) -> None:
        self._wait()
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "all.txt").write_text(str(self.texts), "utf-8")


class SlowSearch(Good):
    def search(self, owner: str, question: Question) -> Answer:
        (Path(self.options["at"]) / "asked").touch()
        time.sleep(1.5)
        return super().search(owner, question)


class TimesOut(Good):
    def add(self, owner: str, texts: Sequence[Text]) -> None:
        raise TimeoutError("the service is slow")


class WritesLater(Good):
    """Each call that gives it texts takes three seconds, and writes into a folder that it makes."""

    def __init__(self, folder: Path, options: dict[str, Any]) -> None:
        super().__init__(folder, options)
        self.folder = folder

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        time.sleep(3)
        (self.folder / "data").mkdir(parents=True, exist_ok=True)
        (self.folder / "data" / "all.txt").write_text(texts[0].text, "utf-8")
        (Path(tempfile.gettempdir()) / "wrote").touch()
