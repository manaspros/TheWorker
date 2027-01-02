"""Which skills one bot has, beside those of the whole installation (docs/BOT-SETUP.md, 5).

An entry is `on`, or `waits` until an admin of the bot decides. A changed skill waits beside the
version that is on, which stays in use. Approval of the exact bytes is still the installation's:
on a server only its operator gives that, and a bot's admin chooses among what is approved.

To know the digest of a skill is no right to read it. Until a skill is approved here, only the
operator sees what is in it: it can be the private one of another bot, whose file names it.
"""

from __future__ import annotations

import difflib
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from ..connect import rows
from ..connect.model import NotFound
from ..connect.person import tell
from ..home import LOCAL_OWNER, Home
from ..store.db import now, parse_time
from . import package as packages
from . import registry, source
from .package import ScanFinding, SkillError
from .registry import need_person

SCAN_FOUND_NOTHING = "Our scan found nothing. That does not prove that it is safe, so read it."
OPERATOR_ONLY = "Only the server's operator can add or approve skills."
_CONTEXT = 3
_MOST_LINES = 2_000  # of one file's difference


@dataclass(frozen=True)
class BotSkill:
    name: str
    state: Literal["on", "waits"]
    digest: str
    here: bool  # False: its files are not on this computer, only its name and digest are known
    version: str | None
    description: str | None
    origin: str
    approved: bool
    problem: str | None  # why it cannot be used now
    everywhere: bool  # it is one of the whole installation, not of this bot's list
    added_by: str | None
    added_at: datetime | None


@dataclass(frozen=True)
class File:
    path: str
    size: int
    script: bool  # stays out unless scripts are allowed


@dataclass(frozen=True)
class Changed:
    path: str
    kind: Literal["added", "removed", "changed"]
    lines: tuple[str, ...]  # as `diff -u` writes them, each with " ", "+", "-" or "@@" in front
    cut: bool


@dataclass(frozen=True)
class Detail:
    """What a person reads before they decide."""

    digest: str
    name: str
    version: str
    description: str
    origin: str
    approved: bool
    text: str  # SKILL.md
    files: tuple[File, ...]
    findings: tuple[ScanFinding, ...]
    grants: tuple[str, ...]  # what an agent would run or allow by reading it
    words: str
    compared_to: str | None  # the version that is on; None: there is none
    compared_version: str | None
    differences: tuple[Changed, ...]


# --- What a bot has -------------------------------------------------------------------------------


def bot_of(conn: sqlite3.Connection, run_id: str) -> str | None:
    row = conn.execute(
        "SELECT coalesce(t.bot_id, h.bot_id) AS bot FROM runs r LEFT JOIN tasks t ON t.id ="
        " r.task_id LEFT JOIN chats h ON h.id = r.chat_id WHERE r.id = ?",
        (run_id,),
    ).fetchone()
    return None if row is None else row["bot"]


def in_use(conn: sqlite3.Connection, bot_id: str | None) -> dict[str, str]:
    """Name to digest. The bot's own version goes before the installation's, also while it may not
    be used: then the bot has none of that name, and not quietly another one."""
    found = {r["name"]: r["digest"] for r in conn.execute("SELECT name, digest FROM skill_active")}
    if bot_id is not None:
        own = conn.execute(
            "SELECT name, digest FROM bot_skills WHERE bot_id = ? AND state = 'on'", (bot_id,)
        )
        found |= {r["name"]: r["digest"] for r in own}
    return found


def usable(home: Home, bot_id: str | None) -> list[registry.Skill]:
    """The skills to tell the bot's engine about."""
    digests = in_use(home.db.read(), bot_id).values()
    found = [registry.show(home, d) for d in digests if _known(home.db.read(), d)]
    return sorted((s for s in found if registry.unusable(s) is None), key=lambda s: s.name)


def list_(home: Home, person: str, bot_id: str) -> list[BotSkill]:
    """The bot's list, then what it has from the installation."""
    conn = home.db.read()
    rows.bot(conn, bot_id, person)
    own = conn.execute(
        "SELECT * FROM bot_skills WHERE bot_id = ? ORDER BY name, state", (bot_id,)
    ).fetchall()
    out = [_view(home, conn, person, r["name"], r["state"], r["digest"], r) for r in own]
    mine = {r["name"] for r in own if r["state"] == "on"}
    for name, digest in sorted(in_use(conn, None).items()):
        if name not in mine:
            out.append(_view(home, conn, person, name, "on", digest, None))
    return out


def _view(
    home: Home,
    conn: sqlite3.Connection,
    person: str,
    name: str,
    state: Literal["on", "waits"],
    digest: str,
    row: sqlite3.Row | None,
) -> BotSkill:
    skill = registry.show(home, digest) if _known(conn, digest) else None
    if skill is not None and not _may_read(person, skill):
        skill = None
    here = skill is not None and registry.intact(home, digest)
    problem: str | None
    if skill is None and person != LOCAL_OWNER:
        problem = f"it is not approved on this server. {OPERATOR_ONLY}"
    elif skill is None:
        problem = "its files are not on this computer"
    else:
        problem = registry.unusable(skill) or (None if here else "its stored files were changed")
    return BotSkill(
        name=name,
        state=state,
        digest=digest,
        here=here,
        version=skill.version if skill else None,
        description=skill.description if skill else None,
        origin=(row["origin"] if row else "") or (skill.origin if skill else ""),
        approved=skill is not None and skill.approved,
        problem=problem,
        everywhere=row is None,
        added_by=rows.name_of(conn, row["added_by"]) if row else None,
        added_at=parse_time(row["added_at"]) if row else None,
    )


# --- An admin decides -----------------------------------------------------------------------------


def offer(home: Home, by: str, bot_id: str, digest: str) -> str:
    """Puts a stored skill on the bot's list. It waits, whatever its state is elsewhere. Returns
    its name."""
    need_person()
    rows.need_admin(home.db.read(), bot_id, by)
    skill = registry.show(home, registry.resolve(home, digest, by_name=False))
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        if _state(tx, bot_id, skill.name, "on") == skill.digest:
            raise SkillError(f"{skill.name} {skill.version} is on for this bot already.")
        put(tx, bot_id, skill.name, "waits", skill.digest, skill.origin, by)
        registry._log(tx, skill.digest, "offered", bot=bot_id)
    return skill.name


def add(home: Home, by: str, bot_id: str, get: Callable[[], str]) -> tuple[str, str]:
    """Stores a skill from elsewhere and puts it on the list, to be read. `get` is one of
    `source`. Returns its digest and name."""
    need_person()
    rows.need_admin(home.db.read(), bot_id, by)
    if by != LOCAL_OWNER:
        raise SkillError(OPERATOR_ONLY)
    digest = get()
    return digest, offer(home, by, bot_id, digest)


def fetch(home: Home, by: str, bot_id: str, digest: str, *, base: str = source.GITHUB) -> None:
    """Gets the files of a skill that a bot's file only named, from where the file says."""
    need_person()
    conn = home.db.read()
    rows.need_admin(conn, bot_id, by)
    if by != LOCAL_OWNER:
        raise SkillError(OPERATOR_ONLY)
    row = conn.execute(
        "SELECT origin FROM bot_skills WHERE bot_id = ? AND digest = ?", (bot_id, digest)
    ).fetchone()
    if row is None:
        raise NotFound("skill of this bot")
    if source.again(home, row["origin"], base=base) != digest:
        raise SkillError("this place has other files than the bot's file says. It stays without.")


def available(home: Home, by: str, bot_id: str) -> list[registry.Skill]:
    """Approved here, and not on this bot's list: an admin can choose one with `offer`."""
    conn = home.db.read()
    rows.need_admin(conn, bot_id, by)
    has = set(in_use(conn, bot_id).values())
    return [s for s in registry.list_(home) if registry.unusable(s) is None and s.digest not in has]


def decide(home: Home, by: str, bot_id: str, name: str, digest: str, yes: bool) -> None:
    """The answer for the version that waits. `digest` is that of the `Detail` they read."""
    conn = home.db.read()
    rows.need_admin(conn, bot_id, by)
    if _state(conn, bot_id, name, "waits") != digest:
        raise SkillError(f"another version of {name} waits now. Look at it again.")
    need_person()
    if yes:
        if not _known(conn, digest):
            raise SkillError(f"the files of {name} are not on this computer. Add the skill again.")
        registry.stored(home, digest)
        if not registry.show(home, digest).approved:
            if by != LOCAL_OWNER:
                raise SkillError(f"{name} is not approved on this server. {OPERATOR_ONLY}")
            registry.approve(home, digest, activate=False)
        if problem := registry.unusable(registry.show(home, digest)):
            raise SkillError(f"{name} cannot be used: {problem}.")
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        row = tx.execute(
            "DELETE FROM bot_skills WHERE bot_id = ? AND name = ? AND state = 'waits'"
            " AND digest = ? RETURNING origin",
            (bot_id, name, digest),
        ).fetchone()
        if row is None:
            raise SkillError(f"another version of {name} waits now. Look at it again.")
        if yes:
            put(tx, bot_id, name, "on", digest, row["origin"], by)
            bot = tx.execute("SELECT name FROM bots WHERE id = ?", (bot_id,)).fetchone()["name"]
            text = f"{rows.name_of(tx, by)} lets {bot} use the skill {name} ({digest[:8]})."
            tell(tx, (*rows.admins(tx, bot_id), by), "skill", text)
        registry._log(tx, digest, "on for a bot" if yes else "refused for a bot", bot=bot_id)


def take_away(home: Home, by: str, bot_id: str, name: str) -> None:
    """The bot has it no more. If the installation has one of that name, the bot has that again."""
    need_person()
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        gone = tx.execute(
            "DELETE FROM bot_skills WHERE bot_id = ? AND name = ? RETURNING digest", (bot_id, name)
        ).fetchall()
        if not gone:
            raise NotFound("skill of this bot")
        for row in gone:
            registry._log(tx, row["digest"], "off for a bot", bot=bot_id)


def put(
    tx: sqlite3.Connection,
    bot_id: str,
    name: str,
    state: Literal["on", "waits"],
    digest: str,
    origin: str,
    by: str,
) -> None:
    tx.execute(
        "INSERT INTO bot_skills(bot_id, name, state, digest, origin, added_by, added_at)"
        " VALUES (?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET digest = excluded.digest,"
        " origin = excluded.origin, added_by = excluded.added_by, added_at = excluded.added_at",
        (bot_id, name, state, digest, origin, by, now()),
    )


def valid(name: str) -> bool:
    return packages.valid_name(name)


def _state(conn: sqlite3.Connection, bot_id: str, name: str, state: str) -> str | None:
    row = conn.execute(
        "SELECT digest FROM bot_skills WHERE bot_id = ? AND name = ? AND state = ?",
        (bot_id, name, state),
    ).fetchone()
    return None if row is None else row["digest"]


def _may_read(person: str, skill: registry.Skill) -> bool:
    return skill.approved or person == LOCAL_OWNER


def _known(conn: sqlite3.Connection, digest: str) -> bool:
    return conn.execute("SELECT 1 FROM skills WHERE digest = ?", (digest,)).fetchone() is not None


# --- Reading before deciding ----------------------------------------------------------------------


def detail(home: Home, person: str, bot_id: str, digest: str) -> Detail:
    """A skill on this bot's list, or of the installation, with the difference to the version that
    this bot uses now."""
    conn = home.db.read()
    rows.bot(conn, bot_id, person)
    listed = conn.execute(
        "SELECT 1 FROM bot_skills WHERE bot_id = ? AND digest = ? UNION"
        " SELECT 1 FROM skill_active WHERE digest = ?",
        (bot_id, digest, digest),
    ).fetchone()
    if listed is None or not _known(conn, digest):
        raise NotFound("skill of this bot")
    skill = registry.show(home, digest)
    if not _may_read(person, skill):
        raise SkillError(f"this skill is not approved on this server. {OPERATOR_ONLY}")
    package = registry.stored(home, digest)
    before = in_use(conn, bot_id).get(skill.name)
    old = None
    if before is not None and before != digest and registry.intact(home, before):
        old = registry.stored(home, before)
    return Detail(
        digest=digest,
        name=skill.name,
        version=skill.version,
        description=skill.description,
        origin=skill.origin,
        approved=skill.approved,
        text=package.text,
        files=tuple(File(p, len(d), packages.is_script(p, d)) for p, d in package.files.items()),
        findings=skill.findings,
        grants=tuple(packages.run_grants(package)),
        words=SCAN_FOUND_NOTHING if not skill.findings else skill.scan_summary,
        compared_to=old.digest if old else None,
        compared_version=registry.show(home, old.digest).version if old else None,
        differences=tuple(differences(old.files, package.files)) if old else (),
    )


def differences(old: Mapping[str, bytes], new: Mapping[str, bytes]) -> list[Changed]:
    """Every file that is not the same, byte for byte."""
    out = []
    for path in sorted(old.keys() | new.keys()):
        before, after = old.get(path), new.get(path)
        if before == after:
            continue
        kind: Literal["added", "removed", "changed"] = (
            "added" if before is None else "removed" if after is None else "changed"
        )
        lines = list(difflib.unified_diff(_lines(before), _lines(after), lineterm="", n=_CONTEXT))[
            2:
        ]
        if not lines and kind == "changed":
            lines = ["@@ only the ends of its lines differ @@"]
        out.append(Changed(path, kind, tuple(lines[:_MOST_LINES]), len(lines) > _MOST_LINES))
    return out


def _lines(data: bytes | None) -> list[str]:
    return (data or b"").decode("utf-8", "replace").splitlines()
