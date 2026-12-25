"""The connections of a bot: where they go, whose account they use, and which tools are on.

Anything that changes who a call would act for, or where it would go, raises the connection's
epoch. A run remembers the epoch it started with, so its next call is refused (R13).
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import replace

from mcp.client.oauth import OAuthError, OAuthUnavailableError, issuer_hash

from ..home import Home
from ..store.db import canonical, new_id, now, parse_time
from . import names, net, rows, vault, wire
from .model import (
    AuthKind,
    ClientApp,
    Connection,
    Found,
    Mode,
    NotFound,
    Policy,
    Refused,
    Tool,
)
from .rows import Link
from .vault import Vault

_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,28}[a-z0-9])?")
_SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+")  # RFC 6749, section 3.3


async def look(home: Home, by: str, bot_id: str, url: str, *, base_url: str) -> Found:
    """Ask the server how people sign in. Stores nothing. `base_url` is the page's own address."""
    rows.need_admin(home.db.read(), bot_id, by)
    url = net.check_url(url, hosted=net.is_hosted(home))
    held = Link("", bot_id, "", url, "oauth", "shared", 1, (), None, "on", now())
    try:
        async with asyncio.timeout(wire.OPEN_S):
            found = await wire.app(home, held).auth(url, user_id="look").discover()
    except (OAuthUnavailableError, TimeoutError) as error:
        raise Refused(f"{net.host_of(url)}: {wire.plainly(error)}.") from error
    except OAuthError:
        return Found(url, await _without_oauth(home, held), None, False, None, ())
    server = found.authorization_server
    callback = wire.CALLBACK.replace("{issuer_hash}", issuer_hash(server.issuer))
    return Found(
        url=url,
        auth="oauth",
        issuer=server.issuer,
        self_register=server.registration_endpoint is not None,
        redirect_uri=net.own_address(home, base_url) + callback,
        scopes=found.scopes,
    )


async def _without_oauth(home: Home, held: Link) -> AuthKind:
    try:
        async with asyncio.timeout(wire.OPEN_S), wire.session(home, held, None, None) as (of, _):
            await wire.offers(of)
    except Exception as error:
        if wire.needs_sign_in(error):
            return "key"
        raise Refused(f"{net.host_of(held.url)}: {wire.plainly(error)}.") from error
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
) -> str:
    """`issuer` is what `look` found and the admin confirmed. Returns the connection's id."""
    hosted = net.is_hosted(home)
    url = net.check_url(url, hosted=hosted)
    if auth not in ("oauth", "key", "none") or mode not in ("shared", "per_person"):
        raise Refused("Choose oauth, key or none, and shared or per_person.")
    if not _NAME.fullmatch(name):
        raise Refused("A connection's name has 1 to 30 of a-z, 0-9 and -, such as linear.")
    if auth == "none" and mode == "per_person":
        raise Refused("This server knows no accounts, so each person cannot have their own.")
    issuer = _issuer(issuer, client, auth, hosted)
    connection_id = new_id("conn")
    with home.db.tx() as tx:
        rows.need_admin(tx, bot_id, by)
        if tx.execute(
            "SELECT 1 FROM connections WHERE bot_id = ? AND name = ? AND status <> 'removed'",
            (bot_id, name),
        ).fetchone():
            raise Refused(f"This bot has a connection named {name} already.")
        tx.execute(
            "INSERT INTO connections(id, bot_id, name, url, auth, mode, scopes, client_id,"
            " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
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
            ),
        )
        Vault(home).ready(tx)
        _store_app(tx, home, connection_id, issuer, client)
    return connection_id


def get(home: Home, person: str, connection_id: str) -> Connection:
    conn = home.db.read()
    return _view(conn, rows.link_for(conn, connection_id, person), person)


def list_(home: Home, person: str, bot_id: str) -> list[Connection]:
    conn = home.db.read()
    rows.bot(conn, bot_id, person)
    found = conn.execute(
        "SELECT * FROM connections WHERE bot_id = ? AND status <> 'removed' ORDER BY name",
        (bot_id,),
    ).fetchall()
    return [_view(conn, Link.of(r), person) for r in found]


def tools(home: Home, person: str, connection_id: str) -> list[Tool]:
    conn = home.db.read()
    held = rows.link_for(conn, connection_id, person)
    found = conn.execute(
        "SELECT * FROM connection_tools WHERE connection_id = ? ORDER BY tool", (held.id,)
    )
    return [
        Tool(
            tool=r["tool"],
            engine_name=names.engine_name(held.name, r["tool"]),
            description=r["description"],
            schema=json.loads(r["schema"]),
            pin=r["pin"],
            read_only=bool(r["read_only"]),
            policy=r["policy"],
        )
        for r in found
    ]


async def refresh_tools(home: Home, by: str, connection_id: str) -> list[str]:
    """Read the tool list with the admin's sign-in or the bot's. Returns the names now switched off
    because they are new or changed."""
    conn = home.db.read()
    held = rows.link_to_change(conn, connection_id, by)
    sign_in = rows.usable(conn, held, by)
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
    except Exception as error:
        if wire.needs_sign_in(error):
            raise Refused(f"Sign in to {held.name} first, then its tools can be read.") from error
        raise Refused(f"{net.host_of(held.url)}: {wire.plainly(error)}.") from error
    with home.db.tx() as tx:
        if rows.link_to_change(tx, connection_id, by).epoch != held.epoch:
            raise Refused("The connection was changed meanwhile. Read its tools again.")
        known = {
            r["tool"]: r
            for r in tx.execute(
                "SELECT * FROM connection_tools WHERE connection_id = ?", (held.id,)
            )
        }
        for gone in known.keys() - offers.keys():
            tx.execute(
                "DELETE FROM connection_tools WHERE connection_id = ? AND tool = ?", (held.id, gone)
            )
        off = []
        for name, offer in sorted(offers.items()):
            if name in known and known[name]["pin"] == offer.pin:
                continue
            first: Policy = "allow" if offer.read_only else "ask"
            keep_tool(tx, held.id, offer, "off" if known else first)
            if known:
                off.append(name)
    return off


def keep_tool(
    tx: sqlite3.Connection, connection_id: str, offer: wire.Offer, policy: Policy
) -> None:
    tx.execute(
        "INSERT INTO connection_tools(connection_id, tool, description, schema, pin, read_only,"
        " policy) VALUES (?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET"
        " description = excluded.description, schema = excluded.schema, pin = excluded.pin,"
        " read_only = excluded.read_only, policy = excluded.policy",
        (
            connection_id,
            offer.name,
            offer.description.encode("utf-8", "replace").decode(),
            json.dumps(offer.schema, sort_keys=True),
            offer.pin,
            int(offer.read_only),
            policy,
        ),
    )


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
    hosted = net.is_hosted(home)
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        new = replace(
            held,
            url=held.url if url is None else net.check_url(url, hosted=hosted),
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
            tx.execute("DELETE FROM connection_tools WHERE connection_id = ?", (held.id,))
        _store_app(tx, home, held.id, chosen, client)
        rows.changed(tx, new, why)


def turn(home: Home, by: str, connection_id: str, on: bool) -> None:
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        tx.execute(
            "UPDATE connections SET status = ? WHERE id = ?", ("on" if on else "off", held.id)
        )
        if not on:
            rows.cancel_calls(tx, "connection_id = ?", (held.id,), f"{held.name} was switched off.")


def remove(home: Home, by: str, connection_id: str) -> None:
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        why = f"{held.name} was removed."
        rows.release(tx, Vault(home), held, why)
        tx.execute(
            "UPDATE connections SET status = 'removed', epoch = epoch + 1 WHERE id = ?", (held.id,)
        )
        tx.execute("DELETE FROM connection_tools WHERE connection_id = ?", (held.id,))
        vault.drop(tx, f"client/{held.id}")
        rows.drop_setting(tx, rows.ISSUER + held.id)
        rows.changed(tx, held, why)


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
    return net.check_url(issuer, hosted=hosted)


def _scopes(scopes: Sequence[str]) -> list[str]:
    if bad := [s for s in scopes if not _SCOPE.fullmatch(s)]:
        raise Refused(f"{bad[0]!r} is not a scope. Give them one by one, without spaces.")
    return sorted(set(scopes))


def _view(conn: sqlite3.Connection, held: Link, person: str) -> Connection:
    sign_in = rows.usable(conn, held, person)
    warnings = []
    if (
        sign_in is not None
        and held.mode == "shared"
        and rows.role(conn, held.bot_id, person) == "admin"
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
    )
