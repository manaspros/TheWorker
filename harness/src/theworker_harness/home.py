"""Where the harness keeps its data on this machine."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_path

from .store.db import Db, now

LOCAL_OWNER = "local"


@dataclass(frozen=True)
class Home:
    path: Path
    db: Db

    @classmethod
    def open(cls, path: Path | None = None) -> Home:
        chosen = path or Path(os.environ.get("WORKER_HOME") or user_data_path("worker", False))
        chosen = chosen.expanduser().resolve()
        home = cls(chosen, Db(chosen / "worker.db"))
        with home.db.tx() as tx:
            tx.execute(
                "INSERT OR IGNORE INTO people(id, name, created_at) VALUES (?,?,?)",
                (LOCAL_OWNER, "You", now()),
            )
        return home

    @property
    def owner(self) -> str:
        """The person at this computer. Hosted mode has its own people."""
        return LOCAL_OWNER

    @property
    def config_file(self) -> Path:
        return self.path / "config.toml"

    def setting(self, key: str, default: str | None = None) -> str | None:
        row = self.db.read().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.db.tx() as tx:
            tx.execute(
                "INSERT INTO settings(key, value) VALUES (?,?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
