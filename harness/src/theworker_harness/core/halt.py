"""The one signal that ends work, wherever it runs.

`worker stop` writes it to the database. Each process that runs something for this data folder looks
at it: `worker up`, `tick`, `do`, `chat` and `web`. What is cancelled ends its own children, so
nobody has to know who started what.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Coroutine
from datetime import datetime
from typing import Any, Literal

from ..home import Home
from ..store.db import parse_time

State = Literal["on", "paused", "stopped"]
STATE = "work.state"
SINCE = "work.since"
LOOK_S = 0.5


def read(conn: sqlite3.Connection) -> tuple[State, datetime | None]:
    """The state, and since when if it is not "on"."""
    rows = conn.execute("SELECT key, value FROM settings WHERE key IN (?, ?)", (STATE, SINCE))
    found = {r["key"]: r["value"] for r in rows}
    if STATE not in found:
        return "on", None
    return found[STATE], parse_time(found[SINCE])


def state(home: Home) -> State:
    return read(home.db.read())[0]


async def until_stopped(home: Home, job: Coroutine[Any, Any, None]) -> bool:
    """Run it, and cancel it when the person stops all work, also from another process. Returns
    whether it ran to its end."""
    running = asyncio.create_task(job)
    try:
        while not running.done():
            await asyncio.wait({running}, timeout=LOOK_S)
            if not running.done() and _stopped(home):
                running.cancel()
                await asyncio.wait({running})
    finally:
        if not running.done():
            running.cancel()
            await asyncio.wait({running})
    if running.cancelled():
        return False
    running.result()
    return True


def _stopped(home: Home) -> bool:
    try:
        return state(home) == "stopped"
    except sqlite3.OperationalError:  # busy: the next look tells
        return False
