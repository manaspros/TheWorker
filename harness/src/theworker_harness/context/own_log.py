"""The record of a task, from our own log. The same for every engine."""

from __future__ import annotations

import json
import sqlite3

from ..store.db import parse_time
from .record import Builder, Record

# What came out of a tool can be large and is not used, so the database does not hand it over.
_EVENTS = (
    "SELECT at, type, CASE type WHEN 'tool_finished' THEN json_remove(data, '$.output')"
    " WHEN 'proof' THEN json_remove(data, '$.results') ELSE data END AS data"
    " FROM events WHERE task_id = ? AND type IN ('message', 'text', 'tool_started',"
    " 'tool_finished', 'run.started', 'run.lost', 'finished', 'proof', 'question', 'cannot_do')"
    " ORDER BY seq"
)

_FAILED = "They did not pass."
_VERDICT = {"pass": "They passed.", "needs_person": "The person has to say whether it is done."}


def of_task(conn: sqlite3.Connection, task_id: str) -> Record:
    task = conn.execute(
        "SELECT goal, created_at, status FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    made = Builder()
    made.told(task["goal"], parse_time(task["created_at"]))
    used = (
        "SELECT 1 FROM calls WHERE task_id = ? UNION ALL SELECT 1 FROM used_service WHERE work = ?"
    )
    if conn.execute(used, (task_id, task_id)).fetchone():
        made.uses_connections()
    for row in conn.execute(_EVENTS, (task_id,)):
        at, data = parse_time(row["at"]), json.loads(row["data"])
        match row["type"]:
            case "text":
                made.said(str(data.get("text", "")), at)
            case "tool_started":
                given = data.get("input")
                name = str(data.get("name", ""))
                made.started(
                    str(data.get("id")), name, given if isinstance(given, dict) else {}, at
                )
            case "tool_finished":
                made.finished(str(data.get("id")), at, bool(data.get("ok")))
            case "message" if data.get("role") in ("person", "harness"):
                made.told(str(data.get("text", "")), at)
            case "question":
                made.said(f"Asked the person: {data.get('text', '')}", at)
            case "cannot_do":
                made.said(f"Said that it cannot be done: {data.get('text', '')}", at)
            case "proof":
                made.told(f"The checks ran. {_VERDICT.get(data.get('verdict', ''), _FAILED)}", at)
            case "run.started" | "run.lost" | "finished":
                made.ended()  # nothing of an earlier run is still going on
    if task["status"] != "running":
        made.ended()
    return made.record()
