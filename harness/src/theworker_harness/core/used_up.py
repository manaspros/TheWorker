"""What forgotten work used stays counted, or a limit could be passed: spend, forget, spend again.

Kept are bare amounts: tokens, money, the engine, whose limit pays, and the day. No text and no id
of what was forgotten. The time is the last midnight before it, here or in UTC, as the limits of a
day begin at one of the two. A question of a task that is still here keeps its time and that task,
whose own limits pay for it. When that task is forgotten too, both go.

What a trial of a cheaper model may lose is counted in `choices.keep_what_was_used`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from datetime import UTC

from ..home import LOCAL_OWNER
from ..store.db import parse_time, stamp
from . import asks as questions
from . import caps

_TOKENS = (
    "coalesce(json_extract(usage, '$.input_tokens'), 0)"
    " + coalesce(json_extract(usage, '$.output_tokens'), 0)"
)


def keep(
    tx: sqlite3.Connection,
    runs: Collection[str],
    asks: Collection[str],
    tasks: Collection[str],
    people: Collection[str],
) -> None:
    """Before these are deleted, in the same transaction."""

    def whose(owner: str | None) -> str | None:
        """The person at this computer is still there after "forget me"."""
        return None if owner in people and owner != LOCAL_OWNER else owner

    for run in sorted(runs):
        row = tx.execute(
            f"SELECT started_at AS at, engine, {_TOKENS} AS tokens, cost_microusd AS cost,"  # noqa: S608
            " coalesce(json_extract(usage, '$.known'), 1) AS known,"
            " (SELECT owner FROM tasks WHERE id = task_id UNION ALL"
            "  SELECT owner FROM chats WHERE id = chat_id) AS owner FROM runs WHERE id = ?",
            (run,),
        ).fetchone()
        if row["tokens"] or row["cost"] != 0:
            _add(tx, "run", row, _midnight(row["at"]), whose(row["owner"]))
    for ask in sorted(asks):
        row = tx.execute(
            f"SELECT created_at AS at, engine, {_TOKENS} AS tokens, cost_microusd AS cost,"  # noqa: S608
            " coalesce(json_extract(usage, '$.known'), 0) AS known, owner, outside, task_id,"
            f" way IS 'copy' AS copy, {questions.MOST_TOKENS_OF} AS most_tokens,"
            f" {questions.MOST_OF} AS most"
            " FROM asks a WHERE id = ? AND engine IS NOT NULL",
            (ask,),
        ).fetchone()
        if row is None:
            continue  # no model was started
        pays = None if row["task_id"] in tasks else row["task_id"]
        at = row["at"] if pays else _midnight(row["at"])
        more = (row["outside"], row["copy"], row["most_tokens"], row["most"], pays)
        _add(tx, "ask", row, at, whose(row["owner"]), more)
    for task in tasks:
        for row in tx.execute(
            "SELECT rowid, at FROM forgotten_use WHERE task_id = ?", (task,)
        ).fetchall():
            tx.execute(
                "UPDATE forgotten_use SET task_id = NULL, at = ? WHERE rowid = ?",
                (_midnight(row["at"]), row["rowid"]),
            )
    for person in people:
        if whose(person) is None:
            tx.execute("UPDATE forgotten_use SET owner = NULL WHERE owner = ?", (person,))


def _add(
    tx: sqlite3.Connection,
    what: str,
    row: sqlite3.Row,
    at: str,
    owner: str | None,
    of_a_question: tuple[object, ...] = (0, 0, None, None, None),
) -> None:
    tx.execute(
        "INSERT INTO forgotten_use VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (what, at, owner, row["engine"], row["tokens"], row["known"], row["cost"], *of_a_question),
    )


def _midnight(at: str) -> str:
    """Both kinds of day that hold this moment hold the later one of their two midnights."""
    moment = parse_time(at)
    there = moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(stamp(caps.day(moment)[0]), stamp(there))
