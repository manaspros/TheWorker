"""One SQLite file. Writers take the lock up front, so a transaction never fails half way."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import rfc8785

SCHEMA_VERSION = 2  # raise it with every change of schema.sql
BUSY_MS = 15_000


def now() -> str:
    return stamp(datetime.now(UTC))


def stamp(moment: datetime) -> str:
    """Fixed-width UTC text, so that comparing text compares time."""
    if moment.tzinfo is None:
        raise ValueError("a time needs a time zone")
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def canonical(value: Any) -> str:
    return rfc8785.dumps(value).decode()


def wal_is_safe(version: tuple[int, int, int] = sqlite3.sqlite_version_info) -> bool:
    """SQLite before 3.51.3 can corrupt a WAL database in a rare race (https://sqlite.org/wal.html)."""
    return version >= (3, 51, 3)


class Db:
    """Each thread has its own connection. `tx()` writes; `read()` only reads."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._local = threading.local()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._create()

    def _connection(self) -> sqlite3.Connection:
        found: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if found is None:
            found = sqlite3.connect(self.path, isolation_level=None, timeout=BUSY_MS / 1000)
            found.row_factory = sqlite3.Row
            found.execute(f"PRAGMA busy_timeout={BUSY_MS}")
            found.execute("PRAGMA foreign_keys=ON")
            found.execute("PRAGMA recursive_triggers=ON")
            found.execute("PRAGMA synchronous=FULL")
            self._local.conn = found
        return found

    def _create(self) -> None:
        conn = self._connection()
        conn.execute(f"PRAGMA journal_mode={'WAL' if wal_is_safe() else 'DELETE'}")
        with self.tx() as tx:
            version = tx.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            if version != 0:
                raise RuntimeError(
                    f"{self.path} was made by another version of the harness"
                    f" (data version {version}, this one needs {SCHEMA_VERSION})."
                    " Move that file away to start fresh, or use the version that made it."
                )
            for statement in _statements(
                files(__package__).joinpath("schema.sql").read_text("utf-8")
            ):
                tx.execute(statement)
            tx.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connection()
        if conn.in_transaction:
            raise RuntimeError("a transaction is already open; pass its connection down")
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    def read(self) -> sqlite3.Connection:
        return self._connection()

    def close(self) -> None:
        """Closes this thread's connection."""
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None


def _statements(script: str) -> Iterator[str]:
    """Split on complete statements, so that everything runs inside one transaction."""
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""
    if part.strip():
        raise ValueError("the schema ends in the middle of a statement")
