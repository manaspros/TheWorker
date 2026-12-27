"""One SQLite file. Writers take the lock up front, so a transaction never fails half way.

`schema.sql` is data version 5 and does not change any more. Each later version is one file,
`steps/<version>.sql`. New data runs them all and older data those it misses, in one transaction
and after a copy was made. So what a new version needs is written down once.
"""

from __future__ import annotations

import contextlib
import os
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

OLDEST = 5  # what schema.sql makes, and the oldest data that can be brought along
SCHEMA_VERSION = 10  # the newest file in steps/
BUSY_MS = 15_000
# How much of the file a connection keeps in memory: 2 MB by default. A server has dozens of helping
# threads with a connection each, and would grow by that much for each while its data grows.
_HELPER_KIB = 256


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
            # What is deleted is overwritten, so that it can be forgotten and not only not be found.
            found.execute("PRAGMA secure_delete=ON")
            if threading.current_thread() is not threading.main_thread():
                found.execute(f"PRAGMA cache_size=-{_HELPER_KIB}")
            self._local.conn = found
        return found

    def _create(self) -> None:
        conn = self._connection()
        conn.execute(f"PRAGMA journal_mode={'WAL' if wal_is_safe() else 'DELETE'}")
        with self.tx() as tx:
            version = tx.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    f"{self.path} was made by a newer version of TheWorker"
                    f" (data version {version}, this one knows {SCHEMA_VERSION})."
                    " Update TheWorker. Nothing was changed."
                )
            if version == 0:
                _run(tx, "schema.sql")
                version = OLDEST
            elif version < OLDEST:
                raise RuntimeError(
                    f"{self.path} is from an early version of TheWorker"
                    f" (data version {version}) that cannot be brought along."
                    " Move that file away to start fresh, or use the version that made it."
                )
            else:
                self._copy(version)
            try:
                tx.execute("PRAGMA defer_foreign_keys=ON")  # a step may put rows down in any order
                for step in range(version + 1, SCHEMA_VERSION + 1):
                    _run(tx, f"steps/{step}.sql")
                if tx.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError("some rows point to others that are not there")
            except sqlite3.Error as error:
                raise RuntimeError(
                    f"{self.path} could not be changed for this version ({error}). It is as it"
                    " was. Use the version that made it, and report this."
                ) from error
            tx.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def copy_of(self, version: int) -> Path:
        """Where the data of an older version is kept when this one changes it."""
        return self.path.with_name(f"{self.path.name}.version-{version}")

    def _copy(self, version: int) -> None:
        """Made while we hold the write lock, so nothing can come between it and the change. SQLite
        copies only through a connection that is not writing, so another one reads. The copy gets
        its name when it is whole."""
        kept = self.copy_of(version)
        part = kept.with_name(kept.name + ".part")
        try:
            part.unlink(missing_ok=True)
            os.close(os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with (
                contextlib.closing(sqlite3.connect(self.path)) as ours,
                contextlib.closing(sqlite3.connect(part)) as copy,
            ):
                ours.backup(copy)
            os.replace(part, kept)
        except (OSError, sqlite3.Error) as error:
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
            raise RuntimeError(
                f"{self.path} has to be changed for this version, and the copy before that could"
                f" not be written to {kept} ({error}). Nothing was changed. Make room, then start"
                " again."
            ) from error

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

    def rewrite(self) -> None:
        """Write the file anew without the room of deleted rows. Nobody else can write meanwhile."""
        self._connection().execute("VACUUM")

    def empty_journal(self) -> bool:
        """Bring what is in the write-ahead log into the file and cut the log off. False while
        somebody still reads the database as it was. Without such a log there is nothing to do."""
        busy, _, _ = self._connection().execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return not busy

    def old_copies(self) -> list[Path]:
        """The data as it was before an update changed it."""
        return sorted(self.path.parent.glob(f"{self.path.name}.version-*"))

    def close(self) -> None:
        """Closes this thread's connection."""
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None


def _run(tx: sqlite3.Connection, name: str) -> None:
    for statement in _statements(files(__package__).joinpath(name).read_text("utf-8")):
        tx.execute(statement)


def _statements(script: str) -> Iterator[str]:
    """Split on complete statements, so that everything runs inside one transaction."""
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""
    if any(line.strip() and not line.startswith("--") for line in part.splitlines()):
        raise ValueError("the schema ends in the middle of a statement")
