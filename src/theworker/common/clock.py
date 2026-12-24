"""Each part's time: real time plus the offset the lab has set in that part's database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from theworker.common.db import Conn


def now(conn: Conn) -> datetime:
    row = conn.execute("SELECT offset_seconds FROM lab_clock").fetchone()
    offset = row["offset_seconds"] if row else 0
    return datetime.now(UTC) + timedelta(seconds=offset)


def advance(conn: Conn, seconds: int) -> datetime:
    if seconds < 0:
        raise ValueError("the lab clock only moves forward")
    conn.execute("UPDATE lab_clock SET offset_seconds = offset_seconds + %s", (seconds,))
    return now(conn)
