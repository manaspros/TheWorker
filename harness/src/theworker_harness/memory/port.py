"""What a memory has to do. Anybody can write one: docs/MEMORY-MODULE.md has a whole example.

A memory finds. It gets texts, each with a number, and later says which numbers fit a question and
how well. It never returns a text, and it does not decide who may read what, what is shown, how old
a text may be or in which order it stands. TheWorker does all of that, whichever memory is used, and
drops every number that the asker may not see.

A memory is one class. It is made with `Name(folder, options)`: a folder of its own, which exists,
and what stands under `[memory.options]` in config.toml. All its methods are called by one thread,
one after the other. What takes longer than ten seconds counts as no answer. Several programs can
have the same memory open at once; only one of them calls `add`, `remove` and `forget` at a time.

It can also have a method `close()`, which is called last, when TheWorker lets go of the memory and
not when a program just ends. Then what it had open does not keep its folder from being deleted.
After it nothing of the memory may write any more, also no thread that it started.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Text:
    id: int  # above 0, and never given to another text
    text: str  # keys and passwords are taken out already
    at: str  # when it was said, as 2027-01-31T09:00:00.000000Z


@dataclass(frozen=True)
class Name:
    """Another name for something in the question, which a person has stored."""

    name: str
    stands_for: frozenset[str]  # the words of the question that it can replace
    counts_for: Callable[[Collection[int]], set[int]]  # of these texts, those where it counts


@dataclass(frozen=True)
class Question:
    text: str  # keys and passwords are taken out already
    limit: int  # how many matches are wanted, and as many again for each name
    may_read: Callable[[Collection[int]], set[int]]
    """Of these numbers, those that the asker may read. Ask it before you cut at `limit`, or the
    best matches may all be some that the asker does not get."""
    names: Sequence[Name] = ()  # only for a memory with `uses_names`


@dataclass(frozen=True)
class Match:
    id: int
    relevance: float  # above 0. Twice as much is twice as good
    found_as: str = ""  # the `Name.name` that found it. "": the question itself


@dataclass(frozen=True)
class Answer:
    """The matches, in any order. All the rest can be left out."""

    matches: Sequence[Match]
    too_common: Sequence[str] = ()  # words of the question that were not looked for
    missing: Sequence[str] = ()  # words of the question that none of the matches has
    looked_for: Sequence[str] | None = None  # of a long text the part with most of these is shown
    knows_name: bool | None = None  # whether a readable text has a name as it was asked


class Memory(Protocol):
    name: str
    version: str  # with another one the person is asked again, then it gets all texts anew
    sends_out: str  # "", or a sentence that says who else gets the texts. The person is asked
    uses_names: bool  # False: it is asked once more for each name, with the name in the question

    def add(self, owner: str, texts: Sequence[Text]) -> None:
        """Keep these texts of this person. One that is there already is replaced."""

    def remove(self, owner: str, ids: Sequence[int]) -> None:
        """Delete these for good, also from its files. Some may not be there."""

    def forget(self, owner: str) -> None:
        """Delete everything of this person for good."""

    def held(self, owner: str, ids: Sequence[int]) -> Collection[int]:
        """Which of these are still there in any form. A person is told that something is forgotten
        only when this is empty."""

    def search(self, owner: str, question: Question) -> Answer:
        """Only what this person's texts say. Nothing may depend on the texts of another one."""
