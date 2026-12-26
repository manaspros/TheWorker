"""Bots and the people who may use them."""

from __future__ import annotations

import sqlite3

from ..home import LOCAL_OWNER, Home
from ..store.db import new_id, now, parse_time
from . import rows, site
from .model import Bot, Member, NotFound, Refused, Role
from .vault import Vault

_MAX_NAME = 60
_MAX_INSTRUCTIONS = 20_000


def create(
    home: Home,
    by: str,
    name: str,
    *,
    instructions: str = "",
    engine: str = "auto",
    model: str | None = None,
    enabled: bool = True,
) -> str:
    """The maker becomes its admin. Hosted: only the operator or an admin of another bot may."""
    bot_id = new_id("bot")
    hosted = site.is_hosted(home)
    with home.db.tx() as tx:
        _person(tx, by)
        if (
            hosted
            and by != LOCAL_OWNER
            and not tx.execute(
                "SELECT 1 FROM bot_members WHERE person = ? AND role = 'admin'", (by,)
            ).fetchone()
        ):
            raise Refused("Only an admin of a bot can make another one. Ask the server's operator.")
        tx.execute(
            "INSERT INTO bots(id, name, instructions, engine, model, created_by, created_at,"
            " disabled_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                bot_id,
                _name(tx, name, bot_id),
                _instructions(instructions),
                engine.strip() or "auto",
                (model or "").strip() or None,
                by,
                now(),
                None if enabled else now(),
            ),
        )
        tx.execute(
            "INSERT INTO bot_members(bot_id, person, role) VALUES (?,?,'admin')", (bot_id, by)
        )
    return bot_id


def update(
    home: Home,
    by: str,
    bot_id: str,
    *,
    name: str | None = None,
    instructions: str | None = None,
    engine: str | None = None,
    model: str | None = None,
    enabled: bool | None = None,
) -> None:
    """Admins only. `model=""` goes back to the engine's own choice."""
    with home.db.tx() as tx:
        row = rows.need_admin(tx, bot_id, by)
        disabled = row["disabled_at"]
        if enabled is not None:
            disabled = None if enabled else disabled or now()
        tx.execute(
            "UPDATE bots SET name = ?, instructions = ?, engine = ?, model = ?, disabled_at = ?"
            " WHERE id = ?",
            (
                row["name"] if name is None else _name(tx, name, bot_id),
                row["instructions"] if instructions is None else _instructions(instructions),
                row["engine"] if engine is None else engine.strip() or "auto",
                row["model"] if model is None else model.strip() or None,
                disabled,
                bot_id,
            ),
        )
        if enabled is False:
            rows.cancel_calls(
                tx,
                "connection_id IN (SELECT id FROM connections WHERE bot_id = ?)",
                (bot_id,),
                f"{row['name']} was switched off.",
            )


def get(home: Home, person: str, bot_id: str) -> Bot:
    conn = home.db.read()
    return _bot(conn, rows.bot(conn, bot_id, person), person)


def list_(home: Home, person: str) -> list[Bot]:
    conn = home.db.read()
    found = conn.execute("SELECT * FROM bots ORDER BY name").fetchall()
    return [_bot(conn, r, person) for r in found if rows.role(conn, r["id"], person)]


def members(home: Home, person: str, bot_id: str) -> list[Member]:
    conn = home.db.read()
    rows.bot(conn, bot_id, person)
    found = conn.execute(
        "SELECT m.person, m.role, p.name FROM bot_members m JOIN people p ON p.id = m.person"
        " WHERE m.bot_id = ? ORDER BY m.role, p.name",
        (bot_id,),
    )
    return [Member(r["person"], r["name"], r["role"]) for r in found]


def add_member(home: Home, by: str, bot_id: str, person: str, role: Role = "member") -> None:
    """Also changes the role of someone who is one already."""
    if role not in ("admin", "member"):
        raise Refused("A role is admin or member.")
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        _person(tx, person)
        if role == "member":
            _keep_an_admin(tx, bot_id, person)
        tx.execute(
            "INSERT INTO bot_members(bot_id, person, role) VALUES (?,?,?)"
            " ON CONFLICT DO UPDATE SET role = excluded.role",
            (bot_id, person, role),
        )


def remove_member(home: Home, by: str, bot_id: str, person: str) -> None:
    """Their next call fails from now on, and what they signed in for this bot is deleted."""
    with home.db.tx() as tx:
        if by != person:
            rows.need_admin(tx, bot_id, by)
        if rows.role(tx, bot_id, person) is None:
            raise NotFound("member")
        _keep_an_admin(tx, bot_id, person)
        _remove(tx, Vault(home), bot_id, person)


def drop_person(home: Home, person: str) -> None:
    """When a person is disabled: takes them out of every bot."""
    with home.db.tx() as tx:
        found = tx.execute("SELECT bot_id FROM bot_members WHERE person = ?", (person,)).fetchall()
        for row in found:
            _remove(tx, Vault(home), row["bot_id"], person)


def barred(conn: sqlite3.Connection, bot_id: str, person: str) -> str | None:
    """Why this person cannot use this bot now, or None if they can."""
    row = conn.execute("SELECT name, disabled_at FROM bots WHERE id = ?", (bot_id,)).fetchone()
    if row is None or rows.role(conn, bot_id, person) is None:
        return f"You are not a member of {row['name'] if row else 'this bot'} any more."
    return f"{row['name']} was switched off." if row["disabled_at"] else None


def _remove(tx: sqlite3.Connection, store: Vault, bot_id: str, person: str) -> None:
    name = rows.name_of(tx, person)
    tx.execute("DELETE FROM bot_members WHERE bot_id = ? AND person = ?", (bot_id, person))
    links = tx.execute(
        "SELECT * FROM connections WHERE bot_id = ? AND status <> 'removed'", (bot_id,)
    ).fetchall()
    for held in map(rows.Link.of, links):
        rows.release(tx, store, held, f"{name} left the bot.", f"person:{person}")
        for prefix in (rows.ASK, rows.FLOW):
            tx.execute(
                "DELETE FROM settings WHERE substr(key, 1, ?) = ?"
                " AND json_extract(value, '$.connection') = ?"
                " AND json_extract(value, '$.person') = ?",
                (len(prefix), prefix, held.id, person),
            )
        rows.cancel_calls(
            tx,
            "connection_id = ? AND actor = ?",
            (held.id, person),
            "You are not a member of this bot any more.",
        )


def _keep_an_admin(tx: sqlite3.Connection, bot_id: str, leaving: str) -> None:
    if rows.admins(tx, bot_id) == [leaving]:
        raise Refused("This is the only admin of the bot. Make someone else an admin first.")


def _person(conn: sqlite3.Connection, person: str) -> None:
    if conn.execute("SELECT 1 FROM people WHERE id = ?", (person,)).fetchone() is None:
        raise NotFound("person")


def _name(tx: sqlite3.Connection, name: str, bot_id: str) -> str:
    name = " ".join(name.split())
    if not 0 < len(name) <= _MAX_NAME or not name.isprintable():
        raise Refused(f"A bot needs a name of at most {_MAX_NAME} characters.")
    if tx.execute("SELECT 1 FROM bots WHERE name = ? AND id <> ?", (name, bot_id)).fetchone():
        raise Refused(f"There is a bot named {name} already. Choose another name.")
    return name


def _instructions(text: str) -> str:
    if len(text) > _MAX_INSTRUCTIONS:
        raise Refused(f"The instructions are longer than {_MAX_INSTRUCTIONS} characters.")
    return text.strip()


def _bot(conn: sqlite3.Connection, row: sqlite3.Row, person: str) -> Bot:
    return Bot(
        id=row["id"],
        name=row["name"],
        instructions=row["instructions"],
        engine=row["engine"],
        model=row["model"],
        created_by=row["created_by"],
        created_at=parse_time(row["created_at"]),
        enabled=row["disabled_at"] is None,
        role=rows.role(conn, row["id"], person) or "member",
    )
