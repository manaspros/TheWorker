"""What people watch: an append-only list of events per owner."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .db import Db, canonical, now


@dataclass(frozen=True)
class Event:
    seq: int
    at: str
    type: str
    data: dict[str, Any]
    task_id: str | None
    chat_id: str | None
    run_id: str | None


def emit(
    conn: sqlite3.Connection,
    owner: str,
    type_: str,
    data: Mapping[str, Any],
    *,
    task_id: str | None = None,
    chat_id: str | None = None,
    run_id: str | None = None,
) -> int:
    cursor = conn.execute(
        "INSERT INTO events(at, owner, task_id, chat_id, run_id, type, data)"
        " VALUES (?,?,?,?,?,?,?)",
        (now(), owner, task_id, chat_id, run_id, type_, canonical(dict(data))),
    )
    return cursor.lastrowid or 0


def after(
    db: Db,
    owner: str,
    seq: int = 0,
    *,
    task_id: str | None = None,
    chat_id: str | None = None,
    limit: int = 500,
) -> list[Event]:
    rows = db.read().execute(
        "SELECT * FROM events WHERE owner = ? AND seq > ? AND (? IS NULL OR task_id = ?)"
        " AND (? IS NULL OR chat_id = ?) ORDER BY seq LIMIT ?",
        (owner, seq, task_id, task_id, chat_id, chat_id, limit),
    )
    return [
        Event(
            seq=r["seq"],
            at=r["at"],
            type=r["type"],
            data=json.loads(r["data"]),
            task_id=r["task_id"],
            chat_id=r["chat_id"],
            run_id=r["run_id"],
        )
        for r in rows
    ]
