"""The places that skills come from: indexes that the person added, kept as a setting.

A place is a folder, a git repository or an https address with one publisher, whose key is pinned
when the person trusts it (`sign.check_pin`). A place of the person's own is one they may publish
to. Nothing read from a place is trusted before its signature: it is another person's text.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass

import httpx

from ..home import Home
from ..store.db import canonical
from . import index, registry, sign
from .package import SkillError, valid_name

_SETTING = "skills.places"
shown_address = index.shown_address
MOST = 20


@dataclass(frozen=True)
class Place:
    publisher: str  # its name: one index has one publisher
    location: str
    mine: bool  # the person's own, which they may publish to


@dataclass(frozen=True)
class Offer:
    place: Place
    name: str
    version: str
    description: str
    digest: str
    here: bool  # these bytes are stored already


def all_(home: Home) -> list[Place]:
    return [Place(**p) for p in json.loads(home.setting(_SETTING) or "[]")]


class NoPlace(SkillError):
    """Nothing is known by this name or address."""


def ident(place: Place) -> str:
    """Its own id: two places can have one publisher name, and an address can hold a token."""
    return hashlib.sha256(place.location.encode()).hexdigest()[:12]


def find(home: Home, name: str) -> Place:
    """By its id, its address, or a publisher name that only one place has."""
    found = all_(home)
    for place in found:
        if name in (ident(place), place.location):
            return place
    named = [p for p in found if p.publisher == name]
    if len(named) > 1:
        ids = ", ".join(ident(p) for p in named)
        raise SkillError(f"There are two places of {name!r}. Give the id of one: {ids}.")
    if named:
        return named[0]
    raise NoPlace(f"There is no place {index.shown_address(name)!r}. Add it first.")


def add(
    home: Home,
    location: str,
    *,
    trust: str | None = None,
    own: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Place:
    """Another's index: `trust` is their key mark the first time. Your own: `own` is the name you
    publish as, and the place may still be empty."""
    registry.need_person()
    location = location.strip()
    index._kind(location)
    if own is not None:
        if not valid_name(own):
            raise SkillError("a publisher name uses lower-case letters, digits and '-'.")
        if index._kind(location) == "https":
            raise SkillError("an https address is read-only here. Use a folder or git.")
        key = sign.public_text(sign.private_key(home))
        sign.check_pin(home, own, key, sign.fingerprint(key))
        place = Place(own, location, True)
    else:
        listing = index.browse(home, location, trust_key=trust, transport=transport)
        place = Place(listing.publisher, location, False)
    _change(home, lambda found: [p for p in found if p.location != location] + [place])
    return place


def remove(home: Home, name: str) -> Place:
    """The place only. The pinned key stays, so that nobody can take that name later."""
    registry.need_person()
    place = find(home, name)
    _change(home, lambda found: [p for p in found if p.location != place.location])
    return place


def _change(home: Home, make: Callable[[list[Place]], list[Place]]) -> None:
    with home.db.tx() as tx:
        row = tx.execute("SELECT value FROM settings WHERE key = ?", (_SETTING,)).fetchone()
        found = make([Place(**p) for p in json.loads(row["value"])] if row else [])
        if len(found) > MOST:
            raise SkillError(f"At most {MOST} places. Remove one first.")
        tx.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_SETTING, canonical([asdict(p) for p in found])),
        )


def search(
    home: Home, query: str, *, transport: httpx.BaseTransport | None = None
) -> tuple[list[Offer], list[str]]:
    """What the places offer that has one of the words, and what could not be read and why.
    Reading a place applies its revocations."""
    words = re.findall(r"\w+", query.casefold())
    offers: list[Offer] = []
    problems: list[str] = []
    for place in all_(home):
        try:
            listing = index.browse(home, place.location, transport=transport)
            if listing.publisher != place.publisher:
                raise SkillError("it has another publisher now. Nothing was taken.")
        except SkillError as error:
            problems.append(index.shown_address(f"{place.publisher}: {error}"))
            continue
        known = {r["digest"] for r in home.db.read().execute("SELECT digest FROM skills")}
        for entry in listing.packages:
            said = f"{entry.name} {entry.description}".casefold()
            if not words or any(w in said for w in words):
                offers.append(
                    Offer(
                        place,
                        entry.name,
                        entry.version,
                        entry.description,
                        entry.digest,
                        entry.digest in known,
                    )
                )
    return offers, problems


def install(
    home: Home,
    place_name: str,
    name: str,
    version: str | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """A candidate that nobody approved yet. The person reads it before it is used."""
    registry.need_person()
    place = find(home, place_name)
    return index.fetch(home, place.location, name, version, transport=transport)
