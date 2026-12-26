"""Tasks and chats of a bot, and what they wait for at a connection.

`connect.broker` knows calls. This knows what a call means for the task or chat that made it: a
task waits while a person has to sign in or approve, and goes on with the result; a chat goes on
by itself; and when a connection was changed, work that used it starts again with a fresh context.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping
from datetime import timedelta

from ..codemode import run as codemode
from ..codemode import store as programs
from ..connect import bots, broker, rows, signin
from ..home import Home
from ..types import Engine
from . import chat, clock, halt, life
from .errors import CoreError
from .life import On, Task

REMIND = timedelta(hours=72)
GONE = "Its owner is not a member of its bot any more."
_log = logging.getLogger(__name__)


def blocked(tx: sqlite3.Connection, task: Task) -> On | None:
    """Before a run: a bot that is off is waited for."""
    why = task.bot_id and bots.barred(tx, task.bot_id, task.owner)
    return On("event", why) if why else None


def left(conn: sqlite3.Connection, task: Task) -> bool:
    """Whether the task's owner is no longer a member of its bot. Then it ends (R13)."""
    return task.bot_id is not None and rows.role(conn, task.bot_id, task.owner) is None


def waits(conn: sqlite3.Connection, task: Task) -> On | None:
    """What a person has to do before the calls of this task can be made."""
    calls = broker.open_calls(conn, task.id)
    if not calls:
        if programs.live(conn, task.id):
            return On("connection", "A program of this task has not ended yet.")
        return None
    text = calls[0]["detail"] or "A call is being made."
    more = f" {len(calls) - 1} more calls wait too." if len(calls) > 1 else ""
    return On("connection", text + more)


async def step(home: Home, engines: Mapping[str, Engine]) -> None:
    """Make the calls that people have cleared, and let the work that waited for them go on."""
    for part in (_calls, _changed, _wake):
        try:
            await part(home)
        except sqlite3.OperationalError:
            _log.warning("the database is busy; looking at the connections again soon")
        except Exception:
            _log.exception("could not look after the connections")
    await _talk(home, engines)


async def _calls(home: Home) -> None:
    await broker.step(home, clock.now())


async def programs_go_on(home: Home) -> None:
    """Continue the programs whose call has ended, and wake what waited for them. A program may
    take minutes, so this runs beside the calls of others. Every process that continues programs
    comes through here: none starts while work is held, and a stop ends those that run."""
    try:
        if halt.state(home) != "on":
            return
        programs_ = codemode.go_on(home, lambda: _wake(home), lambda: halt.state(home) == "on")
        if await halt.until_stopped(home, programs_):
            await _wake(home)
    except sqlite3.OperationalError:
        _log.warning("the database is busy; the programs go on soon")
    except Exception:
        _log.exception("could not continue the programs")


async def _changed(home: Home) -> None:
    """A connection was changed or removed: every open task that used it looks at its work again."""
    size = len(rows.CHANGED)
    query = "SELECT key, json_extract(value, '$.why') AS why FROM settings WHERE substr(key,1,?)=?"
    if home.db.read().execute(query, (size, rows.CHANGED)).fetchone() is None:
        return
    with home.db.tx() as tx:
        for row in tx.execute(query, (size, rows.CHANGED)).fetchall():
            for task in life.select(
                tx,
                f"t.status IN {life.OPEN}"  # noqa: S608
                " AND t.id IN (SELECT task_id FROM calls WHERE connection_id = ?)",
                (row["key"][size:],),
            ):
                life.say(tx, task.owner, "harness", row["why"], task_id=task.id)
                if task.status != "running":
                    life.wake(tx, task, row["why"])
            rows.drop_setting(tx, row["key"])


async def _wake(home: Home) -> None:
    where = (
        "t.status = 'waiting_on' AND t.waiting_kind = 'connection' AND NOT EXISTS"
        " (SELECT 1 FROM calls c WHERE c.task_id = t.id AND c.ended_at IS NULL)"
        " AND NOT EXISTS (SELECT 1 FROM programs p WHERE p.task_id = t.id AND p.ended_at IS NULL)"
    )
    if not life.select(home.db.read(), where, ()):
        return
    with home.db.tx() as tx:
        for task in life.select(tx, where, ()):
            if name := broker.nobody_came(tx, task.id):
                text = (
                    f"Nobody answered the request for {name} in {REMIND.days} days. Answer to let"
                    f" it ask again, or run `worker cancel {task.id[:12]}`."
                )
                life.wait_on(tx, task, On("person", text))
            else:
                life.wake(tx, task, "The call it waited for has ended.")


async def _talk(home: Home, engines: Mapping[str, Engine]) -> None:
    for chat_id, owner in broker.chats_to_tell(home.db.read()):
        try:
            async for _ in chat.go_on(home, engines, owner, chat_id):
                pass
        except CoreError as error:
            with home.db.tx() as tx:
                broker.news(tx, chat_id, run_id="none")  # not tried again before the person writes
                life.say(tx, owner, "harness", str(error), chat_id=chat_id)
        except sqlite3.OperationalError:
            _log.warning("the database is busy; the chat goes on soon")
        except Exception:
            _log.exception("a chat could not go on")


async def sweep(home: Home) -> None:
    """End the work of people who left a bot, and drop what nobody reads."""
    where = f"t.status IN {life.OPEN} AND t.bot_id IS NOT NULL"
    if any(left(home.db.read(), t) for t in life.select(home.db.read(), where, ())):
        with home.db.tx() as tx:
            for task in life.select(tx, where, ()):
                if left(tx, task):
                    life.close(tx, task, "cancelled", GONE)
    broker.tidy(home)


async def revoke(home: Home) -> None:
    """End sign-ins at the services too. Run it beside other work: a service may take its time."""
    try:
        await signin.revoke_ended(home)
    except sqlite3.OperationalError:
        _log.warning("the database is busy; ending sign-ins at their services later")
    except Exception:
        _log.exception("could not end sign-ins at their services")
