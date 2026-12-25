"""Trials: an engine asks to see how its checks stand, before it stops.

The engine's tool only asks. The checks run in the process that holds the run, exactly where the
proof runs later: with the same environment, and stopped together with the run, also when the tool
was called through `worker mcp` in another process. The two meet in one row of `settings` per run.

A trial decides nothing. It leaves no proof, no count and no change to the task, and it never asks
the person or says what they answered.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

from ..home import Home
from ..store.db import canonical
from ..toolbox import MAX_TRIALS
from ..types import CheckResult
from . import contracts, tasks
from .errors import CoreError, Refused
from .life import Task

_KEY = "trial."
_POLL_S = 0.2
_LONGEST_S = 540.0  # Codex gives up on a tool call after 600 seconds
_NOT_NOW = "The checks cannot be tried here. They run when you stop."
_ENDING = "The run is ending, so the trial was stopped."
_log = logging.getLogger(__name__)


def ask(home: Home, task_id: str, run_id: str) -> str:
    """Wait in the engine's thread for one trial, and say how it went."""
    with home.db.tx() as tx:
        tasks.running(tx, task_id, run_id)
        state = _state(tx, run_id)
        if state is None:
            raise Refused(_NOT_NOW)
        if state["asked"] > state["answered"]:
            raise Refused("A trial is already running. Wait for its answer.")
        if state["asked"] >= MAX_TRIALS:
            raise Refused(
                f"All {MAX_TRIALS} trials of this run are used. The checks run when you stop."
            )
        number = state["asked"] + 1
        _save(tx, run_id, {**state, "asked": number})
    deadline = time.monotonic() + _LONGEST_S + 30
    while time.monotonic() < deadline:
        time.sleep(_POLL_S)
        with suppress(sqlite3.OperationalError):
            state = _state(home.db.read(), run_id)
            if state is None:
                raise Refused(_ENDING)
            if state["answered"] >= number:
                return f"Trial {number} of {MAX_TRIALS}.\n{state['answer']}"
            try:
                tasks.running(home.db.read(), task_id, run_id)
            except CoreError:
                raise Refused(_ENDING) from None
    raise Refused("The trial gave no answer. The checks run when you stop.")


@asynccontextmanager
async def offered(
    home: Home, run_id: str, current: Callable[[sqlite3.Connection], Task]
) -> AsyncIterator[None]:
    """While this is open, the run's engine can try the checks. Leaving it kills a running trial.

    `current` gives the task as it is now, and raises if this worker lost it.
    """
    with home.db.tx() as tx:
        tx.execute(
            "DELETE FROM settings WHERE key LIKE ? AND substr(key, ?) NOT IN"
            " (SELECT id FROM runs WHERE status = 'running')",
            (_KEY + "%", len(_KEY) + 1),
        )
        tx.execute(
            "INSERT INTO settings(key, value) VALUES (?,?)",
            (_KEY + run_id, canonical({"asked": 0, "answered": 0, "answer": ""})),
        )
    server = asyncio.create_task(_serve(home, run_id, current))
    try:
        yield
    finally:
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)
        with suppress(sqlite3.OperationalError), home.db.tx() as tx:
            tx.execute("DELETE FROM settings WHERE key = ?", (_KEY + run_id,))


async def _serve(home: Home, run_id: str, current: Callable[[sqlite3.Connection], Task]) -> None:
    while True:
        await asyncio.sleep(_POLL_S)
        try:
            state = _state(home.db.read(), run_id)
            if state is None or state["asked"] <= state["answered"]:
                continue
            answer = await _try(home, current(home.db.read()))
            with home.db.tx() as tx:
                current(tx)
                _save(tx, run_id, {**state, "answered": state["asked"], "answer": answer})
        except sqlite3.OperationalError:
            _log.warning("run %s: the database is busy", run_id)


async def _try(home: Home, task: Task) -> str:
    try:
        async with asyncio.timeout(_LONGEST_S):
            results = await contracts.trial(home, task)
    except TimeoutError:
        return (
            f"The checks take longer than {_LONGEST_S / 60:g} minutes, so the trial was stopped."
            " Do not try again. The harness runs them in full when you stop."
        )
    lines = [_line(result) for result in results]
    return "\n".join([*lines, "This is a trial. The harness checks again when you stop."])


def _line(result: CheckResult) -> str:
    status = "the person decides" if result.status == "needs_person" else result.status
    return f"[{result.kind}: {status}] {result.detail}"


def _state(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_KEY + run_id,)).fetchone()
    found: dict[str, Any] | None = json.loads(row["value"]) if row else None
    return found


def _save(tx: sqlite3.Connection, run_id: str, state: dict[str, Any]) -> None:
    tx.execute("UPDATE settings SET value = ? WHERE key = ?", (canonical(state), _KEY + run_id))
