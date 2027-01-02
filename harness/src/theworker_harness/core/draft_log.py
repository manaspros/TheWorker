"""The runs that drafted goal cards, as the usage and the caps count them.

A drafting run belongs to no task and no chat, so it is not in `runs`: its start and its end are
two events, with the engine, the model and the counts and nothing of the request or the folder.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from ..store.db import stamp
from . import clock

STARTED = "draft.started"
ENDED = "draft.ended"
TIMEOUT_S = 600.0


def drafts(
    conn: sqlite3.Connection, start: str, end: str | None = None, owner: str | None = None
) -> list[sqlite3.Row]:
    """One row for each. One without an end is at work, until its time is over."""
    gone = stamp(clock.now() - timedelta(seconds=2 * TIMEOUT_S))
    return conn.execute(
        "SELECT s.at, json_extract(s.data, '$.engine') AS engine,"
        " json_extract(s.data, '$.model') AS model,"
        " e.seq IS NULL AND s.at > ? AS working,"
        " json_extract(e.data, '$.usage') AS usage,"
        " coalesce(json_extract(e.data, '$.usage.input_tokens'), 0)"
        "   + coalesce(json_extract(e.data, '$.usage.output_tokens'), 0) AS tokens,"
        " e.seq IS NOT NULL AND coalesce(json_extract(e.data, '$.usage.known'), 1) AS known,"
        " json_extract(e.data, '$.cost_microusd') AS cost"
        " FROM events s LEFT JOIN events e ON e.type = ? AND e.run_id = s.run_id"
        " WHERE s.type = ? AND s.at >= ? AND (? IS NULL OR s.at < ?)"
        " AND (? IS NULL OR s.owner = ?) ORDER BY s.seq",
        (gone, ENDED, STARTED, start, end, end, owner, owner),
    ).fetchall()
