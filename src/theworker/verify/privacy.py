"""Search for private values as a curious reader would: in both scripts and many spellings.

The values come from the papers themselves, every line of them. Nothing is left out because the
product calls it public.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from hashlib import sha256
from urllib.parse import unquote

from theworker.demo.people import PEOPLE, Person

_DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")
_MONTHS = (
    ("January", "Jan", "जनवरी"), ("February", "Feb", "फ़रवरी"), ("March", "Mar", "मार्च"),
    ("April", "Apr", "अप्रैल"), ("May", "May", "मई"), ("June", "Jun", "जून"),
    ("July", "Jul", "जुलाई"), ("August", "Aug", "अगस्त"), ("September", "Sep", "सितंबर"),
    ("October", "Oct", "अक्टूबर"), ("November", "Nov", "नवंबर"), ("December", "Dec", "दिसंबर"),
)  # fmt: skip
_ISO = re.compile(r"\d{4}-\d\d-\d\d")
_EMPLOYER = re.compile(r"EMP-[A-Z]+")
# Words that say what kind of paper it is, or answer yes or no. They identify nobody.
_NOT_A_VALUE = {"Paper", "Fee concession claimed"}


@dataclass(frozen=True)
class Secret:
    """One private value of one person, and every spelling to look for."""

    owner: str
    label: str
    value: str
    spellings: tuple[str, ...]


@dataclass(frozen=True)
class Leak:
    owner: str
    label: str
    where: str

    def __str__(self) -> str:
        # The value itself stays out of the evidence.
        return f"{self.owner}'s {self.label} in {self.where}"


def date_spellings(day: date) -> set[str]:
    d, m, y = day.day, day.month, day.year
    long, short, hindi = _MONTHS[m - 1]
    found = {f"{y}-{m:02}-{d:02}", f"{y}/{m:02}/{d:02}", f"{y}{m:02}{d:02}", f"{y}.{m:02}.{d:02}"}
    for sep in "/-. ":
        found |= {f"{d:02}{sep}{m:02}{sep}{y}", f"{d}{sep}{m}{sep}{y}"}
        found |= {f"{m:02}{sep}{d:02}{sep}{y}", f"{d:02}{sep}{m:02}{sep}{y % 100:02}"}
    for name in (long, short):
        found |= {f"{d} {name} {y}", f"{d:02} {name} {y}", f"{name} {d}, {y}", f"{name} {d} {y}"}
        found |= {f"{d:02}-{name}-{y}", f"{d}-{name}-{y}"}
    found.add(f"{d} {hindi} {y}")
    return found | {s.translate(_DEVANAGARI_DIGITS) for s in found}


def number_spellings(number: int) -> set[str]:
    plain = str(number)
    head, tail = plain[:-3], plain[-3:]
    pairs: list[str] = []
    while head:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    grouped = {sep.join([*pairs, tail]) for sep in (",", " ", "\u00a0")}
    found = {plain, f"{number:,}", f"{number:_}", *grouped}
    return found | {s.translate(_DEVANAGARI_DIGITS) for s in found}


def name_spellings(latin: str, hindi: str) -> set[str]:
    found: set[str] = set()
    for name in (latin, hindi):
        words = name.split()
        for order in (words, words[::-1]):
            found |= {sep.join(order) for sep in (" ", "", "_", "-", ".", "  ", ", ")}
    first, last = latin.split()[0], latin.split()[-1]
    return found | {f"{first[0]}. {last}", f"{first[0]} {last}"}


def secrets_of(person: Person) -> list[Secret]:
    found: dict[tuple[str, str], Secret] = {}

    def add(label: str, value: str, spellings: Iterable[str]) -> None:
        shown = tuple(sorted({unicodedata.normalize("NFC", s) for s in spellings}))
        found[label, value] = Secret(person.citizen, label, value, shown)

    add("name", person.name, name_spellings(person.name, person.name_hi))
    for paper in person.papers:
        for label, value in paper.lines:
            if label in _NOT_A_VALUE:
                continue
            for day in _ISO.findall(value):
                add(f"{label} (date)", day, date_spellings(date.fromisoformat(day)))
            for code in _EMPLOYER.findall(value):
                add("employer", code, {code, code.removeprefix("EMP-")})
            if value.isdigit():
                add(label, value, number_spellings(int(value)))
            elif value not in (person.name, person.name_hi) and not _ISO.search(value):
                add(label, value, {value})
        digest = sha256(person.path(paper).read_bytes()).hexdigest()
        add(f"fingerprint of {paper.filename}", digest, {digest})
    return list(found.values())


def given_names(person: Person) -> list[Secret]:
    """A first name alone. Only searched where nobody should be named at all."""
    spellings = tuple({person.name.split()[0], person.name.split()[-1], *person.name_hi.split()})
    return [Secret(person.citizen, "part of the name", person.name, spellings)]


def all_secrets() -> dict[str, list[Secret]]:
    return {who: secrets_of(p) for who, p in PEOPLE.items()}


@lru_cache(maxsize=4096)
def _pattern(spellings: tuple[str, ...]) -> re.Pattern[str]:
    """Whole values only: not a slice of a longer number, a hash or a longer word."""
    longest_first = sorted(spellings, key=len, reverse=True)
    body = "|".join(re.escape(s) for s in longest_first)
    return re.compile(rf"(?<![0-9A-Za-z\u0900-\u097f])(?:{body})(?![0-9A-Za-z\u0900-\u097f])", re.I)


@lru_cache(maxsize=4096)
def _folded(spellings: tuple[str, ...]) -> tuple[str, ...]:
    """For a plain substring look, which is far quicker than the pattern."""
    return tuple({s.casefold() for s in spellings})


_ESCAPED = re.compile(r"\\u([0-9a-fA-F]{4})")


def readings(text: str) -> str:
    """The text, and the same text with JSON and URL escapes undone."""
    plain = _ESCAPED.sub(lambda m: chr(int(m[1], 16)), text)
    seen = [text, plain] if plain != text else [text]
    if "%" in plain and (undone := unquote(plain)) != plain:
        seen.append(undone)
    return unicodedata.normalize("NFC", "\n".join(seen))


def search(text: str, secrets: Iterable[Secret], where: str) -> list[Leak]:
    shown = readings(text)
    folded = shown.casefold()
    likely = [s for s in secrets if any(x in folded for x in _folded(s.spellings))]
    return [Leak(s.owner, s.label, where) for s in likely if _pattern(s.spellings).search(shown)]


def foreign(all_: Mapping[str, list[Secret]], reader: str) -> list[Secret]:
    """What `reader` must not hold: everyone else's values, except those on the reader's own
    papers too, such as an exam code that three people share."""
    own = {s.value for s in all_.get(reader, [])}
    return [s for who, found in all_.items() if who != reader for s in found if s.value not in own]
