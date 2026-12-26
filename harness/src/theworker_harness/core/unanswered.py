"""Chat messages that wait because the provider does not answer (R17).

A message is kept when its provider refused before it gave any answer. The person is told at once.
The harness answers when the pause ends, once for all that wait in a chat, in their order. A chat
with waiting messages also takes its turn to try, so a pause ends without tasks too.

The person can withdraw a message until it is answered. After 24 hours it is not answered by itself
any more, because an old question may not be meant any more, and the chat says so.

What waits is a row in `settings` for each chat. chat.py changes it in the transaction that stores
the reply, so a message is answered or waits, never both.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Literal

from ..engines.refusal import Why
from ..home import LOCAL_OWNER, Home
from ..store.db import canonical, parse_time, stamp
from ..store.events import emit
from ..types import Access
from . import clock, life, pauses

KEPT_FOR = timedelta(hours=24)
TRY_AGAIN = timedelta(minutes=5)  # after something other than the provider was in the way
MAX_CUTS = 2

Row = sqlite3.Row | dict[str, Any]
_KEY = "chat.waits."
_WHAT_IS_WRONG: dict[str, str] = {
    "down": "{who} does not answer at the moment.",
    "limited": "A limit of {who} is reached.",
    "money": "{who} has no credit left, or reached a spending limit. {fixer} to add credit or"
    " raise that limit.",
    "key": "{who} refused the key or the sign-in. {fixer} to put that right{hint}.",
}


@dataclass(frozen=True)
class Kept:
    """The waiting messages of one chat."""

    messages: dict[str, str]  # id to the time it was written, in their order
    access: Access  # what the person allowed with the last one
    why: Why
    run: str | None = None  # the run that is answering them in the background
    cuts: int = 0  # such runs that were cut off
    not_before: str | None = None
    problem: str = ""  # said once: what else is in the way


@dataclass(frozen=True)
class Waiting:
    """For the page and the command line."""

    messages: tuple[str, ...]  # ids, in the order they were written
    why: Why
    text: str  # what is wrong, what happens, and what the person has to do
    since: datetime
    until: datetime  # the first of them is not answered by itself after this
    next_try: datetime | None  # None: now, or it is being answered
    next_try_by: Literal["provider", "us"] | None  # who named that time
    answering: bool


def read(conn: sqlite3.Connection, chat_id: str) -> Kept | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_KEY + chat_id,)).fetchone()
    if row is None:
        return None
    value = json.loads(row["value"])
    return Kept(**value | {"messages": dict(value["messages"])})


def write(tx: sqlite3.Connection, chat_id: str, kept: Kept | None) -> None:
    if kept is None or not kept.messages:
        tx.execute("DELETE FROM settings WHERE key = ?", (_KEY + chat_id,))
        return
    tx.execute(
        "INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)",
        (_KEY + chat_id, canonical(asdict(kept) | {"messages": list(kept.messages.items())})),
    )


def show(conn: sqlite3.Connection, chat: Row) -> Waiting | None:
    kept = read(conn, chat["id"])
    if kept is None:
        return None
    since = parse_time(next(iter(kept.messages.values())))
    pause = pauses.find(conn, pauses.name_of(chat["engine"], chat["model"]))
    times = [parse_time(kept.not_before)] if kept.not_before else []
    times += [pause.probe_at] if pause else []
    later = max(times, default=None)
    if kept.run is not None or (later and later <= clock.now()):
        later = None
    theirs = pause is not None and pause.probe_at == later and pause.probe_by == "provider"
    return Waiting(
        messages=tuple(kept.messages),
        why=kept.why,
        text=text(chat, kept.why, len(kept.messages)),
        since=since,
        until=since + KEPT_FOR,
        next_try=later,
        next_try_by=("provider" if theirs else "us") if later else None,
        answering=kept.run is not None,
    )


def text(chat: Row, why: Why, count: int = 1) -> str:
    here = chat["owner"] == LOCAL_OWNER
    wrong = _WHAT_IS_WRONG[why].format(
        who=pauses.name_of(chat["engine"], chat["model"]) if here else "The model",
        fixer="You have" if here else "The person who runs this server has",
        hint=" (`worker doctor` shows how it is set up)" if here else "",
    )
    yours = "Your message is" if count == 1 else f"Your {count} messages are"
    if why in ("money", "key"):
        wrong += " It is tried again every hour, and each time you write here."
    return (
        f"{wrong} {yours} kept. The answer comes by itself when it answers again, within"
        f" {KEPT_FOR.total_seconds() / 3600:.0f} hours. You can withdraw what you wrote until then."
    )


# --- What changes it ------------------------------------------------------------------------------


def keep(
    tx: sqlite3.Connection, chat: Row, message: str | None, access: Access, why: Why
) -> str | None:
    """The provider refused. Returns what the person must be told, or None if they know it."""
    old = read(tx, chat["id"])
    messages = dict(old.messages) if old else {}
    if message is not None:
        messages[message] = clock.stamp()
    if not messages:
        return None
    kept = Kept(messages, access if message or old is None else old.access, why)
    write(tx, chat["id"], replace(kept, cuts=old.cuts if old else 0))
    if message is None and old is not None and old.why == why:
        return None
    emit(tx, chat["owner"], "chat.waits", _data(kept), chat_id=chat["id"])
    return text(chat, why, len(messages))


def cut_off(tx: sqlite3.Connection, chat_id: str, owner: str, kept: Kept) -> None:
    """The background answer ended with its process. It is tried again, but not for ever."""
    if kept.cuts + 1 < MAX_CUTS:
        write(tx, chat_id, replace(kept, run=None, cuts=kept.cuts + 1))
        return
    said = "The answer to what you wrote was cut off twice, so it is not tried again by itself."
    give_up(tx, chat_id, owner, kept, f"{said} Send your message again if you still want one.")


def in_the_way(tx: sqlite3.Connection, chat_id: str, owner: str, problem: str) -> None:
    """Something other than the provider prevents the answer, such as a cap. Said once."""
    kept = read(tx, chat_id)
    if kept is None:
        return
    if not kept.problem:
        life.say(tx, owner, "harness", f"Your message still waits. {problem}", chat_id=chat_id)
    later = stamp(clock.now() + TRY_AGAIN)
    write(tx, chat_id, replace(kept, run=None, not_before=later, problem=problem))


def give_up(tx: sqlite3.Connection, chat_id: str, owner: str, kept: Kept, said: str) -> None:
    write(tx, chat_id, None)
    emit(tx, owner, "chat.gave_up", _data(kept), chat_id=chat_id)
    life.say(tx, owner, "harness", said, chat_id=chat_id)


def drop_old(tx: sqlite3.Connection, chat_id: str, owner: str) -> None:
    kept, oldest = read(tx, chat_id), stamp(clock.now() - KEPT_FOR)
    if kept is None or kept.run is not None:
        return
    old = {m: at for m, at in kept.messages.items() if at <= oldest}
    if not old:
        return
    write(
        tx, chat_id, replace(kept, messages={m: a for m, a in kept.messages.items() if a > oldest})
    )
    emit(tx, owner, "chat.gave_up", _data(replace(kept, messages=old)), chat_id=chat_id)
    first = " ".join(texts(tx, old)[0].split())
    what = f'"{first[:60]}{"..." if len(first) > 60 else ""}"'
    more = f" and {len(old) - 1} more" if len(old) > 1 else ""
    said = (
        f"There was no answer for 24 hours, so your message {what}{more} is not answered by itself"
        " any more. Send it again if you still want an answer."
    )
    life.say(tx, owner, "harness", said, chat_id=chat_id)


def drop_all_old(home: Home) -> None:
    for chat_id, owner in _chats(home.db.read()):
        with home.db.tx() as tx:
            drop_old(tx, chat_id, owner)


# --- What is due ----------------------------------------------------------------------------------


def due(home: Home) -> list[tuple[str, str]]:
    """(chat, owner) of what can be answered or tried now, the one that waits longest first."""
    conn, now, found = home.db.read(), clock.stamp(), []
    for chat_id, owner in _chats(conn):
        kept = read(conn, chat_id)
        chat = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if kept is None or (kept.not_before and kept.not_before > now):
            continue
        if pauses.holds(conn, pauses.name_of(chat["engine"], chat["model"])):
            continue
        busy = "SELECT 1 FROM runs WHERE chat_id = ? AND status = 'running'"
        if conn.execute(busy, (chat_id,)).fetchone() is None:
            found.append((next(iter(kept.messages.values())), chat_id, owner))
    return [(chat_id, owner) for _, chat_id, owner in sorted(found)]


def next_tries(home: Home) -> list[datetime]:
    """When each chat that waits is answered or tried next, if nothing else gets in between."""
    conn, found = home.db.read(), []
    for chat_id, _ in _chats(conn):
        kept = read(conn, chat_id)
        chat = conn.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        shown = show(conn, chat)
        if kept is not None and kept.run is None and shown is not None:
            found.append(shown.next_try or clock.now())
    return found


def texts(conn: sqlite3.Connection, messages: dict[str, str]) -> list[str]:
    """What the person wrote, in their order."""
    marks = ",".join("?" * len(messages))
    rows = conn.execute(
        f"SELECT text FROM messages WHERE id IN ({marks}) ORDER BY rowid",  # noqa: S608
        tuple(messages),
    )
    return [r["text"] for r in rows]


def asked(waiting: list[str], new: str | None) -> str | None:
    """What the engine is asked: one answer to all that wait."""
    every = [*waiting, *([new] if new is not None else [])]
    if len(every) < 2:
        return every[0] if every else None
    numbered = "\n\n".join(f"{n}. {text}" for n, text in enumerate(every, 1))
    return (
        f"I wrote these {len(every)} messages while you could not be reached. Give one answer to"
        f" all of them.\n\n{numbered}"
    )


def _chats(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT c.id, c.owner FROM settings s JOIN chats c ON c.id = substr(s.key, ?)"
        " WHERE s.key > ? AND s.key < ?",
        (len(_KEY) + 1, _KEY, _KEY + "~"),
    )
    return [(r["id"], r["owner"]) for r in rows]


def _data(kept: Kept) -> dict[str, object]:
    return {"messages": list(kept.messages), "why": kept.why}
