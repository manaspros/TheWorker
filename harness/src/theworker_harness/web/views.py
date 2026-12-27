"""What the page shows, read straight from the database.

Every function takes the owner and returns nothing for rows of other people, so that an unknown id
and somebody else's id look the same (HW02).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from ..core import asks
from ..core import model_counts as counting
from ..home import LOCAL_OWNER, Home
from ..store.db import now, parse_time, stamp
from . import backend

Row = dict[str, Any]

_NEEDS_PERSON = ("person", "approval", "budget")
_CLOSED = ("done", "failed", "cancelled", "expired")


def group_of(status: str, waiting_kind: str | None) -> str:
    if status in _CLOSED:
        return "done"
    if status == "running":
        return "working"
    return "needs_you" if waiting_kind in _NEEDS_PERSON else "waiting"


def owns(home: Home, table: str, owner: str, ident: str) -> bool:
    query = {
        "tasks": "SELECT 1 FROM tasks WHERE id = ? AND owner = ?",
        "chats": "SELECT 1 FROM chats WHERE id = ? AND owner = ?",
        "approvals": "SELECT 1 FROM approvals a JOIN tasks t ON t.id = a.task_id"
        " WHERE a.id = ? AND t.owner = ?",
    }[table]
    return home.db.read().execute(query, (ident, owner)).fetchone() is not None


def latest_seq(home: Home, owner: str) -> int:
    row = home.db.read().execute("SELECT max(seq) FROM events WHERE owner = ?", (owner,))
    return int(row.fetchone()[0] or 0)


def _check_label(check: Row) -> tuple[str, str]:
    """A short name for a check and the exact thing it tests."""
    kind = check["kind"]
    if kind == "command":
        code = check.get("expect_exit", 0)
        return f"Command exits with {code}", " ".join(check["argv"])
    if kind == "file":
        if check.get("contains") is not None:
            return "File contains the text", f"{check['path']}: {check['contains']}"
        return "File exists", str(check["path"])
    if kind == "http":
        return f"Address answers {check.get('status', 200)}", str(check["url"])
    if kind == "receipt":
        return "Signed receipt is valid", str(check["path"])
    return "You say it is done", str(check.get("question", "Is this done?"))


def _latest_proof(conn: sqlite3.Connection, task_id: str) -> Row | None:
    row = conn.execute(
        "SELECT * FROM proofs WHERE task_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "passed": bool(row["passed"]),
        "created_at": row["created_at"],
        "results": json.loads(row["results"]),
    }


_TASKS = (
    "SELECT t.*, w.due_at AS wake_due, w.reason AS wake_reason, w.kind AS wake_kind,"
    " w.tz AS wake_tz, w.rule AS wake_rule,"
    # A wait for a connection needs its owner only if the owner may answer it.
    " EXISTS (SELECT 1 FROM calls c JOIN connections k ON k.id = c.connection_id"
    " LEFT JOIN bot_members m ON m.bot_id = k.bot_id AND m.person = c.actor"
    " WHERE c.task_id = t.id AND c.ended_at IS NULL"
    " AND (c.mode = 'per_person' OR m.role = 'admin')) AS call_is_mine,"
    " EXISTS (SELECT 1 FROM approvals a WHERE a.task_id = t.id"
    " AND a.status = 'asked' AND a.expires_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))"
    " AS asked"
    " FROM tasks t LEFT JOIN wakes w ON w.id = t.next_wake_id"
    " WHERE t.owner = ?"
)


def _task_row(conn: sqlite3.Connection, row: sqlite3.Row) -> Row:
    proof = _latest_proof(conn, row["id"])
    unproven = backend.not_checked(conn, row["id"])
    checks = json.loads(row["contract"])["checks"]
    # Results beyond the contract's checks are the harness's own, and are not counted.
    passed = sum(r["status"] == "pass" for r in proof["results"][: len(checks)]) if proof else 0
    wake = None
    if row["next_wake_id"] is not None:
        wake = {
            "due_at": row["wake_due"],
            "reason": row["wake_reason"],
            "kind": row["wake_kind"],
            "tz": row["wake_tz"],
            "rule": row["wake_rule"],
        }
    repeats = wake is not None and wake["rule"] is not None
    # What holds a schedule: "person" is a pause, which asks nothing of anybody.
    paused = repeats and row["waiting_kind"] == "person"
    kind = row["waiting_kind"]
    if paused:
        kind = None
    elif kind == "connection" and row["call_is_mine"]:
        kind = "person"
    group = group_of(row["status"], kind)
    # An open request needs the person at once, also while the run that made it is still going.
    needs = None
    if group != "done" and row["asked"]:
        group, needs = "needs_you", "approval"
    elif group == "needs_you":
        needs = "connection" if row["waiting_kind"] == "connection" else kind
    return {
        "id": row["id"],
        "title": row["title"],
        "status": row["status"],
        "group": group,
        "needs": needs,
        "paused": paused,
        "waiting_kind": row["waiting_kind"],
        "waiting_on": row["waiting_on"],
        "wake": wake,
        "checks_passed": passed,
        "checks_total": len(checks),
        "updated_at": row["updated_at"],
        "not_checked": unproven.text if unproven else None,
        "not_checked_why": unproven.why if unproven else None,
    }


def task_rows(home: Home, owner: str, limit: int = 200) -> list[Row]:
    conn = home.db.read()
    rows = conn.execute(f"{_TASKS} ORDER BY t.updated_at DESC LIMIT ?", (owner, limit))
    return [_task_row(conn, r) for r in rows.fetchall()]


def open_task_count(home: Home, owner: str) -> int:
    """Open tasks. A repeating task with no open run also holds the place its next run takes."""
    row = home.db.read().execute(
        "SELECT count(*) + coalesce(sum("
        "   EXISTS (SELECT 1 FROM wakes w WHERE w.task_id = t.id AND w.status = 'pending'"
        "     AND w.rule IS NOT NULL)"
        "   AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id = t.id"
        "     AND c.status IN ('running','waiting_wake','waiting_on'))), 0)"
        " FROM tasks t WHERE t.owner = ? AND t.status IN ('running','waiting_wake','waiting_on')",
        (owner,),
    )
    return int(row.fetchone()[0])


def task_spend(home: Home, task_id: str) -> tuple[int, bool]:
    """Tokens used by a task and its subtasks, their questions about other agents included, and
    whether some use is unknown. A token limit counts the same."""
    row = home.db.read().execute(
        "WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL"
        "   SELECT t.id FROM tasks t JOIN tree ON t.parent_id = tree.id),"
        " used AS (SELECT r.cost_microusd AS cost,"
        "   coalesce(json_extract(r.usage, '$.input_tokens'), 0)"
        "     + coalesce(json_extract(r.usage, '$.output_tokens'), 0) AS tokens,"
        "   coalesce(json_extract(r.usage, '$.known'), 1) AS known"
        "   FROM runs r JOIN tree ON r.task_id = tree.id WHERE r.status <> 'running'"
        "   UNION ALL SELECT a.cost_microusd,"
        "   coalesce(json_extract(a.usage, '$.input_tokens'), 0)"
        "     + coalesce(json_extract(a.usage, '$.output_tokens'), 0),"
        "   coalesce(json_extract(a.usage, '$.known'), 0)"
        "   FROM asks a JOIN tree ON a.task_id = tree.id"
        "   WHERE a.engine IS NOT NULL AND a.ended_at IS NOT NULL"
        "   UNION ALL SELECT f.cost_microusd, f.tokens, f.known"
        "   FROM forgotten_use f JOIN tree ON f.task_id = tree.id)"
        " SELECT coalesce(sum(tokens), 0),"
        "   coalesce(sum(NOT known OR (tokens = 0 AND cost IS NULL)), 0) FROM used",
        (task_id,),
    )
    tokens, unknown = row.fetchone()
    return int(tokens), bool(unknown)


def task_starting(home: Home, owner: str, start: str) -> str | None:
    row = home.db.read().execute(
        "SELECT id FROM tasks WHERE owner = ? AND substr(id, 1, ?) = ?", (owner, len(start), start)
    )
    found = row.fetchone()
    return str(found["id"]) if found else None


def tokens_since(home: Home, owner: str, since: str) -> int:
    """`since` is a midnight. What was forgotten counts too."""
    gone = "SELECT sum(tokens) FROM forgotten_use WHERE owner = ? AND at >= ?"
    row = home.db.read().execute(
        "SELECT sum(coalesce(json_extract(usage, '$.input_tokens'), 0)"
        " + coalesce(json_extract(usage, '$.output_tokens'), 0)) FROM ("
        " SELECT r.usage FROM runs r LEFT JOIN tasks t ON t.id = r.task_id"
        "   LEFT JOIN chats c ON c.id = r.chat_id"
        "   WHERE coalesce(t.owner, c.owner) = ? AND r.started_at >= ?"
        " UNION ALL SELECT usage FROM asks WHERE owner = ? AND created_at >= ?)",
        (owner, since, owner, since),
    )
    counted = int(row.fetchone()[0] or 0)
    counted += int(home.db.read().execute(gone, (owner, since)).fetchone()[0] or 0)
    asked = asks.used(home.db.read(), "a.owner = ? AND a.created_at >= ?", (owner, since))
    unknown = sum(not one.working and not one.known for one in asked)  # charged, and not for free
    return counted + unknown * asks.MOST_TOKENS


def day_start() -> str:
    return stamp(datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0))


def run_owner(home: Home, run_id: str) -> str | None:
    row = home.db.read().execute(
        "SELECT coalesce(t.owner, c.owner) FROM runs r LEFT JOIN tasks t ON t.id = r.task_id"
        " LEFT JOIN chats c ON c.id = r.chat_id WHERE r.id = ?",
        (run_id,),
    )
    found = row.fetchone()
    return str(found[0]) if found and found[0] else None


def _run(row: sqlite3.Row) -> Row:
    return {
        "id": row["id"],
        "engine": row["engine"],
        "engine_version": row["engine_version"],
        "model": row["model"],
        "status": row["status"],
        "exit_code": row["exit_code"],
        "summary": row["summary"],
        "usage": json.loads(row["usage"]) or None,
        "cost_microusd": row["cost_microusd"],
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
    }


def _messages(conn: sqlite3.Connection, column: str, ident: str) -> list[Row]:
    query = {
        "task_id": "SELECT * FROM messages WHERE task_id = ? ORDER BY created_at, rowid",
        "chat_id": "SELECT * FROM messages WHERE chat_id = ? ORDER BY created_at, rowid",
    }[column]
    return [
        backend.for_reader("message", {"role": r["role"], "text": r["text"]})
        | {"id": r["id"], "at": r["created_at"]}
        for r in conn.execute(query, (ident,)).fetchall()
    ]


def _activity(conn: sqlite3.Connection, owner: str, column: str, ident: str) -> list[Row]:
    """Stored events of one chat or task, newest 500, so tool activity survives a reload."""
    where = {"task_id": "task_id", "chat_id": "chat_id"}[column]
    # `where` is one of the two names above, never anything from the request.
    head = "SELECT * FROM events WHERE owner = ? AND "
    query = head + where + " = ? ORDER BY seq DESC LIMIT 500"
    rows = conn.execute(query, (owner, ident)).fetchall()
    return [
        {
            "seq": r["seq"],
            "at": r["at"],
            "type": r["type"],
            "data": with_findings(conn, owner, r["type"], json.loads(r["data"])),
            "task_id": r["task_id"],
            "chat_id": r["chat_id"],
            "run_id": r["run_id"],
        }
        for r in reversed(rows)
    ]


def _finding_ids(type_: str, data: Row) -> list[str]:
    if type_ == "finding":
        return [str(data.get("id"))]
    if type_ == "note" and data.get("kind") == "cut":
        return [str(i) for i in data.get("data", {}).get("finding_ids", [])][:20]
    return []


def with_findings(conn: sqlite3.Connection, owner: str, type_: str, data: Row) -> Row:
    """An event as the page gets it: findings in full, which it names by id, and no error in a
    provider's own words."""
    data = backend.for_reader(type_, data)
    found = []
    for ident in _finding_ids(type_, data):
        row = conn.execute(
            "SELECT * FROM findings WHERE id = ? AND owner = ?", (ident, owner)
        ).fetchone()
        if row is None:
            continue
        found.append(
            {
                "question": row["question"],
                "answer": row["answer"],
                "status": row["status"],
                # One entry records the folder's state and is not a look.
                "looks": sum(
                    not s.startswith("Folder state ") for s in json.loads(row["searched"])
                ),
                "quotes": [
                    {"path": e["path"], "start": e["start"], "quote": e["quote"]}
                    for e in json.loads(row["evidence"])
                ],
            }
        )
    return {**data, "findings": found} if found else data


def task_detail(home: Home, owner: str, task_id: str) -> Row | None:
    conn = home.db.read()
    row = conn.execute(f"{_TASKS} AND t.id = ?", (owner, task_id)).fetchone()
    if row is None:
        return None
    contract = json.loads(row["contract"])
    proof = _latest_proof(conn, task_id)
    results = proof["results"] if proof else []
    unproven = backend.not_checked(conn, task_id)
    always = "passed_before" if unproven and unproven.why == "passed_before" else None
    checks = []
    for index, check in enumerate(contract["checks"]):
        label, target = _check_label(check)
        result = results[index] if index < len(results) else None
        checks.append(
            {
                "kind": check["kind"],
                "label": label,
                "target": target,
                "status": result["status"] if result else None,
                "detail": result["detail"] if result else None,
                "why": result.get("why", always) if result else None,
            }
        )
    for extra in results[len(contract["checks"]) :]:
        steering = extra["kind"] == "steering"
        checks.append(
            {
                "kind": extra["kind"],
                "label": "Files that can steer a check" if steering else "Protected files",
                "target": "",
                "status": extra["status"],
                "detail": extra["detail"],
                "why": None,
            }
        )
    runs = conn.execute(
        "SELECT * FROM runs WHERE task_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 50",
        (task_id,),
    )
    approvals = conn.execute(
        "SELECT * FROM approvals WHERE task_id = ? ORDER BY asked_at DESC, rowid DESC LIMIT 50",
        (task_id,),
    )
    return {
        "bot": _bot_of(conn, row["bot_id"]),
        "waiting_calls": _waiting_calls(conn, task_id, owner),
        **_task_row(conn, row),
        "goal": row["goal"],
        "engine": row["engine"],
        "model": row["model"],
        "task_class": row["task_class"],
        "access": row["access"],
        "workspace": row["workspace"],
        "parent_id": row["parent_id"],
        "attempts": row["attempts"],
        "no_progress": row["no_progress"],
        "limits": json.loads(row["limits"]),
        "checks": checks,
        "protected": sorted(contract.get("protected", {})),
        "proof": proof,
        "runs": [_run(r) for r in runs.fetchall()],
        "approvals": [
            {
                "id": a["id"],
                "action": a["action"],
                "payload": a["payload"],
                "status": a["status"],
                "asked_at": a["asked_at"],
                "expires_at": a["expires_at"],
                "expired": a["status"] == "asked"
                and parse_time(a["expires_at"]) <= parse_time(now()),
            }
            for a in approvals.fetchall()
        ],
        "messages": _messages(conn, "task_id", task_id),
        "events": _activity(conn, owner, "task_id", task_id),
    }


def theirs(home: Home, task_id: str | None = None, chat_id: str | None = None) -> list[str]:
    """What sentences of ours about this task or chat may quote: titles, the words of an agent, a
    person or a program, and names of files. `wording` leaves these alone."""
    conn = home.db.read()
    if task_id is None:
        rows = conn.execute(
            "SELECT text FROM messages WHERE chat_id = ? AND role = 'person'", (chat_id,)
        )
        # A message that got no answer is quoted in one line, by its beginning.
        return [one for r in rows for one in (r["text"], " ".join(r["text"].split())[:60])]
    near = (
        "SELECT ? UNION SELECT parent_id FROM tasks WHERE id = ?"
        " UNION SELECT id FROM tasks WHERE parent_id = ?"
    )
    found: list[str] = []
    for r in conn.execute(
        "SELECT DISTINCT title, contract FROM tasks WHERE id IN"  # noqa: S608
        f" ({near} UNION SELECT needs_id FROM task_deps WHERE task_id = ?)",
        (task_id,) * 4,
    ):
        contract = json.loads(r["contract"])
        found += [r["title"], *contract.get("protected", {})]
        found += [c["question"] for c in contract["checks"] if c.get("question")]
    said = conn.execute(
        "SELECT coalesce(json_extract(e.data, '$.text'), json_extract(e.data, '$.problem'),"  # noqa: S608
        "   json_extract(e.data, '$.reason')) AS text"
        " FROM events e JOIN tasks t ON t.id = e.task_id"
        f" WHERE e.task_id IN ({near}) AND (e.type IN ('question','cannot_do','schedule.quiet')"
        "   OR (e.type = 'task.closed' AND t.engine = 'job'))",  # the first line of its output
        (task_id,) * 3,
    )
    found += [r["text"] for r in said if r["text"]]
    looked = conn.execute("SELECT problem FROM watches WHERE task_id = ?", (task_id,)).fetchone()
    return found + ([looked["problem"]] if looked and looked["problem"] else [])


def chat_rows(home: Home, owner: str, limit: int = 200) -> list[Row]:
    rows = home.db.read().execute(
        "SELECT id, title, engine, updated_at FROM chats WHERE owner = ?"
        " ORDER BY updated_at DESC LIMIT ?",
        (owner, limit),
    )
    return [dict(r) for r in rows.fetchall()]


def chat_detail(home: Home, owner: str, chat_id: str) -> Row | None:
    conn = home.db.read()
    row = conn.execute(
        "SELECT * FROM chats WHERE id = ? AND owner = ?", (chat_id, owner)
    ).fetchone()
    if row is None:
        return None
    runs = conn.execute(
        "SELECT * FROM runs WHERE chat_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 50",
        (chat_id,),
    )
    return {
        "id": row["id"],
        "title": row["title"],
        "engine": row["engine"],
        "model": row["model"],
        "workspace": row["workspace"],
        "messages": _messages(conn, "chat_id", chat_id),
        "events": _activity(conn, owner, "chat_id", chat_id),
        "runs": [_run(r) for r in runs.fetchall()],
        "bot": _bot_of(conn, row["bot_id"]),
        "waiting_calls": _waiting_calls(conn, chat_id, owner),
    }


def _bot_of(conn: sqlite3.Connection, bot_id: str | None) -> Row | None:
    if bot_id is None:
        return None
    row = conn.execute("SELECT id, name FROM bots WHERE id = ?", (bot_id,)).fetchone()
    return None if row is None else {"id": row["id"], "name": row["name"]}


def _waiting_calls(conn: sqlite3.Connection, scope: str, person: str) -> list[Row]:
    """Calls of this chat or task that wait for somebody, and who that is. Only for its owner,
    who is the actor of them all. For the bot's account that is an admin, so their names are
    given."""
    found = conn.execute(
        "SELECT c.id, c.tool, c.status, c.detail, c.mode, k.name, k.bot_id FROM calls c"
        " JOIN connections k ON k.id = c.connection_id"
        " WHERE coalesce(c.task_id, c.chat_id) = ? AND c.actor = ? AND c.ended_at IS NULL"
        " AND c.status IN ('needs_sign_in','needs_approval') ORDER BY c.rowid",
        (scope, person),
    ).fetchall()
    waiting = []
    for call in found:
        admins = conn.execute(
            "SELECT p.id, p.name FROM bot_members m JOIN people p ON p.id = m.person"
            " WHERE m.bot_id = ? AND m.role = 'admin' ORDER BY p.name",
            (call["bot_id"],),
        ).fetchall()
        shared = call["mode"] == "shared"
        waiting.append(
            {
                "id": call["id"],
                "connection": call["name"],
                "tool": call["tool"],
                "status": call["status"],
                "detail": call["detail"],
                "yours": not shared or any(a["id"] == person for a in admins),
                "who": [_name_for(a["id"], a["name"], person) for a in admins] if shared else [],
            }
        )
    return waiting


def _name_for(person: str, name: str, viewer: str) -> str:
    """The person at the server's own command line is stored as "You", which others are not."""
    return "the server's operator" if person == LOCAL_OWNER != viewer else name


def person_names(home: Home, viewer: str) -> dict[str, str]:
    rows = home.db.read().execute("SELECT id, name FROM people").fetchall()
    return {r["id"]: _name_for(r["id"], r["name"], viewer) for r in rows}


def change_effects(home: Home, connection_id: str) -> Row:
    """What changing whose account a connection uses, or removing it, ends. For its admins: it
    names people, and counts work without naming it."""
    conn = home.db.read()
    signed = conn.execute(
        "SELECT s.principal, s.account, p.name, EXISTS (SELECT 1 FROM grants o"
        " JOIN connections c ON c.id = o.connection_id WHERE o.sign_in_id = s.id"
        " AND o.connection_id <> g.connection_id AND c.status <> 'removed') AS elsewhere"
        " FROM grants g JOIN sign_ins s ON s.id = g.sign_in_id"
        " LEFT JOIN people p ON s.principal = 'person:' || p.id"
        " WHERE g.connection_id = ? AND s.ended_at IS NULL ORDER BY p.name",
        (connection_id,),
    ).fetchall()
    calls = conn.execute(
        "SELECT count(*) FROM calls WHERE connection_id = ? AND ended_at IS NULL", (connection_id,)
    ).fetchone()[0]
    tasks = conn.execute(
        "SELECT count(DISTINCT t.id) FROM calls c JOIN tasks t ON t.id = c.task_id"
        " WHERE c.connection_id = ? AND t.status IN ('running','waiting_wake','waiting_on')",
        (connection_id,),
    ).fetchone()[0]
    chats = conn.execute(
        "SELECT count(DISTINCT chat_id) FROM calls WHERE connection_id = ?", (connection_id,)
    ).fetchone()[0]
    return {
        "sign_ins": [
            {
                "of": r["name"],  # None: the bot's account
                "account": r["account"],
                "kept": bool(r["elsewhere"]),
            }
            for r in signed
        ],
        "waiting_calls": calls,
        "tasks": tasks,
        "chats": chats,
    }


def wake_rows(home: Home, owner: str) -> list[Row]:
    rows = home.db.read().execute(
        "SELECT t.id AS task_id, t.title, t.waiting_kind, w.due_at, w.reason, w.kind"
        " FROM wakes w JOIN tasks t ON t.id = w.task_id"
        " WHERE w.status = 'pending' AND t.owner = ? ORDER BY w.due_at LIMIT 500",
        (owner,),
    )
    return [dict(r) for r in rows.fetchall()]


def model_counts(home: Home, owner: str) -> list[Row]:
    """First tries by kind of work, engine and model, over all folders."""
    found: dict[tuple[str, str, str], Row] = {}
    for one in counting.tries(home.db.read(), home, owner):
        if not one.counts:
            continue
        key = (one.task_class, one.engine, one.model or "")
        row = found.setdefault(
            key,
            {
                "task_class": one.task_class,
                "engine": one.engine,
                "model": one.model,
                "passed": 0,
                "failed": 0,
                "known_cost_microusd": 0,
                "unknown_cost_runs": 0,
                "tokens": 0,
            },
        )
        row["passed" if one.passed else "failed"] += 1
        row["known_cost_microusd"] += one.cost or 0
        row["unknown_cost_runs"] += one.cost is None
        row["tokens"] += one.tokens[0] + one.tokens[2]
    return [found[key] for key in sorted(found)]


def proof_counts(home: Home, owner: str) -> list[Row]:
    """Pass and fail counts per engine and skill, from this person's proofs only (R8)."""
    rows = home.db.read().execute(
        "SELECT r.task_class, r.arm_kind, r.arm, sum(r.passed) AS passed,"
        " sum(1 - r.passed) AS failed, sum(coalesce(r.cost_microusd, 0)) AS known_cost_microusd,"
        " sum(r.cost_microusd IS NULL) AS unknown_cost_runs, sum(r.tokens) AS tokens"
        " FROM rewards r JOIN proofs p ON p.id = r.proof_id JOIN tasks t ON t.id = p.task_id"
        " WHERE t.owner = ? GROUP BY r.task_class, r.arm_kind, r.arm"
        " ORDER BY r.task_class, r.arm_kind, r.arm",
        (owner,),
    )
    return [dict(r) for r in rows.fetchall()]
