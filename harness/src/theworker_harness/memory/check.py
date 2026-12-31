"""The contract of a memory, as checks that run against any of them: `worker memory check`.

Every text here is made up. A memory that sends texts away sends only these. A passed check says
that the memory did this once, and not that it finds well.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from .load import Guarded, Hangs, maker, plain
from .port import Answer, Memory, Name, Question, Text

ONE, TWO = "person-one", "person-two"
_AT = "2027-01-{:02}T09:00:00.000000Z"
_SECRET = "Zqxkplanted"  # noqa: S105 - a word that stands in no other file
_ODD = ("", " ", '"', "* OR NEAR(", "a" * 20_000, "पंक्ति 🙂 e\u0301", "nul \0 inside", "' ; -- \\")


@dataclass(frozen=True)
class Point:
    what: str
    passed: bool
    why: str = ""  # it did not pass


class _Wrong(Exception):
    pass


def _must(holds: bool, why: str) -> None:
    if not holds:
        raise _Wrong(why)


def texts(*said: str, first: int = 1) -> list[Text]:
    return [Text(first + at, text, _AT.format(1 + at % 28)) for at, text in enumerate(said)]


@dataclass
class _Try:
    """New, empty memories for one point, each in a folder of its own."""

    use: str
    root: Path
    options: dict[str, Any]

    @contextmanager
    def memory(self, name: str = "a") -> Iterator[Callable[..., Any]]:
        """What asks it. With the same name later, it is started again over what it has kept."""
        folder = self.root / name
        folder.mkdir(parents=True, exist_ok=True)
        guarded = Guarded(self.use, maker(self.use, folder, self.options))
        try:
            guarded.said()
            yield guarded.call
        finally:
            guarded.end(2)


def _ask(
    call: Callable[..., Any],
    owner: str,
    text: str,
    limit: int = 50,
    may_read: Callable[[Collection[int]], set[int]] = set,
    names: Sequence[Name] = (),
) -> dict[int, float]:
    question = Question(text, limit, may_read, names)

    def search(memory: Memory) -> Answer:
        answer = memory.search(owner, question)
        for one in answer.matches:
            worth = float(one.relevance)
            _must(0 < worth < math.inf, f"a relevance is {worth}, and not a number above 0")
        return plain(answer)

    found: Answer = call(search)
    _must(len(found.matches) <= limit * (1 + len(names)), f"more than {limit} matches")
    numbers = [one.id for one in found.matches if not one.found_as]
    _must(len(numbers) == len(set(numbers)), "one text is there twice")
    return {one.id: one.relevance for one in found.matches}


def _value(name: str, memory: Memory) -> object:
    return getattr(memory, name, None)


def _only(one: int, ids: Collection[int]) -> set[int]:
    return {one} & set(ids)


def _held(call: Callable[..., Any], owner: str, *ids: int) -> set[int]:
    found: set[int] = call(lambda memory: set(memory.held(owner, list(ids))))
    return found


def _nowhere(root: Path) -> None:
    for path in root.rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            for coding in ("utf-8", "utf-16-le"):
                _must(
                    _SECRET.encode(coding) not in raw and _SECRET.lower().encode(coding) not in raw,
                    f"a word of it still stands in the file {path.name}",
                )


# --- The points -----------------------------------------------------------------------------------


def _says_what_it_is(new: _Try) -> None:
    """It says its name, its version, and who else gets the texts."""
    with new.memory() as call:
        for name in ("name", "version", "sends_out"):
            value = call(partial(_value, name))
            _must(isinstance(value, str), f"`{name}` has to be a text")
            _must(bool(value) or name == "sends_out", f"`{name}` is empty")


def _finds(new: _Try) -> None:
    """A text is found by its own words, before others, with a relevance above 0."""
    with new.memory() as call:
        said = "the billing port is 4117"
        call(lambda m: m.add(ONE, texts("herons sleep at noon", said, "paint the shed green")))
        found = _ask(call, ONE, said)
        _must(2 in found, "it was not found")
        _must(set(found) <= {1, 2, 3}, "a number came back that was never given")
        _must(found[2] == max(found.values()), "another text was more relevant")
        _must(_held(call, ONE, 1, 2, 3, 4) == {1, 2, 3}, "`held` does not say what is there")


def _empty(new: _Try) -> None:
    """Without any text it finds nothing and does not fail."""
    with new.memory() as call:
        _must(not _ask(call, ONE, "heron"), "it found something")
        _must(not _held(call, ONE, 1), "`held` says that something is there")
        call(lambda m: m.remove(ONE, [1]))
        call(lambda m: m.forget(ONE))


def _apart(new: _Try) -> None:
    """What one person's texts say is not found by another one, and changes nothing for them."""
    with new.memory() as call:
        call(lambda m: m.add(ONE, texts("the heron sleeps", "the port of the heron is 7")))
        before = _ask(call, ONE, "heron port")
        more = [f"heron port {n}" for n in range(30)]
        call(lambda m: m.add(TWO, texts(*more, first=100)))
        after = _ask(call, ONE, "heron port")
        _must(set(after) <= {1, 2}, "it found a text of another person")
        same = before.keys() == after.keys() and all(
            math.isclose(before[one], after[one], rel_tol=1e-6) for one in before
        )
        _must(same, "the texts of another person changed the answer")
        _must(not _held(call, ONE, 100), "`held` names a text of another person")


def _asks_who_may_read(new: _Try) -> None:
    """It asks who may read before it cuts at the limit."""
    with new.memory() as call:
        call(lambda m: m.add(ONE, texts(*(f"the heron sleeps, day {n}" for n in range(60)))))
        for only in (1, 60):
            found = _ask(call, ONE, "heron sleeps", 5, partial(_only, only))
            _must(only in found, "the only text that may be read was not found")


def _again(new: _Try) -> None:
    """A text that is given again takes the place of the first."""
    with new.memory() as call:
        call(lambda m: m.add(ONE, texts("herons sleep at noon", "paint the shed")))
        call(lambda m: m.add(ONE, texts("the billing port is 4117")))
        found = _ask(call, ONE, "the billing port is 4117")
        _must(1 in found and found[1] == max(found.values()), "the new text was not found")
        call(lambda m: m.remove(ONE, [1]))
        _must(_held(call, ONE, 1, 2) == {2}, "after `remove` one of the two is still there")


def _removes(new: _Try) -> None:
    """A deleted text is not found, `held` says so, and its words are gone from the files."""
    with new.memory() as call:
        rest = [f"the port number {n} is open" for n in range(20)]
        call(lambda m: m.add(ONE, texts(f"the heron {_SECRET} sleeps", *rest)))
        _must(1 in _ask(call, ONE, f"heron {_SECRET}"), "it was not found before")
        call(lambda m: m.remove(ONE, [1, 999]))
        _must(_held(call, ONE, 1, 2) == {2}, "`held` still names it, or lost another one")
        _must(1 not in _ask(call, ONE, f"heron {_SECRET}"), "it is still found")
    _nowhere(new.root)


def _forgets(new: _Try) -> None:
    """Of a person who is forgotten nothing is left. Others keep all of theirs."""
    with new.memory() as call:
        call(lambda m: m.add(ONE, texts(f"the heron {_SECRET} sleeps", "it wakes at noon")))
        call(lambda m: m.add(TWO, texts("the heron sleeps", first=10)))
        call(lambda m: m.forget(ONE))
        _must(not _held(call, ONE, 1, 2), "`held` still names some of theirs")
        _must(not _ask(call, ONE, "heron sleeps"), "their texts are still found")
        _must(10 in _ask(call, TWO, "heron sleeps"), "another person lost a text")
    _nowhere(new.root)


def _starts_again(new: _Try) -> None:
    """After a new start it still has everything."""
    with new.memory() as call:
        call(lambda m: m.add(ONE, texts("the heron sleeps", "paint the shed")))
        call(lambda m: m.remove(ONE, [2]))
    with new.memory() as call:
        _must(_held(call, ONE, 1, 2) == {1}, "`held` says something else than before")
        _must(1 in _ask(call, ONE, "the heron sleeps"), "a text was lost")


def _odd(new: _Try) -> None:
    """Empty, very long and odd texts and questions do not break it."""
    with new.memory() as call:
        call(lambda m: m.add(ONE, texts(*_ODD, "the heron sleeps")))
        for text in _ODD:
            _ask(call, ONE, text)
        _must(len(_ODD) + 1 in _ask(call, ONE, "the heron sleeps"), "a plain text was lost")


def _names(new: _Try) -> None:
    """If it says that it uses other names, it finds by them and says by which."""
    with new.memory() as call:
        if not call(lambda memory: bool(getattr(memory, "uses_names", False))):
            return
        call(lambda m: m.add(ONE, texts("the port of billing is 4117", "paint the shed")))
        name = Name("billing", frozenset({"invoices"}), set)
        question = Question("port of invoices", 50, set, (name,))
        found = call(lambda memory: plain(memory.search(ONE, question)))
        by = {(one.id, one.found_as) for one in found.matches}
        _must((1, "billing") in by, "the text with the other name was not found as that")


POINTS: tuple[Callable[[_Try], None], ...] = (
    _says_what_it_is,
    _finds,
    _empty,
    _apart,
    _asks_who_may_read,
    _again,
    _removes,
    _forgets,
    _starts_again,
    _odd,
    _names,
)


def run(use: str, folder: Path, options: dict[str, Any] | None = None) -> list[Point]:
    """Every point in a new folder below this one. After one that hangs the rest is not looked at,
    as each of them would leave another thread behind."""
    found: list[Point] = []
    for number, point in enumerate(POINTS):
        what = " ".join((point.__doc__ or "").split())
        try:
            point(_Try(use, folder / str(number), options or {}))
        except Exception as error:
            cause = getattr(error, "failed", None)
            why = str(cause if isinstance(cause, _Wrong) else error)
            if cause is not None and not isinstance(cause, _Wrong):
                why = f"{type(cause).__name__}: {cause}"
            found.append(Point(what, False, why))
            if isinstance(error, Hangs):
                break
            continue
        found.append(Point(what, True))
    return found
