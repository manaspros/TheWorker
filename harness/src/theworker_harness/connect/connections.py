"""The connections of a bot: where they go, whose account they use, and which tools are on.

Anything that changes who a call would act for, or where it would go, raises the connection's
epoch. A run remembers the epoch it started with, so its next call is refused (R13).
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..home import Home
from ..store.db import canonical, new_id, now, parse_time
from . import late, names, rows, site, vault
from .model import (
    FOR_AN_ADMIN,
    AuthKind,
    ClientApp,
    Connection,
    Found,
    Mode,
    NotFound,
    Policy,
    Refused,
    State,
    Tool,
)
from .rows import Link
from .vault import Vault

if TYPE_CHECKING:
    from .wire import Offer

_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,28}[a-z0-9])?")
_MOST_TOOLS = 128  # of all connections of a bot, in every request to its engine
_MOST_CHARS = 200_000  # of their descriptions and schemas, together
MOST_WORDS = 4_000  # of one description
_HEADER = re.compile(r"header:[A-Za-z0-9-]{1,64}")
# These belong to the protocol, so a key in them would break it or go somewhere else.
_NOT_OURS = re.compile(
    r"header:(host|content-.*|transfer-.*|connection|accept.*|cookie|mcp-.*|te|upgrade)", re.I
)
_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+")  # RFC 6749, section 3.3


async def look(home: Home, by: str, bot_id: str, url: str, *, base_url: str) -> Found:
    """Ask the server how people sign in. Stores nothing. `base_url` is the page's own address."""
    rows.need_admin(home.db.read(), bot_id, by)
    url = site.check_url(url, hosted=site.is_hosted(home))
    held = Link("", bot_id, "", url, "oauth", "shared", 1, (), None, "on", now())
    await late.load()
    from mcp.client.oauth import OAuthError, OAuthUnavailableError, issuer_hash

    from . import wire

    try:
        async with asyncio.timeout(wire.OPEN_S):
            found = await wire.app(home, held).auth(url, user_id="look").discover()
    except (OAuthUnavailableError, TimeoutError) as error:
        raise Refused(f"{site.host_of(url)}: {wire.plainly(error)}.") from error
    except OAuthError:
        return Found(url, await _without_oauth(home, held), None, False, None, ())
    server = found.authorization_server
    callback = wire.CALLBACK.replace("{issuer_hash}", issuer_hash(server.issuer))
    return Found(
        url=url,
        auth="oauth",
        issuer=server.issuer,
        self_register=server.registration_endpoint is not None,
        redirect_uri=site.own_address(home, base_url) + callback,
        scopes=found.scopes,
    )


async def _without_oauth(home: Home, held: Link) -> AuthKind:
    from . import wire

    try:
        async with asyncio.timeout(wire.OPEN_S), wire.session(home, held, None, None) as (of, _):
            await wire.offers(of)
    except Exception as error:
        if wire.needs_sign_in(error):
            return "key"
        raise Refused(f"{site.host_of(held.url)}: {wire.plainly(error)}.") from error
    return "none"


def add(
    home: Home,
    by: str,
    bot_id: str,
    name: str,
    url: str,
    *,
    auth: AuthKind = "oauth",
    mode: Mode = "shared",
    scopes: Sequence[str] = (),
    issuer: str | None = None,
    client: ClientApp | None = None,
    key_in: str = "bearer",
    from_file: Mapping[str, Policy] | None = None,
) -> str:
    """`issuer` is what `look` found and the admin confirmed. `from_file` are the settings of the
    tools in a bot's file. Returns the connection's id."""
    hosted = site.is_hosted(home)
    url = _address(url, key_in, auth, hosted)
    if auth not in ("oauth", "key", "none") or mode not in ("shared", "per_person"):
        raise Refused("Choose oauth, key or none, and shared or per_person.")
    if auth == "none" and mode == "per_person":
        raise Refused("This server knows no accounts, so each person cannot have their own.")
    issuer = _issuer(issuer, client, auth, hosted)
    _good_name(name)
    connection_id = new_id("conn")
    rows.need_admin(home.db.read(), bot_id, by)
    Vault(home).ready()
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        _free_name(tx, bot_id, name)
        tx.execute(
            "INSERT INTO connections(id, bot_id, name, url, auth, mode, scopes, client_id,"
            " created_at, key_in) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                connection_id,
                bot_id,
                name,
                url,
                auth,
                mode,
                canonical(_scopes(scopes)),
                client.client_id.strip() if client else None,
                now(),
                key_in,
            ),
        )
        _store_app(tx, home, connection_id, issuer, client)
        if from_file is not None:
            as_from_file(tx, connection_id, from_file)
    return connection_id


def insert_program(
    tx: sqlite3.Connection, bot_id: str, connection_id: str, name: str, url: str
) -> None:
    """For `commands`, which keeps the command that `url` names. It is off until a person's yes."""
    _good_name(name)
    _free_name(tx, bot_id, name)
    tx.execute(
        "INSERT INTO connections(id, bot_id, name, url, auth, mode, status, created_at)"
        " VALUES (?,?,?,?,'none','shared','off',?)",
        (connection_id, bot_id, name, url, now()),
    )


def as_from_file(tx: sqlite3.Connection, connection_id: str, wanted: Mapping[str, Policy]) -> None:
    """Off, and every tool will arrive off, with what the file wanted only noted beside it."""
    tx.execute("UPDATE connections SET status = 'off' WHERE id = ?", (connection_id,))
    rows.set_setting(tx, rows.READ + connection_id, now())
    rows.set_setting(tx, rows.WANTED + connection_id, dict(wanted))


def _good_name(name: str) -> None:
    if not _NAME.fullmatch(name):
        raise Refused("A connection's name has 1 to 30 of a-z, 0-9 and -, such as linear.")


def _free_name(tx: sqlite3.Connection, bot_id: str, name: str) -> None:
    if tx.execute(
        "SELECT 1 FROM connections WHERE bot_id = ? AND name = ? AND status <> 'removed'",
        (bot_id, name),
    ).fetchone():
        raise Refused(f"This bot has a connection named {name} already.")


def _address(url: str, key_in: str, auth: AuthKind, hosted: bool) -> str:
    """The address, tidied. {key} may stand in it once, and only if the key goes there."""
    places = url.count("{key}")
    plain = url.replace("{key}", "key")
    if "{" in plain or "}" in plain or places != (key_in == "address"):
        raise Refused("An address has {key} in it once, if that is where its key goes.")
    if key_in not in ("bearer", "address") and (
        not _HEADER.fullmatch(key_in) or _NOT_OURS.fullmatch(key_in)
    ):
        raise Refused("A key goes to bearer, address or header:Name.")
    if key_in != "bearer" and auth != "key":
        raise Refused("Only a service with a key says where the key goes.")
    if key_in == "address" and "{key}" in urlsplit(url).netloc:
        raise Refused("A key cannot stand in the name of the server.")
    site.check_url(plain, hosted=hosted)
    return url.strip()


def get(home: Home, person: str, connection_id: str) -> Connection:
    conn = home.db.read()
    return _view(home, conn, rows.link_for(conn, connection_id, person), person)


def list_(home: Home, person: str, bot_id: str) -> list[Connection]:
    conn = home.db.read()
    rows.bot(conn, bot_id, person)
    found = conn.execute(
        "SELECT * FROM connections WHERE bot_id = ? AND status <> 'removed' ORDER BY name",
        (bot_id,),
    ).fetchall()
    return [_view(home, conn, Link.of(r), person) for r in found]


def tools(home: Home, person: str, connection_id: str) -> list[Tool]:
    conn = home.db.read()
    held = rows.link_for(conn, connection_id, person)
    found = conn.execute(
        "SELECT * FROM connection_tools WHERE connection_id = ? ORDER BY tool", (held.id,)
    )
    altered = set(_altered(conn, held.id))
    wanted = rows.setting(conn, rows.WANTED + held.id) or {}
    return [
        Tool(
            tool=r["tool"],
            engine_name=names.engine_name(held.name, r["tool"]),
            description=r["description"],
            schema=json.loads(r["schema"]),
            pin=r["pin"],
            read_only=bool(r["read_only"]),
            policy=r["policy"],
            changed=r["tool"] in altered,
            wanted=wanted.get(r["tool"]),
        )
        for r in found
    ]


async def refresh_tools(home: Home, by: str, connection_id: str) -> list[str]:
    """Read the tool list with the admin's sign-in or the bot's. Returns the names now switched off
    because they are new or changed, or were gone for a while."""
    conn = home.db.read()
    held = rows.link_to_change(conn, connection_id, by)
    sign_in = rows.usable(conn, held, by)
    await late.load()
    from . import wire

    try:
        async with (
            asyncio.timeout(wire.OPEN_S),
            wire.session(
                home,
                held,
                held.principal(by) if sign_in else None,
                sign_in["id"] if sign_in else None,
            ) as (of, _),
        ):
            offers = await wire.offers(of)
            described = await asyncio.to_thread(lambda: [describe(o) for o in offers.values()])
    except Exception as error:
        if wire.needs_sign_in(error):
            raise Refused(f"Sign in to {held.name} first, then its tools can be read.") from error
        raise Refused(f"{site.host_of(held.url)}: {wire.plainly(error)}.") from error
    with home.db.tx() as tx:
        if rows.link_to_change(tx, connection_id, by).epoch != held.epoch:
            raise Refused("The connection was changed meanwhile. Read its tools again.")
        pins = {
            r["tool"]: r["pin"]
            for r in tx.execute(
                "SELECT tool, pin FROM connection_tools WHERE connection_id = ?", (held.id,)
            )
        }
        for gone in pins.keys() - offers.keys():
            forget_tool(tx, held.id, gone)
        # Only the first list is taken as it is. A tool that was gone counts as new.
        again = rows.setting(tx, rows.READ + held.id) is not None
        off = []
        for tool in described:
            if pins.get(tool.name) == tool.pin:
                continue
            first: Policy = "allow" if tool.read_only else "ask"
            keep_tool(tx, held.id, tool, "off" if again else first)
            if tool.name in pins:
                mark_changed(tx, held.id, tool.name, True)
            if again:
                off.append(tool.name)
        rows.set_setting(tx, rows.READ + held.id, now())
    return sorted(off)


@dataclass(frozen=True)
class Described:
    """A tool as it is stored. Made before the transaction, because a long list takes a while."""

    name: str
    description: str
    schema: str
    pin: str
    read_only: bool


def describe(offer: Offer) -> Described:
    return Described(
        offer.name,
        offer.description.encode("utf-8", "replace").decode(),
        json.dumps(offer.schema, sort_keys=True),
        offer.pin,
        offer.read_only,
    )


def _altered(conn: sqlite3.Connection, connection_id: str) -> list[str]:
    return list(rows.setting(conn, rows.ALTERED + connection_id) or {})


def mark_changed(tx: sqlite3.Connection, connection_id: str, tool: str, changed: bool) -> None:
    marked = dict.fromkeys(_altered(tx, connection_id), True)
    if changed:
        marked[tool] = True
    else:
        marked.pop(tool, None)
    if marked:
        rows.set_setting(tx, rows.ALTERED + connection_id, marked)
    else:
        rows.drop_setting(tx, rows.ALTERED + connection_id)


def forget_tool(tx: sqlite3.Connection, connection_id: str, tool: str) -> None:
    mark_changed(tx, connection_id, tool, False)
    tx.execute(
        "DELETE FROM connection_tools WHERE connection_id = ? AND tool = ?", (connection_id, tool)
    )


def keep_tool(tx: sqlite3.Connection, connection_id: str, tool: Described, policy: Policy) -> None:
    tx.execute(
        "INSERT INTO connection_tools(connection_id, tool, description, schema, pin, read_only,"
        " policy) VALUES (?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET"
        " description = excluded.description, schema = excluded.schema, pin = excluded.pin,"
        " read_only = excluded.read_only, policy = excluded.policy",
        (
            connection_id,
            tool.name,
            tool.description,
            tool.schema,
            tool.pin,
            int(tool.read_only),
            policy,
        ),
    )


def given(
    conn: sqlite3.Connection, connection_ids: Iterable[str]
) -> tuple[list[tuple[Link, sqlite3.Row]], Counter[str]]:
    """The tools that an engine gets from these connections, without their schemas, and how many of
    each are left out. They go into every request, so there is a limit for all together, and each
    connection gets a share. No two have one name, or the engine could not tell them apart."""
    found = []
    for connection_id in connection_ids:
        row = conn.execute("SELECT * FROM connections WHERE id = ?", (connection_id,)).fetchone()
        tools = conn.execute(
            "SELECT tool, policy, read_only, substr(description, 1, ?) AS words,"
            " length(schema) AS size FROM connection_tools WHERE connection_id = ?"
            " AND policy <> 'off' ORDER BY tool",
            (MOST_WORDS, connection_id),
        )
        found += [(place, Link.of(row), tool) for place, tool in enumerate(tools)]
    found.sort(key=lambda entry: (entry[0], entry[1].id))
    kept: list[tuple[Link, sqlite3.Row]] = []
    left, taken, room = Counter[str](), set[str](), _MOST_CHARS
    for _, held, tool in found:
        name = names.engine_name(held.name, tool["tool"])
        size = len(tool["words"]) + tool["size"]
        if name in taken or len(kept) == _MOST_TOOLS or size > room:
            left[held.id] += 1
            continue
        taken.add(name)
        room -= size
        kept.append((held, tool))
    kept.sort(key=lambda entry: (entry[0].id, entry[1]["tool"]))
    return kept, left


def set_policy(
    home: Home, by: str, connection_id: str, tool: str, policy: Policy, *, pin: str
) -> None:
    """`pin` is that of the `Tool` the admin was looking at."""
    if policy not in ("allow", "ask", "off"):
        raise Refused("A tool is set to allow, ask or off.")
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        row = tx.execute(
            "SELECT pin FROM connection_tools WHERE connection_id = ? AND tool = ?", (held.id, tool)
        ).fetchone()
        if row is None:
            raise NotFound("tool")
        if row["pin"] != pin:
            raise Refused("The service changed this tool just now. Look at it again.")
        tx.execute(
            "UPDATE connection_tools SET policy = ? WHERE connection_id = ? AND tool = ?",
            (policy, held.id, tool),
        )
        if wanted := rows.setting(tx, rows.WANTED + held.id):
            wanted.pop(tool, None)
            rows.set_setting(tx, rows.WANTED + held.id, wanted)
        mark_changed(tx, held.id, tool, False)


def use_own_accounts(home: Home, by: str, connection_id: str) -> None:
    """shared -> per_person, at once. For the other way see `signin.ask_shared`."""
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        if held.auth == "none":
            raise Refused("This server knows no accounts, so each person cannot have their own.")
        if held.mode == "shared":
            switch(tx, Vault(home), held, "per_person")


def switch(tx: sqlite3.Connection, store: Vault, held: Link, mode: Mode) -> Link:
    """Every sign-in of the old setting goes, and the connection starts a new epoch."""
    why = "The connection now uses " + (
        "the bot's account." if mode == "shared" else "each person's own account."
    )
    rows.release(tx, store, held, why)
    new = replace(held, mode=mode, epoch=held.epoch + 1)
    tx.execute(
        "UPDATE connections SET mode = ?, epoch = ? WHERE id = ?", (mode, new.epoch, held.id)
    )
    rows.changed(tx, new, why)
    return new


def change(
    home: Home,
    by: str,
    connection_id: str,
    *,
    url: str | None = None,
    scopes: Sequence[str] | None = None,
    issuer: str | None = None,
    client: ClientApp | None = None,
) -> None:
    """Ends every sign-in of this connection that no other one uses."""
    hosted = site.is_hosted(home)
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        if site.is_program(held.url):
            raise Refused("This is a program on this computer. Change its command instead.")
        new = replace(
            held,
            url=held.url if url is None else _address(url, held.key_in, held.auth, hosted),
            scopes=held.scopes if scopes is None else tuple(_scopes(scopes)),
            client_id=client.client_id.strip() if client else held.client_id,
        )
        known: str | None = rows.setting(tx, rows.ISSUER + held.id)
        if new.url != held.url and issuer is None:
            known = None  # the old server's sign-in page says nothing about the new one
        if held.client_id and not client and issuer not in (None, known):
            raise Refused("Another sign-in address needs its own client id and secret.")
        chosen = _issuer(issuer or known, client, held.auth, hosted)
        if new.url != held.url and held.client_id and not client:
            raise Refused("Another address needs its own client id and secret.")
        store, why = Vault(home), "The connection was changed."
        if new == held and chosen == known:
            _store_app(tx, home, held.id, chosen, client)
            return
        rows.release(tx, store, held, why)
        new = replace(new, epoch=held.epoch + 1)
        tx.execute(
            "UPDATE connections SET url = ?, scopes = ?, client_id = ?, epoch = ? WHERE id = ?",
            (new.url, canonical(list(new.scopes)), new.client_id, new.epoch, held.id),
        )
        if new.url != held.url:
            _forget_tools(tx, held.id)
        _store_app(tx, home, held.id, chosen, client)
        rows.changed(tx, new, why)


def turn(home: Home, by: str, connection_id: str, on: bool) -> None:
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        if on and not _approved(tx, held):
            raise Refused(f"Look at the command of {held.name} first, and say yes to it.")
        tx.execute(
            "UPDATE connections SET status = ? WHERE id = ?", ("on" if on else "off", held.id)
        )
        if not on:
            rows.cancel_calls(tx, "connection_id = ?", (held.id,), f"{held.name} was switched off.")


def remove(home: Home, by: str, connection_id: str) -> str | None:
    """Returns its folder if something is left in it. We made only the folder and the one for
    temporary files; the rest is of the program or of a person, who may still need it."""
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        why = f"{held.name} was removed."
        rows.release(tx, Vault(home), held, why)
        tx.execute(
            "UPDATE connections SET status = 'removed', epoch = epoch + 1 WHERE id = ?", (held.id,)
        )
        _forget_tools(tx, held.id)
        vault.drop(tx, f"client/{held.id}")
        vault.drop(tx, f"program/{held.id}")
        tx.execute("DELETE FROM connection_tests WHERE connection_id = ?", (held.id,))
        rows.drop_setting(tx, rows.ISSUER + held.id)
        rows.changed(tx, held, why)
        found = tx.execute(
            "SELECT json_extract(command, '$.made.folder') AS folder FROM commands"
            " WHERE connection_id = ?",
            (held.id,),
        ).fetchone()
    if found and found["folder"]:  # its package, which no other connection uses
        shutil.rmtree(found["folder"], ignore_errors=True)
    own = rows.own_folder(home, held.id)
    if not own.is_dir() or own.is_symlink() or own.is_junction():
        return None
    shutil.rmtree(own / "tmp", ignore_errors=True)
    try:
        own.rmdir()  # only if it is empty
    except OSError:
        return str(own)
    return None


def _forget_tools(tx: sqlite3.Connection, connection_id: str) -> None:
    tx.execute("DELETE FROM connection_tools WHERE connection_id = ?", (connection_id,))
    rows.drop_setting(tx, rows.READ + connection_id)
    rows.drop_setting(tx, rows.ALTERED + connection_id)
    rows.drop_setting(tx, rows.WANTED + connection_id)


def _store_app(
    tx: sqlite3.Connection,
    home: Home,
    connection_id: str,
    issuer: str | None,
    client: ClientApp | None,
) -> None:
    if issuer is None:
        rows.drop_setting(tx, rows.ISSUER + connection_id)
    else:
        rows.set_setting(tx, rows.ISSUER + connection_id, issuer)
    if client is not None:
        Vault(home).put(tx, f"client/{connection_id}", (client.client_secret or "").strip())


def _issuer(
    issuer: str | None, client: ClientApp | None, auth: AuthKind, hosted: bool
) -> str | None:
    if client is not None and (auth != "oauth" or not client.client_id.strip()):
        raise Refused("A client id belongs to a connection that signs in with OAuth.")
    if issuer is None:
        if client is not None:
            raise Refused("Say which sign-in address the app is registered at.")
        return None
    return site.check_url(issuer, hosted=hosted)


def _scopes(scopes: Sequence[str]) -> list[str]:
    if bad := [s for s in scopes if not _SCOPE.fullmatch(s)]:
        raise Refused(f"{bad[0]!r} is not a scope. Give them one by one, without spaces.")
    return sorted(set(scopes))


def _approved(conn: sqlite3.Connection, held: Link) -> bool:
    """A remote service needs no yes for what it is: it runs nothing here."""
    if not site.is_program(held.url):
        return True
    row = conn.execute(
        "SELECT approved = digest AS yes FROM commands WHERE connection_id = ?", (held.id,)
    ).fetchone()
    return row is not None and bool(row["yes"])


def _left_out(conn: sqlite3.Connection, held: Link) -> int:
    on = conn.execute(
        "SELECT id FROM connections WHERE bot_id = ? AND status = 'on'", (held.bot_id,)
    ).fetchall()
    return given(conn, [r["id"] for r in on])[1][held.id]


def _view(home: Home, conn: sqlite3.Connection, held: Link, person: str) -> Connection:
    sign_in = rows.usable(conn, held, person)
    warnings = []
    admin = rows.role(conn, held.bot_id, person) == "admin"
    if admin and held.status == "on" and (count := _left_out(conn, held)):
        warnings.append(
            f"{count} tools of {held.name} are not given to the bot. Together its tools are too"
            " many or too long, or two have one name. Switch off those that it does not need."
        )
    if (
        sign_in is not None
        and held.mode == "shared"
        and admin
        and rows.role(conn, held.bot_id, sign_in["made_by"]) is None
    ):
        who = rows.name_of(conn, sign_in["made_by"])
        warnings.append(
            f"{who} signed in the bot's account and has left this bot. Sign in again with an"
            " account that stays."
        )
    return Connection(
        id=held.id,
        bot_id=held.bot_id,
        name=held.name,
        url=held.url,
        auth=held.auth,
        mode=held.mode,
        epoch=held.epoch,
        scopes=held.scopes,
        client_id=held.client_id,
        issuer=rows.setting(conn, rows.ISSUER + held.id),
        enabled=held.status == "on",
        created_at=parse_time(held.created_at),
        signed_in=held.auth == "none" or sign_in is not None,
        account=sign_in["account"] if sign_in else None,
        warnings=tuple(warnings),
        kind="program" if site.is_program(held.url) else "remote",
        approved=_approved(conn, held),
        key_in=held.key_in,
        state=_state(home, held, admin),
    )


def _state(home: Home, held: Link, admin: bool) -> State:
    if not site.is_program(held.url):
        return State.of("on" if held.status == "on" else "off")
    from . import commands  # which needs this module

    found = commands.state(home, held)
    if admin or found.code in ("on", "off"):
        return found
    return State.of(found.code, next_=FOR_AN_ADMIN)
