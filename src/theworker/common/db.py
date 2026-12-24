"""Synchronous Postgres access. Async psycopg does not run on Windows' default event loop."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

Row = dict[str, Any]
Conn = psycopg.Connection[Row]
Pool = ConnectionPool[Conn]

COMMON_SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_clock (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    offset_seconds bigint NOT NULL DEFAULT 0
);
INSERT INTO lab_clock DEFAULT VALUES ON CONFLICT DO NOTHING;
"""


def pool(url: str, max_size: int = 8) -> Pool:
    return ConnectionPool(
        url,
        connection_class=psycopg.Connection[Row],
        kwargs={"row_factory": dict_row},
        min_size=1,
        max_size=max_size,
        open=True,
    )


def migrate(conn: Conn, schema_file: Path) -> None:
    """Schemas are written to be safe to apply again."""
    conn.execute(COMMON_SCHEMA)
    conn.execute(schema_file.read_bytes())
    conn.commit()
