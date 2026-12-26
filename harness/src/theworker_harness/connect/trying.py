"""Trying a service, and keeping what came of it (docs/BOT-SETUP.md, 4).

`check` asks whether it answers, signed in, and with which tools. `use` calls one tool that only
reads. A failure has a sentence for what happened and one for the next step.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, replace
from datetime import datetime

from ..home import Home
from ..store.db import new_id, now, parse_time
from . import broker, connections, rows, site
from .model import Refused, Stopped
from .rows import Link

_KEPT = 50  # of one connection
_MOST_CHARS = 16_000  # of a kept result

_NEXT = {
    "private": "On a server, only public addresses can be used.",
    "unreachable": "Look for a typing error in the address, and check your network.",
    "no_answer": "Try again later. If it stays so, ask those who run the service.",
    "no_service": "Most of these addresses end in /mcp. Trying it changes nothing.",
    "server": "Add a service with an address instead.",
    "not_approved": "Look at the command, and say yes to it if it is right.",
    "changed": "Look at the command again. Say yes only if you know why the file changed.",
    "not_prepared": "Prepare it again. If it stays so, look for another version of the package.",
    "missing_value": "Fill it in, then try again.",
    "not_found": "Look at the command again: the program was moved or removed.",
    "stopped": "Read what it wrote. Often a value is missing or wrong.",
    "service_error": "Read what it says, and change what you filled in.",
    "unknown": "This tool says that it only reads, so you can try it again.",
}


@dataclass(frozen=True)
class Trial:
    id: str
    connection_id: str
    person: str
    person_name: str
    tool: str | None  # None: only whether it answers
    passed: bool
    reason: str  # one word for code: ok, sign_in, no_service, and so on
    said: str  # what happened
    next: str | None  # what to do
    tools: int | None
    result: str | None  # only for the person who tried
    took_ms: int
    at: datetime
    current: bool  # False: the connection was changed since


@dataclass(frozen=True)
class _End:
    reason: str
    said: str
    next: str | None = None
    tools: int | None = None
    result: str | None = None
    call_id: str | None = None


async def check(home: Home, by: str, connection_id: str) -> Trial:
    """Reads the tools, as an admin, and notes how that went."""
    held = rows.link_to_change(home.db.read(), connection_id, by)
    began = time.monotonic()
    try:
        off = await connections.refresh_tools(home, by, held.id)
    except Refused as error:
        if error.__cause__ is None:
            raise
        end = _why(home, held, error.__cause__)
    else:
        end = _answered(home, held, by, len(off))
    return _keep(home, held, by, None, end, began)


async def use(home: Home, person: str, connection_id: str, tool: str, args: object) -> Trial:
    """One call of a tool that only reads. The result is kept for the person who asked."""
    held = rows.link_for(home.db.read(), connection_id, person)
    began = time.monotonic()
    done = await broker.attempt(home, person, held.id, tool, args)
    if done.status == "ok":
        end = _End("ok", f"{tool} answered.")
    elif done.why == "sign_in":
        end = _sign_in(held)
    elif done.status == "error" and done.why is None:
        end = _End("service_error", done.detail)
    elif done.status == "unknown":
        end = _End("unknown", "No answer came, so nobody knows whether it ran.")
    else:
        end = _End(done.why or "refused", done.detail)
    text = done.text
    if text and len(text) > _MOST_CHARS:
        text = f"{text[:_MOST_CHARS]}\n[{len(text) - _MOST_CHARS} characters left out]"
    end = replace(end, next=end.next or _NEXT.get(end.reason), result=text, call_id=done.call_id)
    return _keep(home, held, person, tool, end, began)


def list_(home: Home, person: str, connection_id: str, *, limit: int = 20) -> list[Trial]:
    """Newest first. Members of the bot see that others tried, and not what came back."""
    conn = home.db.read()
    held = rows.link_for(conn, connection_id, person)
    found = conn.execute(
        "SELECT t.*, p.name AS person_name FROM connection_tests t JOIN people p ON p.id = t.person"
        " WHERE t.connection_id = ? ORDER BY t.rowid DESC LIMIT ?",
        (held.id, limit),
    ).fetchall()
    return [_trial(r, held, person) for r in found]


def _answered(home: Home, held: Link, by: str, off: int) -> _End:
    conn = home.db.read()
    count = conn.execute(
        "SELECT count(*) FROM connection_tools WHERE connection_id = ?", (held.id,)
    ).fetchone()[0]
    if held.auth != "none" and rows.usable(conn, held, by) is None:
        return replace(_sign_in(held), tools=count)
    said = f"It answers, and offers {count} {'tool' if count == 1 else 'tools'}."
    if off:
        said += f" New or changed, and off until you look at them: {off}."
    return _End("ok", said, tools=count)


def _why(home: Home, held: Link, error: BaseException) -> _End:
    from . import wire

    reason = wire.reason(error)
    if reason == "sign_in":
        return _sign_in(held)
    if isinstance(error, Stopped):
        said, output = str(error), error.output
        if output:
            output = broker.cleaned(output, wire.in_use(home, held, None, None))
        return _End(reason, said, _NEXT.get(reason), result=output or None)
    host = site.host_of(held.url)
    words = {
        "private": f"{host} is an address in a private network, so it was not contacted.",
        "unreachable": f"There is no connection to {host}.",
        "no_answer": f"{host} did not answer in time.",
        "no_service": "There is something at this address, but no service for bots.",
    }
    return _End(reason, words.get(reason, f"{wire.plainly(error)}."), _NEXT.get(reason))


def _sign_in(held: Link) -> _End:
    if held.auth == "none":
        return _End(
            "sign_in",
            "It wants a sign-in, but it was added as a service without one.",
            "Remove it, and add it again with a sign-in or a key.",
        )
    if held.auth == "key":
        return _End(
            "sign_in", "It has no key, or does not take the one it has.", "Give it a new key."
        )
    whose = "the bot's account" if held.mode == "shared" else "your own account"
    return _End("sign_in", f"It wants a sign-in with {whose}.", "Sign in, then try again.")


def _keep(home: Home, held: Link, person: str, tool: str | None, end: _End, began: float) -> Trial:
    trial_id = new_id("test")
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO connection_tests(id, connection_id, epoch, person, tool, call_id, passed,"
            " reason, said, next, tools, result, took_ms, at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                trial_id,
                held.id,
                held.epoch,
                person,
                tool,
                end.call_id,
                int(end.reason == "ok"),
                end.reason,
                end.said,
                end.next,
                end.tools,
                end.result,
                int((time.monotonic() - began) * 1000),
                now(),
            ),
        )
        tx.execute(
            "DELETE FROM connection_tests WHERE connection_id = ?1 AND rowid NOT IN (SELECT rowid"
            " FROM connection_tests WHERE connection_id = ?1 ORDER BY rowid DESC LIMIT ?2)",
            (held.id, _KEPT),
        )
        row = tx.execute(
            "SELECT t.*, p.name AS person_name FROM connection_tests t"
            " JOIN people p ON p.id = t.person WHERE t.id = ?",
            (trial_id,),
        ).fetchone()
        return _trial(row, rows.link(tx, held.id), person)


def _trial(row: sqlite3.Row, held: Link, viewer: str) -> Trial:
    return Trial(
        id=row["id"],
        connection_id=row["connection_id"],
        person=row["person"],
        person_name=row["person_name"],
        tool=row["tool"],
        passed=bool(row["passed"]),
        reason=row["reason"],
        said=row["said"],
        next=row["next"],
        tools=row["tools"],
        result=row["result"] if row["person"] == viewer else None,
        took_ms=row["took_ms"],
        at=parse_time(row["at"]),
        current=row["epoch"] == held.epoch,
    )
