"""Signing in: whose account, at which service, for which connection.

A sign-in is always for one connection as it is set now. What is remembered while the browser is
away names the person who started it, the principal it is for, and the connection's epoch. All
three are checked again when the browser comes back, and the person comes from the cookie. If
anything differs, nothing is stored.

The service's tokens first go to a row of their own. They take the place of older ones in the
transaction that records the sign-in, so until then every call goes on with the account it had. A
sign-in with another account than the one in use waits for `confirm`.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from ..codemode import store as codemode
from ..engines.redact import Redactor
from ..home import Home
from ..store.db import canonical, new_id, now, parse_time, stamp
from . import connections, late, rows, site, vault
from .model import (
    ACCOUNT_WORDS,
    UNSAID,
    Card,
    CardKind,
    Done,
    NeedsApp,
    NotFound,
    OtherAccount,
    Refused,
    SignIn,
)
from .rows import ASK, FLOW, Link
from .vault import Vault

if TYPE_CHECKING:
    from mcp.client.oauth import AuthorizationFailedError, Challenge, Tokens

ASK_LASTS = timedelta(hours=72)
_FLOW_LASTS = timedelta(hours=1)
_REVOKE_S = 20.0  # for one sign-in
_REVOKE_TOGETHER = 4
_KEY = re.compile(r"[\x21-\x7e]{8,4096}")
_log = logging.getLogger(__name__)


def configure(home: Home, *, hosted: bool, public_url: str | None = None) -> None:
    """Call when a page starts. Hosted needs an https address, and refuses private ones."""
    if public_url is not None:
        parts = urlsplit(public_url.strip())
        if parts.scheme != "https" or not parts.netloc or parts.path.strip("/") or parts.query:
            raise Refused("--public-url is the server's https address without a path.")
        public_url = f"https://{parts.netloc}"
    home.set_setting(site.SITE, canonical({"hosted": hosted, "public_url": public_url}))
    Vault(home).ready()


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
        principal = _principal(held, person, switch)
        kind = _kind(conn, held, principal, call, new=call is None)
        if kind == "allow":
            sign_in = rows.existing(conn, held, principal)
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
        sign_in_id=sign_in["id"] if sign_in else None,
        server=site.host_of(held.url),
        issuer=site.host_of(issuer) if issuer else None,
        scopes=tuple(sorted({*held.scopes, *_more_scopes(home, conn, call)})),
        tool=call["tool"] if call else None,
        arguments=shown,
        hidden=shown is not None and "[hidden]" in shown,
        asked_by=rows.name_of(conn, call["actor"]) if call else None,
        task_id=call["task_id"] if call else None,
        chat_id=call["chat_id"] if call else None,
        why=call["detail"] or "" if call else _why(held, switch),
        expires_at=parse_time(expires),
        program=codemode.done_so_far(conn, call["id"]) if call else None,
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
    if not kept:
        return None
    from mcp.client.oauth import Challenge

    return Challenge.model_validate_json(kept)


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
    attempt = new_id("attempt")
    await late.load()
    from mcp.client.oauth import OAuthError, OAuthUnavailableError, PreRegistrationRequiredError

    from . import wire

    user = wire.app(home, held, site.own_address(home, base_url)).auth(
        held.url, user_id=principal, account=attempt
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
            f"{site.host_of(held.url)}: {wire.plainly(error)}. Try again later."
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
                "attempt": attempt,
                "task": call["task_id"] if call else None,
                "chat": call["chat_id"] if call else None,
                "at": now(),
                "over": None,  # the sign-in of another account that this one would replace
                "done": False,
            },
        )
    return request.url


async def finish(home: Home, person: str, callback_url: str, *, session_id: str) -> Done:
    """`callback_url` as the browser asked for it. `person` and `session_id` from the cookie. If
    the answer has `other`, nothing has changed yet: ask the person, then call `confirm`."""
    state = parse_qs(urlsplit(callback_url).query).get("state", [""])[0]
    conn = home.db.read()
    flow = rows.setting(conn, _flow(state))
    if flow is None or flow["person"] != person:
        raise Refused("This sign-in was not started by you here. Nothing was stored. Start again.")
    held = rows.link_for(conn, flow["connection"], person)
    if not flow["done"]:
        _still_wanted(conn, held, flow)
    await late.load()
    from mcp.client.oauth import AuthorizationFailedError, OAuthError

    from . import wire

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
    return _settle(home, _flow(state), flow, over=None)


def confirm(home: Home, person: str, other_id: str, yes: bool) -> Done:
    """The answer to `Done.other`. After a no everything stays as it was, and the new sign-in is
    ended at the service too."""
    key = FLOW + other_id
    flow = rows.setting(home.db.read(), key)
    if flow is None or flow["person"] != person or flow["done"] or not flow["over"]:
        raise NotFound("sign-in")
    if yes:
        return _settle(home, key, flow, over=flow["over"])
    with home.db.tx() as tx:
        kept = rows.setting(tx, key)
        waits = kept is not None and not kept["done"]
        if waits:
            _give_up(tx, Vault(home), kept)
            rows.set_setting(tx, key, {**kept, "done": True})
    return _done(flow, repeated=not waits)


def _settle(home: Home, key: str, flow: Mapping[str, Any], *, over: str | None) -> Done:
    """The tokens are here. Record the sign-in and let calls use it, in one transaction."""
    from mcp.client.oauth import StoredTokens

    store = Vault(home)
    attempt = vault.tokens_id(flow["principal"], flow["url"], flow["attempt"])
    record = store.get(home.db.read(), attempt)
    tokens = StoredTokens.model_validate_json(record).tokens if record else None
    account = _account(tokens.extra) if tokens else None
    try:
        with home.db.tx() as tx:
            kept = rows.setting(tx, key)
            if kept is not None and kept["done"]:
                return _done(kept, repeated=True)
            held = rows.link_for(tx, flow["connection"], flow["person"])
            _still_wanted(tx, held, flow)
            if kept is None or tokens is None or store.get(tx, attempt) != record:
                raise Refused("This sign-in is too old, or was taken back. Start again.")
            if flow["switch"]:
                held = connections.switch(tx, store, held, "shared")
            _replace(tx, store, held, flow, attempt, tokens, account, over)
            rows.drop_setting(tx, ASK + flow["card"])
            rows.set_setting(tx, key, {**kept, "done": True})
            return _done(kept)
    except rows.AnotherAccount as error:
        before = error.before
        other = OtherAccount(key.removeprefix(FLOW), before["account"], account)
        with home.db.tx() as tx:
            if kept := rows.setting(tx, key):
                rows.set_setting(tx, key, {**kept, "over": before["id"], "at": now()})
        return _done(flow, other=other)
    except (Refused, NotFound):
        # The service gave tokens for something that is not wanted any more.
        with home.db.tx() as tx:
            _give_up(tx, store, flow)
            rows.drop_setting(tx, key)
        raise


def _replace(
    tx: sqlite3.Connection,
    store: Vault,
    held: Link,
    flow: Mapping[str, Any],
    attempt: str,
    tokens: Tokens,
    account: str | None,
    over: str | None,
) -> None:
    principal = flow["principal"]
    before = rows.existing(tx, held, principal)
    rows.record_sign_in(
        tx,
        held,
        principal,
        flow["person"],
        scopes=tokens.scopes or tokens.requested_scopes,
        account=account,
        over=over,
    )
    old = vault.tokens_id(principal, held.url, held.client_id or "")
    if before is None or before["account"] != account:
        rows.put_aside(tx, store, old, held.id)
    else:
        rows.retire(tx, store, old, attempt, held.id)
    rows.move_tokens(tx, store, held, principal, attempt)


def _give_up(tx: sqlite3.Connection, store: Vault, flow: Mapping[str, Any]) -> None:
    """End the tokens of an attempt, if it got any, and nothing that is in use."""
    _end_attempt(tx, store, vault.tokens_id(flow["principal"], flow["url"], flow["attempt"]))


def _end_attempt(tx: sqlite3.Connection, store: Vault, key: str) -> None:
    record = store.get(tx, key)
    if record is None:
        return
    from mcp.client.oauth import StoredTokens

    old = StoredTokens.model_validate_json(record)
    at, client = old.context, old.tokens.client if old.tokens else None
    client_id = client.client_id if client else ""
    app = tx.execute(
        "SELECT id FROM connections WHERE url = ? AND client_id = ? AND status <> 'removed'",
        (at.server_url, client_id),
    ).fetchone()
    in_use = vault.tokens_id(at.user_id, at.server_url, client_id if app else "")
    rows.retire(tx, store, key, in_use, app["id"] if app else None)


def _done(
    flow: Mapping[str, Any], *, repeated: bool = False, other: OtherAccount | None = None
) -> Done:
    return Done(flow["connection"], flow["task"], flow["chat"], repeated, other)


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
    """The service's own name for the account, to show, and to ask when it is another than before.
    It came straight from the token endpoint, so the signature of an ID token is not checked."""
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


def allow(home: Home, person: str, card_id: str, sign_in_id: str | None = UNSAID) -> Done:
    """They are signed in there already. This connection may use that from now on. `sign_in_id` is
    the one of the card that they saw."""

    def use(tx: sqlite3.Connection, held: Link, principal: str) -> None:
        there = rows.existing(tx, held, principal)
        if there is None:
            raise Refused("There is no sign-in to use. Sign in instead.")
        if sign_in_id not in (UNSAID, there["id"]):
            raise Refused("The account is another one now. Load the page again.")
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
    """Tell the services about sign-ins that were ended here. What fails is tried again, less and
    less often, until it is a day old. It cannot be used for anything else meanwhile."""
    _sweep(home)
    found = home.db.read().execute("SELECT id FROM secrets WHERE substr(id, 1, 7) = 'revoke/'")
    turn = asyncio.Semaphore(_REVOKE_TOGETHER)

    async def one(id_: str) -> None:
        async with turn:
            await _revoke_one(home, id_)

    await asyncio.gather(*(one(row["id"]) for row in found.fetchall()))


async def _revoke_one(home: Home, id_: str) -> None:
    store = Vault(home)
    text = store.get(home.db.read(), id_)
    old = json.loads(text) if text else {}
    if old.get("after", "") > now():
        return
    failed = False
    if old:
        try:
            async with asyncio.timeout(_REVOKE_S):
                await _revoke(home, old)
        except Exception as error:  # one of them must not stop the others
            _log.warning("a sign-in could not be revoked yet: %s", type(error).__name__)
            failed = True
    with home.db.tx() as tx:
        row = tx.execute("SELECT expires_at FROM secrets WHERE id = ?", (id_,)).fetchone()
        if not failed:
            vault.drop(tx, id_)
        elif row is not None:
            tries = old.get("tries", 0) + 1
            after = stamp(datetime.now(UTC) + timedelta(minutes=min(2**tries, 60)))
            again = canonical({**old, "tries": tries, "after": after})
            store.put(tx, id_, again, expires_at=row["expires_at"])


async def _revoke(home: Home, old: Mapping[str, Any]) -> None:
    await late.load()
    from mcp.client.oauth import (
        OAuthSteps,
        RegisteredClient,
        ServerSettings,
        StepContext,
        StoredTokens,
    )

    from .net import Net
    from .wire import CLIENT_NAME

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
    hosted = site.is_hosted(home)
    context = StepContext(
        server_url=old["url"],
        user_id=old["principal"],
        settings=settings,
        client_name=CLIENT_NAME,
        http_client_factory=lambda: Net(old["url"], hosted=hosted).client(),
        tokens=tokens,
    )
    await OAuthSteps().revoke(context, tokens)


def _sweep(home: Home) -> None:
    """Requests that ran out, sign-ins that never came back, and tokens that no sign-in names: we
    died, or the connection was changed, before they could be recorded."""
    if not any(_left_over(home.db.read())):
        return
    store = Vault(home)
    with home.db.tx() as tx:
        settings, _ = _left_over(tx)
        for key in settings:
            rows.drop_setting(tx, key)
        _, tokens = _left_over(tx)  # some more, now that those are gone
        for key in tokens:
            _end_attempt(tx, store, key)


def _left_over(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """Keys of settings, and ids of token rows."""
    settings = conn.execute(
        "SELECT key FROM settings WHERE substr(key, 1, ?) = ? AND json_extract(value, '$.expires')"
        " <= ? UNION ALL SELECT key FROM settings WHERE substr(key, 1, ?) = ?"
        " AND json_extract(value, '$.at') < ?",
        (len(ASK), ASK, now(), len(FLOW), FLOW, stamp(datetime.now(UTC) - _FLOW_LASTS)),
    ).fetchall()
    named = {
        vault.tokens_id(r["principal"], r["url"], r["client_id"])
        for r in conn.execute("SELECT * FROM sign_ins WHERE ended_at IS NULL AND auth = 'oauth'")
    }
    for row in conn.execute(
        "SELECT value FROM settings WHERE substr(key, 1, ?) = ?", (len(FLOW), FLOW)
    ):
        flow = json.loads(row["value"])
        named.add(vault.tokens_id(flow["principal"], flow["url"], flow["attempt"]))
    held = conn.execute(
        "SELECT id FROM secrets WHERE substr(id, 1, 6) = 'oauth/' AND instr(id, '/tokens/') > 0"
    ).fetchall()
    return [r["key"] for r in settings], [r["id"] for r in held if r["id"] not in named]
