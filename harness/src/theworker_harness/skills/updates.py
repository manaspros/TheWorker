"""What is newer than what is used here, and what was revoked (docs/SKILLS.md).

Looking costs no model and changes nothing but what a publisher revoked, which applies at once. A
new version is brought as a candidate: the one in use stays in use until the person's yes.

A newer version is one that the same publisher key, or the same GitHub repository, offers, that was
not approved here before and whose version is not lower. A skill that states no version is ordered
by its place in the publisher's list, as local numbers say nothing there. So an old version offered
again is none.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from ..connect.person import tell
from ..connect.shown import brief
from ..home import Home
from ..store.db import canonical, now, stamp
from . import for_bots, index, package, places, registry, source
from .package import SkillError

_DAILY = "skills.updates.daily"
_LOOKED = "skills.updates.looked"
_TOLD = "skills.updates.told"
_UNREACHED = "skills.updates.unreached"
EVERY = timedelta(days=1)
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Update:
    name: str
    used: str  # the digest in use
    version: str  # of the new one
    digest: str  # of the new one
    location: str  # the index, or the GitHub origin
    publisher: str
    waiting: bool  # it is stored here already and waits for the person's yes


@dataclass(frozen=True)
class Found:
    updates: tuple[Update, ...]
    revoked: tuple[str, ...]  # digests revoked just now
    problems: tuple[str, ...]
    unreached: tuple[str, ...] = ()  # the places that did not answer, without tokens


def look(
    home: Home,
    *,
    transport: httpx.BaseTransport | None = None,
    github: str = source.GITHUB,
) -> Found:
    used = [s for s in registry.list_(home) if s.active]
    updates: list[Update] = []
    revoked: list[str] = []
    problems: list[str] = []
    unreached: list[str] = []
    listed: dict[str, index.Listing] = {}
    locations = [p.location for p in places.all_(home)]
    known = {index.shown_address(location) for location in locations}
    # A skill can be from an address that is no place: one with a token is only in a place.
    locations += [
        s.origin.removeprefix("index:")
        for s in used
        if s.origin.startswith("index:") and s.origin.removeprefix("index:") not in known
    ]
    for location in dict.fromkeys(locations):
        if "[hidden]" in location and location not in (p.location for p in places.all_(home)):
            continue
        try:
            listed[location] = index.browse(home, location, transport=transport)
        except SkillError as error:
            unreached.append(index.shown_address(location))
            problems.append(index.shown_address(f"{location}: {error}"))
            continue
        revoked += listed[location].revoked
    for skill in used:
        if skill.origin.startswith("github:"):
            try:
                if found := _github(home, skill, github):
                    updates.append(found)
            except SkillError as error:
                unreached.append(skill.name)
                problems.append(f"{skill.name}: {error}")
            continue
        try:
            if found := _from_places(home, skill, listed):
                updates.append(found)
        except SkillError as error:
            problems.append(f"{skill.name}: {error}")
    return Found(tuple(updates), tuple(revoked), tuple(problems), tuple(unreached))


def _from_places(
    home: Home, skill: registry.Skill, listed: dict[str, index.Listing]
) -> Update | None:
    # The same publisher name, whose key the place was checked against. Where it came from first.
    mine = [(at, found) for at, found in listed.items() if found.publisher == skill.publisher]
    mine.sort(key=lambda item: f"index:{index.shown_address(item[0])}" != skill.origin)
    for location, listing in mine:
        offered = [(at, e) for at, e in enumerate(listing.packages) if e.name == skill.name]
        if not offered:
            continue
        stated = registry.stored(home, skill.digest).version is not None
        if stated:
            at, entry = max(offered, key=lambda o: registry._order(o[1].version, o[0]))
        else:  # publishing again keeps the place in the list, so the order is that of the versions
            at, entry = offered[-1]
            used_at = next((n for n, e in offered if e.digest == skill.digest), -1)
            if at <= used_at:
                return None
        return _newer(
            home,
            skill,
            entry.version,
            entry.digest,
            location,
            str(skill.publisher),
            compare=stated,
        )
    return None


def _newer(
    home: Home,
    used: registry.Skill,
    version: str,
    digest: str,
    location: str,
    publisher: str,
    *,
    compare: bool = True,
) -> Update | None:
    if digest == used.digest or (
        compare and registry._order(version, 0) < registry._order(used.version, 0)
    ):
        return None
    row = (
        home.db.read()
        .execute("SELECT status, approved_at FROM skills WHERE digest = ?", (digest,))
        .fetchone()
    )
    # Stored and approved before, or taken out of use: offered again is not news.
    if row is not None and (row["approved_at"] or row["status"] not in ("draft", "candidate")):
        return None
    return Update(
        used.name, used.digest, version, digest, location, publisher, waiting=row is not None
    )


def _github(home: Home, skill: registry.Skill, base: str) -> Update | None:
    said = skill.origin.removeprefix("github:").partition("@")[0]
    owner, _, rest = said.partition("/")
    repository, _, path = rest.partition("/")
    place = source.Place(owner, repository, None, path)
    commit, files = source._fetch(place, base)
    found = package.from_files(source._choose(files)[1])
    if found.name != skill.name:
        raise SkillError("the folder at GitHub holds another skill now.")
    return _newer(
        home,
        skill,
        found.version or skill.version,
        found.digest,
        f"github:{place.name.removeprefix('github:')}@{commit}",
        owner,
    )


def bring(
    home: Home,
    name: str,
    *,
    transport: httpx.BaseTransport | None = None,
    github: str = source.GITHUB,
) -> tuple[Update, list[for_bots.Changed]]:
    """Store the new version as a candidate, and say what differs from the one in use."""
    registry.need_person()
    found = look(home, transport=transport, github=github)
    update = next((u for u in found.updates if u.name == name), None)
    if update is None:
        why = " ".join(found.problems)
        raise SkillError(f"There is no newer version of {name}. {why}".strip())
    if not update.waiting:
        if update.location.startswith("github:"):
            origin = update.location.removeprefix("github:")
            said, _, commit = origin.partition("@")
            owner, _, rest = said.partition("/")
            repository, _, path = rest.partition("/")
            address = f"{source.GITHUB}/{owner}/{repository}/tree/{commit}"
            digest = source.add_github(home, f"{address}/{path}" if path else address, base=github)
        else:
            digest = index.fetch(home, update.location, name, update.version, transport=transport)
        if digest != update.digest:
            raise SkillError("the place changed while it was read. Look again.")
    old = registry.stored(home, update.used).files
    new = registry.stored(home, update.digest).files
    return update, for_bots.differences(old, new)


def daily_is_on(home: Home) -> bool:
    return home.setting(_DAILY) == "on"


def set_daily(home: Home, on: bool) -> None:
    registry.need_person()
    home.set_setting(_DAILY, "on" if on else "off")


def due(home: Home) -> bool:
    """Takes today's look, if it is on and a day has passed. One process takes it."""
    at = datetime.fromisoformat(now())
    with home.db.tx() as tx:
        said = dict(
            tx.execute(
                "SELECT key, value FROM settings WHERE key IN (?,?)", (_DAILY, _LOOKED)
            ).fetchall()
        )
        if said.get(_DAILY) != "on" or said.get(_LOOKED, "") > stamp(at.astimezone(UTC) - EVERY):
            return False
        tx.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_LOOKED, now()),
        )
    return True


def tell_of_new(home: Home, **where: object) -> None:
    """Only tells: each new version once, and once that a place stopped answering. Looking applies
    what was withdrawn, and that tells and wakes by itself (`index._apply_revocations`)."""
    found = look(home, **where)  # type: ignore[arg-type]
    told = json.loads(home.setting(_TOLD) or "[]")
    new = [u for u in found.updates if u.digest not in told]
    silent = json.loads(home.setting(_UNREACHED) or "[]")
    gone = [place for place in found.unreached if place not in silent]
    said = []
    if new:
        names = ", ".join(f"{u.name} {brief(u.version, 32)}" for u in new[:10])
        said.append(
            f"Newer skills are offered: {names}. Nothing was changed. See `worker skills updates`."
        )
    if gone:
        places_ = ", ".join(brief(place, 100) for place in gone[:5])
        said.append(
            f"A place of skills could not be reached: {places_}. What is withdrawn there is not"
            " seen until it answers."
        )
    with home.db.tx() as tx:
        for text in said:
            tell(tx, (), "skill", text)
    home.set_setting(_TOLD, canonical([*told, *(u.digest for u in new)][-200:]))
    home.set_setting(_UNREACHED, canonical(list(found.unreached)))


def daily(home: Home, start: Callable[[Callable[[], None]], None] | None = None) -> None:
    """For the sweep of due work. The look runs beside it, as a place can be slow."""
    if not due(home):
        return

    def work() -> None:
        try:
            tell_of_new(home)
        except Exception:
            _log.exception("could not look for newer skills")
        finally:
            home.db.close()

    (start or _in_a_thread)(work)


def _in_a_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="skill-updates", daemon=True).start()
