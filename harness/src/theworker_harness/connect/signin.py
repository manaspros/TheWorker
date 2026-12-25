"""Signing in: whose account, at which service, for which connection.

A sign-in is always for one connection as it is set now. What is remembered while the browser is
away names the person who started it, the principal it is for, and the connection's epoch. All
three are checked again when the browser comes back, and the person comes from the cookie. If
anything differs, nothing is stored.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any
from urllib.parse import parse_qs, urlsplit

from mcp.client.oauth import (
    AuthorizationFailedError,
    Challenge,
    OAuthError,
    OAuthSteps,
    OAuthUnavailableError,
    PreRegistrationRequiredError,
    RegisteredClient,
    ServerSettings,
    StepContext,
    StoredTokens,
)

from ..engines.redact import Redactor
from ..home import Home
from ..store.db import canonical, new_id, now, parse_time, stamp
from . import connections, net, rows, vault, wire
from .model import ACCOUNT_WORDS, Card, CardKind, Done, NeedsApp, NotFound, Refused, SignIn
from .net import Net
from .rows import ASK, FLOW, Link
from .vault import Vault

ASK_LASTS = timedelta(hours=72)
_FLOW_LASTS = timedelta(hours=1)
_KEY = re.compile(r"[\x21-\x7e]{8,4096}")
_log = logging.getLogger(__name__)


def configure(home: Home, *, hosted: bool, public_url: str | None = None) -> None:
    """Call when a page starts. Hosted needs an https address, and refuses private ones."""
    if public_url is not None:
        parts = urlsplit(public_url.strip())
        if parts.scheme != "https" or not parts.netloc or parts.path.strip("/") or parts.query:
            raise Refused("--public-url is the server's https address without a path.")
        public_url = f"https://{parts.netloc}"
    home.set_setting(net.SITE, canonical({"hosted": hosted, "public_url": public_url}))
    with home.db.tx() as tx:
        Vault(home).ready(tx)


# --- What a person is asked -----------------------------------------------------------------------


def ask(home: Home, person: str, connection_id: str) -> str:
    """An id for /connect/{id}, with no call waiting: first sign-in, or signing in again."""
    with home.db.tx() as tx:
        held = rows.link_for(tx, connection_id, person)
        if held.mode == "shared":
            rows.need_admin(tx, held.bot_id, person)
        if held.auth == "none":
            raise Refused(f"{held.name} needs no sign-in.")
        return _ask(tx, held, person, switch=False)


def ask_shared(home: Home, by: str, connection_id: str) -> str:
    """per_person -> shared. The setting changes when the admin has signed in the bot's account at
    /connect/{id}, and not before."""
    with home.db.tx() as tx:
        held = rows.link_to_change(tx, connection_id, by)
        if held.mode == "shared":
            raise Refused(f"{held.name} uses the bot's account already.")
        return _ask(tx, held, by, switch=True)


def _ask(tx: sqlite3.Connection, held: Link, person: str, *, switch: bool) -> str:
    id_ = new_id("ask")
    rows.set_setting(
        tx,
        ASK + id_,
        {
            "connection": held.id,
            "epoch": held.epoch,
            "person": person,
            "switch": switch,
            "expires": stamp(datetime.now(UTC) + ASK_LASTS),
        },
    )
    return id_


def card(home: Home, person: str, card_id: str) -> Card:
    """For /connect/{id}. NotFound for everybody it was not made for."""
    conn = home.db.read()
    held, call, switch, expires = _wanted(conn, person, card_id)
    kind: CardKind
    sign_in = None
    if call is not None and call["status"] == "needs_approval":
        kind = "approve"
        sign_in = rows.usable(conn, held, call["actor"])
    else:
        kind = _kind(conn, held, _principal(held, person, switch), call, new=call is None)
    bot = conn.execute("SELECT name FROM bots WHERE id = ?", (held.bot_id,)).fetchone()
    mode = "shared" if switch else held.mode
    shown = call["args_shown"] if call else None
    issuer = rows.setting(conn, rows.ISSUER + held.id)
    return Card(
        id=card_id,
        kind=kind,
        bot_id=held.bot_id,
        bot=bot["name"],
        connection_id=held.id,
        connection=held.name,
        mode=mode,
        account_words="Your own account" if mode == "per_person" else ACCOUNT_WORDS["shared"],
        account=sign_in["account"] if sign_in else None,
        server=net.host_of(held.url),
        issuer=net.host_of(issuer) if issuer else None,
        scopes=tuple(sorted({*held.scopes, *_more_scopes(home, conn, call)})),
        tool=call["tool"] if call else None,
        arguments=shown,
        hidden=shown is not None and "[hidden]" in shown,
        asked_by=rows.name_of(conn, call["actor"]) if call else None,
        task_id=call["task_id"] if call else None,
        chat_id=call["chat_id"] if call else None,
        why=call["detail"] or "" if call else _why(held, switch),
        expires_at=parse_time(expires),
    )


def _why(held: Link, switch: bool) -> str:
    if switch:
        return (
            f"{held.name} will use the bot's account for everybody once you have signed it in."
            " Until then nothing changes."
        )
    if held.mode == "shared":
        return f"Everybody who uses this bot will use this account for {held.name}."
    return f"Only what you ask this bot to do will use this account for {held.name}."


def _wanted(
    conn: sqlite3.Connection, person: str, card_id: str
) -> tuple[Link, sqlite3.Row | None, bool, str]:
    """The connection, the waiting call if there is one, whether it switches the setting, and when
    it ends. The same NotFound for a wrong id and for a wrong person."""
    call = conn.execute("SELECT * FROM calls WHERE id = ?", (card_id,)).fetchone()
    if call is not None:
        held = rows.link(conn, call["connection_id"])
        if not may_decide(conn, held, call, person):
            raise NotFound("request")
        if call["status"] not in ("needs_sign_in", "needs_approval"):
            raise Refused("Nothing waits for you here any more.")
        return held, call, False, call["expires_at"]
    held_ask = rows.setting(conn, ASK + card_id)
    if held_ask is None or held_ask["person"] != person or held_ask["expires"] <= now():
        raise NotFound("request")
    held = rows.link_for(conn, held_ask["connection"], person)
    if held.epoch != held_ask["epoch"]:
        raise Refused("The connection was changed since. Start again from the bot's page.")
    if held.mode == "shared" or held_ask["switch"]:
        rows.need_admin(conn, held.bot_id, person)
    return held, None, held_ask["switch"], held_ask["expires"]


def may_decide(conn: sqlite3.Connection, held: Link, call: sqlite3.Row, person: str) -> bool:
    """The bot's account is its admins' business. A person's own account is only their own."""
    if held.mode == "shared":
        return rows.role(conn, held.bot_id, person) == "admin"
    return bool(call["actor"] == person) and rows.role(conn, held.bot_id, person) is not None


def _principal(held: Link, person: str, switch: bool) -> str:
    return f"bot:{held.bot_id}" if switch else held.principal(person)


def _kind(
    conn: sqlite3.Connection, held: Link, principal: str, call: sqlite3.Row | None, *, new: bool
) -> CardKind:
    """`allow` when the principal is signed in there already and only this connection may not use
    it yet. A sign-in that the service refused for this call is no help."""
    there = rows.existing(conn, held, principal)
    if there is not None and not (call and call["sign_in_id"] == there["id"]):
        granted = conn.execute(
            "SELECT 1 FROM grants WHERE connection_id = ? AND sign_in_id = ? AND epoch = ?",
            (held.id, there["id"], held.epoch),
        ).fetchone()
        if not (new and granted) and set(held.scopes) <= set(json.loads(there["scopes"])):
            return "allow"
    return "key" if held.auth == "key" else "sign_in"


def _refusal(home: Home, conn: sqlite3.Connection, call: sqlite3.Row | None) -> Challenge | None:
    """What the server answered when it refused this call."""
    text = call and Vault(home).get(conn, f"challenge/{call['id']}")
    kept = json.loads(text)["challenge"] if text else None
    return Challenge.model_validate_json(kept) if kept else None


def _more_scopes(home: Home, conn: sqlite3.Connection, call: sqlite3.Row | None) -> tuple[str, ...]:
    refusal = _refusal(home, conn, call)
    return refusal.scopes if refusal and refusal.insufficient_scope else ()


# --- With a browser -------------------------------------------------------------------------------


async def start(home: Home, person: str, card_id: str, *, session_id: str, base_url: str) -> str:
    """The address at the service to send the browser to."""
    conn = home.db.read()
    held, call, switch, _ = _wanted(conn, person, card_id)
    if held.auth != "oauth" or (call and call["status"] != "needs_sign_in"):
        raise Refused("This does not need a sign-in in the browser.")
    principal = _principal(held, person, switch)
    there = rows.existing(conn, held, principal)
    user = wire.app(home, held, net.own_address(home, base_url)).auth(
        held.url, user_id=principal, account=held.client_id
    )
    try:
        request = await user.start_authorization(
            _refusal(home, conn, call),
            session_id=session_id,
            # What the sign-in can do for another connection must not be lost by this one.
            additional_scopes=json.loads(there["scopes"]) if there else (),
        )
    except PreRegistrationRequiredError as error:
        raise NeedsApp(error.issuer, error.redirect_uri) from error
    except OAuthUnavailableError as error:
        raise Refused(
            f"{net.host_of(held.url)}: {wire.plainly(error)}. Try again later."
        ) from error
    except OAuthError as error:
        raise Refused(f"The sign-in could not start: {wire.plainly(error)}.") from error
    with home.db.tx() as tx:
        rows.set_setting(
            tx,
            _flow(request.state),
            {
                "card": card_id,
                "connection": held.id,
                "epoch": held.epoch,
                "person": person,
                "principal": principal,
                "switch": switch,
                "url": held.url,
                "client": held.client_id,
                "task": call["task_id"] if call else None,
                "chat": call["chat_id"] if call else None,
                "at": now(),
                "done": False,
            },
        )
    return request.url


async def finish(home: Home, person: str, callback_url: str, *, session_id: str) -> Done:
    """`callback_url` as the browser asked for it. `person` and `session_id` from the cookie."""
    state = parse_qs(urlsplit(callback_url).query).get("state", [""])[0]
    conn = home.db.read()
    flow = rows.setting(conn, _flow(state))
    if flow is None or flow["person"] != person:
        raise Refused("This sign-in was not started by you here. Nothing was stored. Start again.")
    held = rows.link_for(conn, flow["connection"], person)
    if not flow["done"]:
        _still_wanted(conn, held, flow)
    try:
        await wire.app(home, held).finish_authorization(
            callback_url, user_id=flow["principal"], session_id=session_id
        )
    except AuthorizationFailedError as error:
        raise Refused(_failure(error)) from error
    except OAuthError as error:
        raise Refused(
            f"The sign-in could not be finished: {wire.plainly(error)}. Try again."
        ) from error
    done = Done(flow["connection"], flow["task"], flow["chat"], repeated=False)
    store = Vault(home)
    refused: Refused | NotFound | None = None
    with home.db.tx() as tx:
        flow = rows.setting(tx, _flow(state)) or flow
        if flow["done"]:
            return Done(done.connection_id, done.task_id, done.chat_id, repeated=True)
        record = store.get(tx, vault.tokens_id(flow["principal"], held.url, held.client_id or ""))
        tokens = StoredTokens.model_validate_json(record).tokens if record else None
        try:
            current = rows.link_for(tx, held.id, person)
            _still_wanted(tx, current, flow)
            if tokens is None:
                raise Refused("The service took the sign-in back at once. Start again.")
        except (Refused, NotFound) as error:
            # The service gave tokens for something that is not wanted any more.
            if rows.existing(tx, held, flow["principal"]) is None:
                rows.put_aside(tx, store, held, flow["principal"])
            rows.drop_setting(tx, _flow(state))
            refused = error
        else:
            _complete(
                tx,
                store,
                current,
                person,
                flow["principal"],
                flow["card"],
                switch=flow["switch"],
                scopes=tokens.scopes or tokens.requested_scopes,
                account=_account(tokens.extra),
            )
            rows.set_setting(tx, _flow(state), {**flow, "done": True})
    if refused:
        raise refused
    return done


def _still_wanted(conn: sqlite3.Connection, held: Link, flow: Mapping[str, Any]) -> None:
    if held.epoch != flow["epoch"]:
        raise Refused("The connection was changed while you signed in. Start again.")
    if flow["principal"].startswith("bot:"):
        rows.need_admin(conn, held.bot_id, flow["person"])


def _failure(error: AuthorizationFailedError) -> str:
    if error.reason == "access_denied":
        return "The service was not allowed to sign you in, so nothing was stored."
    if error.reason in ("wrong_user", "wrong_session"):
        return "This sign-in was started in another browser session. Nothing was stored."
    return "The sign-in did not work or is too old. Nothing was stored. Start again."


def _flow(state: str) -> str:
    return FLOW + sha256(state.encode()).hexdigest()


def _account(extra: Mapping[str, Any]) -> str | None:
    """The service's own name for the account, to show. It decides nothing, and it came straight
    from the token endpoint, so the signature of an ID token is not checked."""
    claims: dict[str, Any] = {}
    try:
        part = str(extra["id_token"]).split(".")[1]
        read = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        claims = read if isinstance(read, dict) else {}
    except (KeyError, IndexError, ValueError, binascii.Error):
        pass
    for value in (
        claims.get("email"),
        claims.get("preferred_username"),
        claims.get("name"),
        extra.get("workspace_name"),
    ):
        if isinstance(value, str) and value.strip() and value.isprintable():
            return Redactor().text(value.strip())[:120]
    return None


# --- Without one ----------------------------------------------------------------------------------


def allow(home: Home, person: str, card_id: str) -> Done:
    """They are signed in there already. This connection may use that from now on."""

    def use(tx: sqlite3.Connection, held: Link, principal: str) -> None:
        there = rows.existing(tx, held, principal)
        if there is None:
            raise Refused("There is no sign-in to use. Sign in instead.")
        rows.grant(tx, held, there["id"])

    return _at_once(home, person, card_id, ("allow",), use)


def give_key(home: Home, person: str, card_id: str, key: str) -> Done:
    key = key.strip()
    if not _KEY.fullmatch(key):
        raise Refused("That does not look like a key. Copy it again, without spaces.")

    def use(tx: sqlite3.Connection, held: Link, principal: str) -> None:
        made = rows.record_sign_in(tx, held, principal, person, scopes=held.scopes, account=None)
        Vault(home).put(tx, f"key/{made}", key)

    # Someone may type a new key although an old one could be allowed.
    return _at_once(home, person, card_id, ("key", "allow"), use)


def _at_once(
    home: Home,
    person: str,
    card_id: str,
    kinds: tuple[CardKind, ...],
    use: Callable[[sqlite3.Connection, Link, str], None],
) -> Done:
    with home.db.tx() as tx:
        held, call, switch, _ = _wanted(tx, person, card_id)
        principal = _principal(held, person, switch)
        if (call and call["status"] != "needs_sign_in") or _kind(
            tx, held, principal, call, new=call is None
        ) not in kinds:
            raise Refused("This request needs something else now. Load the page again.")
        if kinds == ("key", "allow") and held.auth != "key":
            raise Refused(f"{held.name} signs in with the browser, not with a key.")
        if switch:
            held = connections.switch(tx, Vault(home), held, "shared")
        use(tx, held, principal)
        rows.drop_setting(tx, ASK + card_id)
        return Done(
            held.id, call["task_id"] if call else None, call["chat_id"] if call else None, False
        )


def _complete(
    tx: sqlite3.Connection,
    store: Vault,
    held: Link,
    person: str,
    principal: str,
    card_id: str,
    *,
    switch: bool,
    scopes: tuple[str, ...],
    account: str | None,
) -> None:
    if switch:
        held = connections.switch(tx, store, held, "shared")
    rows.record_sign_in(tx, held, principal, person, scopes=scopes, account=account)
    rows.drop_setting(tx, ASK + card_id)


# --- What there is, and ending it -----------------------------------------------------------------


def mine(home: Home, person: str) -> list[SignIn]:
    """Their own, and those of the bots they are an admin of."""
    conn = home.db.read()
    found = conn.execute("SELECT * FROM sign_ins WHERE ended_at IS NULL ORDER BY made_at")
    return [_view(conn, r) for r in found.fetchall() if _owns(conn, r, person)]


def sign_out(home: Home, person: str, sign_in_id: str) -> None:
    """Deletes it here at once, and revokes it at the service soon after."""
    with home.db.tx() as tx:
        row = tx.execute(
            "SELECT * FROM sign_ins WHERE id = ? AND ended_at IS NULL", (sign_in_id,)
        ).fetchone()
        if row is None or not _owns(tx, row, person):
            raise NotFound("sign-in")
        held = tx.execute(
            "SELECT c.* FROM grants g JOIN connections c ON c.id = g.connection_id"
            " WHERE g.sign_in_id = ? LIMIT 1",
            (sign_in_id,),
        ).fetchone()
        if held is None:
            raise NotFound("sign-in")
        who = rows.name_of(tx, person)
        rows.end_sign_in(tx, Vault(home), Link.of(held), sign_in_id, f"{who} signed out.")


def _owns(conn: sqlite3.Connection, row: sqlite3.Row, person: str) -> bool:
    kind, _, id_ = row["principal"].partition(":")
    return id_ == person if kind == "person" else rows.role(conn, id_, person) == "admin"


def _view(conn: sqlite3.Connection, row: sqlite3.Row) -> SignIn:
    used = conn.execute(
        "SELECT b.name AS bot, c.name FROM grants g JOIN connections c ON c.id = g.connection_id"
        " JOIN bots b ON b.id = c.bot_id WHERE g.sign_in_id = ? ORDER BY b.name, c.name",
        (row["id"],),
    )
    return SignIn(
        id=row["id"],
        shared=row["principal"].startswith("bot:"),
        url=row["url"],
        account=row["account"],
        scopes=tuple(json.loads(row["scopes"])),
        made_by=row["made_by"],
        made_at=parse_time(row["made_at"]),
        used_by=tuple(f"{r['bot']} / {r['name']}" for r in used),
    )


async def revoke_ended(home: Home) -> None:
    """Tell the services about sign-ins that were ended here. What fails is tried again until it is
    a day old; it cannot be used for anything else meanwhile."""
    _sweep_flows(home)
    conn, store = home.db.read(), Vault(home)
    for row in conn.execute("SELECT id FROM secrets WHERE substr(id, 1, 7) = 'revoke/'").fetchall():
        text = store.get(home.db.read(), row["id"])
        if text is not None:
            try:
                await _revoke(home, json.loads(text))
            except (OAuthError, OSError) as error:
                _log.warning("a sign-in could not be revoked yet: %s", type(error).__name__)
                continue
        with home.db.tx() as tx:
            vault.drop(tx, row["id"])


async def _revoke(home: Home, old: Mapping[str, Any]) -> None:
    tokens = StoredTokens.model_validate_json(old["record"]).tokens
    if tokens is None:
        return
    client = tokens.client
    settings = ServerSettings()
    if client is not None and client.kind == "pre_registered":
        settings = ServerSettings(
            client=RegisteredClient(
                issuer=client.issuer, client_id=client.client_id, client_secret=old["app"] or None
            )
        )
    hosted = net.is_hosted(home)
    context = StepContext(
        server_url=old["url"],
        user_id=old["principal"],
        settings=settings,
        client_name=wire.CLIENT_NAME,
        http_client_factory=lambda: Net(old["url"], hosted=hosted).client(),
        tokens=tokens,
    )
    await OAuthSteps().revoke(context, tokens)


def _sweep_flows(home: Home) -> None:
    """Sign-ins that never came back. If the service gave tokens but we died before we could note
    them, those tokens are ended too."""
    old = stamp(datetime.now(UTC) - _FLOW_LASTS)
    stale = (
        "SELECT key, value FROM settings WHERE substr(key, 1, ?) = ?"
        " AND json_extract(value, '$.at') < ?"
    )
    if not home.db.read().execute(stale, (len(FLOW), FLOW, old)).fetchone():
        return
    with home.db.tx() as tx:
        for row in tx.execute(stale, (len(FLOW), FLOW, old)).fetchall():
            flow = json.loads(row["value"])
            row_now = tx.execute(
                "SELECT * FROM connections WHERE id = ?", (flow["connection"],)
            ).fetchone()
            held = replace(Link.of(row_now), url=flow["url"], client_id=flow["client"])
            if not flow["done"] and rows.existing(tx, held, flow["principal"]) is None:
                rows.put_aside(tx, Vault(home), held, flow["principal"])
            rows.drop_setting(tx, row["key"])
