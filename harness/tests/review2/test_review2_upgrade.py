"""Second review: a database made before the schema changed (its version number did not change)."""

from __future__ import annotations

import sqlite3
from importlib.resources import files
from pathlib import Path

import pytest
from core_support import DONE

from theworker_harness import store
from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.store.db import _statements


def old_database(path: Path) -> None:
    """The first schema had no `contract_hash` in `tasks`, and no trigger that reads it."""
    now = files(store).joinpath("schema.sql").read_text("utf-8")
    conn = sqlite3.connect(path)
    for statement in _statements(now):
        if "TRIGGER task_contract" in statement:
            continue
        lines = [
            line
            for line in statement.splitlines()
            if not line.strip().startswith("contract_hash TEXT NOT NULL DEFAULT")
        ]
        conn.execute("\n".join(lines).replace("\n      AND contract_hash = NEW.contract_hash", ""))
    conn.execute("PRAGMA user_version=1")
    conn.commit()
    conn.close()


def test_an_older_database_is_upgraded_or_refused_in_plain_words(
    tmp_path: Path, workspace: Path
) -> None:
    (tmp_path / "old").mkdir()
    old_database(tmp_path / "old" / "worker.db")
    try:
        home = Home.open(tmp_path / "old")
    except RuntimeError:
        return  # `Db` refuses other versions, and the CLI shows its text
    try:
        tasks.create(home, home.owner, "Do it", workspace, contract=DONE)
    except sqlite3.OperationalError as error:
        pytest.fail(f"it opens, and then every new task fails with: {error}")
    finally:
        home.db.close()
