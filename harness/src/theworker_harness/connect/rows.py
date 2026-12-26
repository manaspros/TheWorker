"""What several modules here do to the same rows. Everything works inside the caller's transaction.

The one rule to keep in mind (R13): a call may use a sign-in only through a row in `grants` with
the connection's present epoch, and only if the sign-in's principal is the one the setting names
for this actor. `usable` is the one place that says so.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from ..home import LOCAL_OWNER, Home
from ..store.db import canonical, new_id, now, stamp
from ..store.events import emit
from . import vault
from .model import AuthKind, Mode, NotFound, Refused, Role
from .vault import Vault

if TYPE_CHECKING:
    from mcp.client.oauth import AuthContext, Tokens

RESULT = "connect.result."  # + call id: what a parked or unread call has to say to the engine
RUN = "connect.run."  # + run id: the connections it started with, and their epochs
CHANGED = "connect.changed."  # + connection id: tasks that used it still have to be told
ASK = "connect.ask."  # + id: a sign-in that no call waits for
FLOW = "connect.flow."  # + hash of the state: a sign-in that is open in a browser
ISSUER = "connect.issuer."  # + connection id
READ = "connect.read."  # + connection id: its tools were read before, so a new one is off
ALTERED = "connect.altered."  # + connection id: tools the service changed, not looked at since
WANTED = "connect.wanted."  # + connection id: tool -> policy, as the bot's file had them
_KEEP_REVOKING = timedelta(hours=24)


class AnotherAccount(Exception):
    """The new sign-in is for another account than `before`, and nobody has confirmed that."""

    def __init__(self, before: sqlite3.Row) -> None:
        super().__init__("another account")
        self.before = before


@dataclass(frozen=True)
class Link:
    """A connection as it is stored."""

    id: str
    bot_id: str
    name: str
    url: str
    auth: AuthKind
    mode: Mode
    epoch: int
    scopes: tuple[str, ...]
    client_id: str | None
    status: str
    created_at: str
    key_in: str = "bearer"

    @classmethod
    def of(cls, row: sqlite3.Row) -> Link:
        return cls(
            id=row["id"],
            bot_id=row["bot_id"],
            name=row["name"],
            url=row["url"],
            auth=row["auth"],
            mode=row["mode"],
            epoch=row["epoch"],
            scopes=tuple(json.loads(row["scopes"])),
            client_id=row["client_id"],
            status=row["status"],
            created_at=row["created_at"],
            key_in=row["key_in"],
        )

    def principal(self, actor: str) -> str:
        return f"bot:{self.bot_id}" if self.mode == "shared" else f"person:{actor}"


def setting(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return None if row is None else json.loads(row["value"])


def set_setting(tx: sqlite3.Connection, key: str, value: Mapping[str, Any] | str) -> None:
    tx.execute(
        "INSERT INTO settings(key, value) VALUES (?,?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, canonical(value)),
    )


def drop_setting(tx: sqlite3.Connection, key: str) -> None:
    tx.execute("DELETE FROM settings WHERE key = ?", (key,))


# --- People and bots ------------------------------------------------------------------------------


def role(conn: sqlite3.Connection, bot_id: str, person: str) -> Role | None:
    """The person at this computer, who is also the operator of a server, is an admin of all."""
    if person == LOCAL_OWNER:
        return "admin"
    row = conn.execute(
        "SELECT role FROM bot_members WHERE bot_id = ? AND person = ?", (bot_id, person)
    ).fetchone()
    return None if row is None else cast(Role, row["role"])


def bot(conn: sqlite3.Connection, bot_id: str, person: str) -> sqlite3.Row:
    row: sqlite3.Row | None = conn.execute("SELECT * FROM bots WHERE id = ?", (bot_id,)).fetchone()
    if row is None or role(conn, bot_id, person) is None:
        raise NotFound("bot")
    return row


def need_admin(conn: sqlite3.Connection, bot_id: str, person: str) -> sqlite3.Row:
    row = bot(conn, bot_id, person)
    if role(conn, bot_id, person) != "admin":
        raise Refused(f"Only an admin of {row['name']} can do that.")
    return row


def admins(conn: sqlite3.Connection, bot_id: str) -> list[str]:
    rows = conn.execute(
        "SELECT person FROM bot_members WHERE bot_id = ? AND role = 'admin' ORDER BY rowid",
        (bot_id,),
    )
    return [r["person"] for r in rows]


def name_of(conn: sqlite3.Connection, person: str) -> str:
    row = conn.execute("SELECT name FROM people WHERE id = ?", (person,)).fetchone()
    return str(row["name"]) if row else person


def link(conn: sqlite3.Connection, connection_id: str) -> Link:
    row = conn.execute(
        "SELECT * FROM connections WHERE id = ? AND status <> 'removed'", (connection_id,)
    ).fetchone()
    if row is None:
        raise NotFound("connection")
    return Link.of(row)


def link_for(conn: sqlite3.Connection, connection_id: str, person: str) -> Link:
    found = link(conn, connection_id)
    if role(conn, found.bot_id, person) is None:
        raise NotFound("connection")
    return found


def link_to_change(conn: sqlite3.Connection, connection_id: str, person: str) -> Link:
    found = link_for(conn, connection_id, person)
    need_admin(conn, found.bot_id, person)
    return found


# --- Sign-ins -------------------------------------------------------------------------------------


def usable(conn: sqlite3.Connection, held: Link, actor: str) -> sqlite3.Row | None:
    """The sign-in a call by `actor` must use, or None. There is no other way to one (R13)."""
    row: sqlite3.Row | None = conn.execute(
        "SELECT s.* FROM sign_ins s JOIN grants g ON g.sign_in_id = s.id"
        " WHERE g.connection_id = ? AND g.epoch = ? AND s.principal = ? AND s.url = ?"
        " AND s.client_id = ? AND s.auth = ? AND s.ended_at IS NULL",
        (held.id, held.epoch, held.principal(actor), held.url, held.client_id or "", held.auth),
    ).fetchone()
    return row


def existing(conn: sqlite3.Connection, held: Link, principal: str) -> sqlite3.Row | None:
    """A live sign-in of this principal at this server, also when it is for another connection."""
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM sign_ins WHERE principal = ? AND url = ? AND client_id = ? AND auth = ?"
        " AND ended_at IS NULL",
        (principal, held.url, held.client_id or "", held.auth),
    ).fetchone()
    return row


def record_sign_in(
    tx: sqlite3.Connection,
    held: Link,
    principal: str,
    made_by: str,
    *,
    scopes: tuple[str, ...],
    account: str | None,
    over: str | None = None,
) -> str:
    """A new sign-in for this connection. It takes the place of the one before, also for the other
    connections that used that. `over` is the sign-in whose other account the person agreed to
    leave; without that agreement this raises `AnotherAccount`."""
    before = existing(tx, held, principal)
    if before is not None and before["account"] != account and before["id"] != over:
        raise AnotherAccount(before)
    sign_in_id = new_id("sign")
    if before is not None:
        tx.execute(
            "UPDATE sign_ins SET ended_at = ?, ended_why = ? WHERE id = ?",
            (now(), "Signed in again.", before["id"]),
        )
        vault.drop(tx, f"key/{before['id']}")
    tx.execute(
        "INSERT INTO sign_ins(id, principal, url, client_id, auth, account, scopes, made_by,"
        " made_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            sign_in_id,
            principal,
            held.url,
            held.client_id or "",
            held.auth,
            account,
            canonical(list(scopes)),
            made_by,
            now(),
        ),
    )
    if before is not None:
        tx.execute(
            "UPDATE grants SET sign_in_id = ? WHERE sign_in_id = ?", (sign_in_id, before["id"])
        )
    grant(tx, held, sign_in_id)
    return sign_in_id


def grant(tx: sqlite3.Connection, held: Link, sign_in_id: str) -> None:
    tx.execute(
        "INSERT INTO grants(connection_id, sign_in_id, epoch, granted_at) VALUES (?,?,?,?)"
        " ON CONFLICT DO UPDATE SET epoch = excluded.epoch, granted_at = excluded.granted_at",
        (held.id, sign_in_id, held.epoch, now()),
    )


def end_sign_in(
    tx: sqlite3.Connection, store: Vault, held: Link, sign_in_id: str, why: str
) -> None:
    """Nothing can use it from here on. What is needed to revoke it at the service is put aside,
    encrypted, for at most a day: see `signin.revoke_ended`. `held` is a connection that used it."""
    row = tx.execute(
        "SELECT * FROM sign_ins WHERE id = ? AND ended_at IS NULL", (sign_in_id,)
    ).fetchone()
    if row is None:
        return
    tx.execute(
        "UPDATE sign_ins SET ended_at = ?, ended_why = ? WHERE id = ?", (now(), why, sign_in_id)
    )
    tx.execute("DELETE FROM grants WHERE sign_in_id = ?", (sign_in_id,))
    vault.drop(tx, f"key/{sign_in_id}")
    if row["auth"] == "oauth":
        key = vault.tokens_id(row["principal"], row["url"], row["client_id"])
        put_aside(tx, store, key, held.id)


# --- Tokens ---------------------------------------------------------------------------------------
# `key` is always the id of a token row: see `vault.tokens_id`.


def put_aside(tx: sqlite3.Connection, store: Vault, key: str, connection_id: str | None) -> None:
    """End these tokens. `connection_id` is one whose app they were given to, if it has its own."""
    record, renewed = store.get(tx, key), store.get(tx, vault.RENEWED + key)
    vault.drop(tx, key)
    vault.drop(tx, vault.RENEWED + key)
    if record is None:
        return
    value = json.loads(record)
    if renewed is not None:
        value["tokens"] = json.loads(renewed)
    _to_revoke(tx, store, value, store.get(tx, f"client/{connection_id}"))


def _to_revoke(
    tx: sqlite3.Connection, store: Vault, value: Mapping[str, Any], app: str | None
) -> None:
    at = value["context"]
    old = {"url": at["server_url"], "principal": at["user_id"], "record": json.dumps(value)}
    store.put(
        tx,
        f"revoke/{new_id('old')}",
        canonical({**old, "app": app}),
        expires_at=stamp(datetime.now(UTC) + _KEEP_REVOKING),
    )


def retire(
    tx: sqlite3.Connection, store: Vault, key: str, beside: str, connection_id: str | None
) -> None:
    """End these tokens, but not those in row `beside`, which are for the same account. If both are
    of one client, a service may end the two together, so then the old ones are only forgotten."""
    ours, theirs = (_client_id(_tokens(tx, store, row)) for row in (key, beside))
    if ours is not None and ours == theirs:
        vault.drop(tx, key)
        vault.drop(tx, vault.RENEWED + key)
    else:
        put_aside(tx, store, key, connection_id)


def _tokens(tx: sqlite3.Connection, store: Vault, key: str) -> dict[str, Any]:
    return json.loads(store.get(tx, key) or "{}").get("tokens") or {}


def _client_id(tokens: Mapping[str, Any]) -> str | None:
    return (tokens.get("client") or {}).get("client_id")


def move_tokens(tx: sqlite3.Connection, store: Vault, held: Link, principal: str, key: str) -> None:
    """From the row of a sign-in attempt to the one that calls use. That has to be free."""
    record = store.get(tx, key)
    if record is None:
        raise Refused("The service took the sign-in back at once. Start again.")
    account = held.client_id or ""
    store.put(tx, vault.tokens_id(principal, held.url, account), vault.for_account(record, account))
    vault.drop(tx, key)


def keep_renewed(
    tx: sqlite3.Connection,
    store: Vault,
    at: AuthContext,
    old: Tokens,
    renewed: Tokens,
    connection_id: str,
) -> None:
    """A refresh gave `renewed` in place of `old`. If those were ended meanwhile, so are the new
    ones, which nobody else knows about."""
    key = vault.tokens_id(at.user_id, at.server_url, at.account or "")
    now_there = _tokens(tx, store, key)
    if now_there.get("access_token") == old.access_token:
        store.put(tx, vault.RENEWED + key, renewed.model_dump_json())
    elif renewed.client is None or renewed.client.client_id != _client_id(now_there):
        context = {"server_url": at.server_url, "user_id": at.user_id, "account": at.account}
        value = {"context": context, "tokens": json.loads(renewed.model_dump_json())}
        _to_revoke(tx, store, value, store.get(tx, f"client/{connection_id}"))


def release(
    tx: sqlite3.Connection, store: Vault, held: Link, why: str, principal: str | None = None
) -> None:
    """This connection stops using its sign-ins (or only this principal's). Those that no other
    connection uses are ended."""
    rows = tx.execute(
        "SELECT s.id FROM grants g JOIN sign_ins s ON s.id = g.sign_in_id"
        " WHERE g.connection_id = ? AND (? IS NULL OR s.principal = ?)",
        (held.id, principal, principal),
    ).fetchall()
    for row in rows:
        tx.execute(
            "DELETE FROM grants WHERE connection_id = ? AND sign_in_id = ?", (held.id, row["id"])
        )
        if not tx.execute("SELECT 1 FROM grants WHERE sign_in_id = ?", (row["id"],)).fetchone():
            end_sign_in(tx, store, held, row["id"], why)


# --- Calls ----------------------------------------------------------------------------------------


def end_call(
    tx: sqlite3.Connection, call: sqlite3.Row, status: str, detail: str, text: str
) -> bool:
    """The last change to a call. `text` is what the engine is told. False if it had ended."""
    done = tx.execute(
        "UPDATE calls SET status = ?, detail = ?, ended_at = ? WHERE id = ? AND ended_at IS NULL",
        (status, detail[:500], now(), call["id"]),
    )
    if done.rowcount == 0:
        return False
    # The arguments stay readable in the record, cleaned. The exact ones are not needed any more.
    vault.drop(tx, f"args/{call['id']}")
    vault.drop(tx, f"challenge/{call['id']}")
    before = setting(tx, RESULT + call["id"]) or {"parked": False}
    set_setting(tx, RESULT + call["id"], {**before, "text": text, "ok": status == "ok"})
    emit(
        tx,
        call["actor"],
        "connection.call",
        {"call": call["id"], "tool": call["tool"], "status": status, "detail": detail[:500]},
        task_id=call["task_id"],
        chat_id=call["chat_id"],
        run_id=call["run_id"],
    )
    return True


def cancel_calls(tx: sqlite3.Connection, where: str, values: tuple[object, ...], why: str) -> None:
    """End the calls that were not sent yet. One that was sent has to say itself how it went."""
    rows = tx.execute(
        f"SELECT * FROM calls WHERE ended_at IS NULL AND sent_at IS NULL AND {where}",  # noqa: S608
        values,
    ).fetchall()
    for row in rows:
        end_call(tx, row, "cancelled", why, f"This call was not made. {why}")


def own_folder(home: Home, connection_id: str) -> Path:
    """Where the program of a connection starts, and what it takes for the person's home."""
    return home.path / "programs" / connection_id


def changed(tx: sqlite3.Connection, held: Link, why: str) -> None:
    """After a new epoch, or a removal: nothing of the old setting goes on."""
    cancel_calls(tx, "connection_id = ?", (held.id,), why)
    for prefix in (ASK, FLOW):
        tx.execute(
            "DELETE FROM settings WHERE substr(key, 1, ?) = ?"
            " AND json_extract(value, '$.connection') = ?",
            (len(prefix), prefix, held.id),
        )
    # What it fetched is not handed out again: results that wait, and texts that can be recalled.
    tx.execute(
        "DELETE FROM settings WHERE key IN"
        " (SELECT ? || id FROM calls WHERE connection_id = ? AND status IN ('ok','error'))",
        (RESULT, held.id),
    )
    tx.execute(
        "DELETE FROM blob_refs WHERE substr(tool, 1, ?) = ? AND scope IN"
        " (SELECT coalesce(task_id, chat_id) FROM calls WHERE connection_id = ?)",
        (len(held.name) + 2, f"{held.name}__", held.id),
    )
    tx.execute(
        "UPDATE chats SET engine_session = NULL WHERE id IN"
        " (SELECT chat_id FROM calls WHERE connection_id = ?)",
        (held.id,),
    )
    set_setting(tx, CHANGED + held.id, {"why": why})
