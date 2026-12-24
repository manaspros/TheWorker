"""Rows shared by the API and the worker. Callers own the transaction."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter
from pydantic_core import to_jsonable_python

from theworker.agent.brain import Answered
from theworker.agent.drafting import Ask, Draft, Paper
from theworker.agent.settings import APPROVAL_LIFE
from theworker.common import canonical, clock, ids
from theworker.common.db import Conn, Pool, Row
from theworker.contracts import (
    DocKind,
    FieldName,
    FieldValue,
    FilingPayload,
    Move,
    SendKind,
    SkillBody,
    Task,
)

MOVE: TypeAdapter[Move] = TypeAdapter(Move)
FIELDS: TypeAdapter[dict[FieldName, FieldValue]] = TypeAdapter(dict[FieldName, FieldValue])


CLOSED = ("DONE", "CANCELLED")
# A state in which the worker has something to do, by what the draft is for.
WORKING = {"FILE": "READING", "REFILE": "FIXING", "AMEND": "RULE_CHANGED"}


def only(row: Row | None) -> Row:
    """For rows that must exist; their absence is a bug."""
    if row is None:
        raise RuntimeError("expected a row")
    return row


def case_resource(case_id: str) -> str:
    return f"case:{case_id}"


# --- timeline and timers -----------------------------------------------------------------


def event(conn: Conn, case_id: str | None, code: str, **data: Any) -> None:
    conn.execute(
        "INSERT INTO events (case_id, at, code, data) VALUES (%s, %s, %s, %s)",
        (case_id, clock.now(conn), code, Jsonb(to_jsonable_python(data))),
    )


def brain_answers(conn: Conn, case_id: str | None, answers: Iterable[Answered]) -> None:
    """One line per kind of answer, so that the timeline is true about who did the thinking."""
    for method, by, why in dict.fromkeys((a.method, a.by, a.why) for a in answers):
        event(conn, case_id, "BRAIN_ANSWERED", method=method, by=by, why=why)


def wake(
    conn: Conn,
    resource: str,
    kind: str,
    due: datetime,
    *,
    case_id: str | None = None,
    data: Mapping[str, Any] | None = None,
) -> None:
    """At most one pending timer of a kind per resource; the earlier time wins."""
    conn.execute(
        "INSERT INTO timers (timer_id, resource, kind, case_id, data, due_at)"
        " VALUES (%s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (resource, kind) WHERE status = 'PENDING'"
        " DO UPDATE SET due_at = least(timers.due_at, EXCLUDED.due_at), nudge = timers.nudge + 1",
        (ids.new("tm"), resource, kind, case_id, Jsonb(dict(data or {})), due),
    )


def wake_case(
    conn: Conn, case_id: str, kind: str = "STEP", after: float = 0.0, **data: Any
) -> None:
    due = clock.now(conn) + timedelta(seconds=after)
    wake(conn, case_resource(case_id), kind, due, case_id=case_id, data=data)


def recheck_drafts(conn: Conn, task: str) -> None:
    """The set of live skills changed, so drafts that wait for the person get a fresh look."""
    for row in conn.execute(
        "SELECT case_id FROM cases WHERE task = %s AND draft_complete"
        " AND state IN ('AWAITING_APPROVAL', 'NEEDS_INPUT')",
        (task,),
    ).fetchall():
        wake_case(conn, row["case_id"], "RECHECK")


def drop_timers(conn: Conn, case_id: str, *kinds: str) -> None:
    conn.execute(
        "UPDATE timers SET status = 'CANCELLED' WHERE resource = %s AND status = 'PENDING'"
        " AND kind = ANY(%s)",
        (case_resource(case_id), list(kinds)),
    )


# --- cases -------------------------------------------------------------------------------


def lock_case(conn: Conn, case_id: str) -> Row | None:
    return conn.execute("SELECT * FROM cases WHERE case_id = %s FOR UPDATE", (case_id,)).fetchone()


def draft_of(case: Row) -> Draft | None:
    if case["draft"] is None:
        return None
    sources = {FieldName(k): DocKind(v) for k, v in case["field_sources"].items()}
    return Draft(FilingPayload.model_validate(case["draft"]), sources)


def save_draft(conn: Conn, case_id: str, draft: Draft, complete: bool) -> None:
    conn.execute(
        "UPDATE cases SET draft = %s, field_sources = %s, draft_complete = %s WHERE case_id = %s",
        (
            Jsonb(draft.payload.model_dump(mode="json")),
            Jsonb(dict(draft.sources)),
            complete,
            case_id,
        ),
    )


def set_state(conn: Conn, case_id: str, state: str) -> None:
    conn.execute("UPDATE cases SET state = %s WHERE case_id = %s", (state, case_id))


def papers(conn: Conn) -> list[Paper]:
    rows = conn.execute("SELECT kind, sha256, issued_on, added_at, fields FROM papers").fetchall()
    return [
        Paper(
            DocKind(r["kind"]),
            r["sha256"],
            r["issued_on"],
            r["added_at"],
            FIELDS.validate_python(r["fields"]),
        )
        for r in rows
    ]


def edits(conn: Conn, case_id: str) -> list[Move]:
    rows = conn.execute(
        "SELECT move FROM case_edits WHERE case_id = %s ORDER BY edit_id", (case_id,)
    ).fetchall()
    return [MOVE.validate_python(r["move"]) for r in rows]


def open_send(conn: Conn, case_id: str) -> Row | None:
    return conn.execute(
        "SELECT * FROM sends WHERE case_id = %s AND state IN ('INTENT', 'IN_FLIGHT', 'UNCLEAR')",
        (case_id,),
    ).fetchone()


def filed_send(conn: Conn, case: Row) -> Row | None:
    """The send that the office is judging, or has just judged."""
    if case["filed_send_id"] is None:
        return None
    return conn.execute(
        "SELECT * FROM sends WHERE send_id = %s", (case["filed_send_id"],)
    ).fetchone()


# --- questions ---------------------------------------------------------------------------


def set_questions(conn: Conn, case_id: str, asks: Iterable[Ask]) -> None:
    """Exactly these are open afterwards. One that was open already keeps its id."""
    wanted = {a.key: a for a in asks}
    for row in conn.execute(
        "SELECT * FROM questions WHERE case_id = %s AND status = 'OPEN'", (case_id,)
    ).fetchall():
        parts = (row["code"], row["field"], row["declaration"], row["doc"])
        if wanted.pop(":".join(p for p in parts if p), None) is None:
            conn.execute(
                "UPDATE questions SET status = 'VOID' WHERE question_id = %s", (row["question_id"],)
            )
    for ask in wanted.values():
        conn.execute(
            "INSERT INTO questions (question_id, case_id, code, field, declaration, doc, asked_at)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                ids.new("qn"),
                case_id,
                ask.code,
                ask.field,
                ask.declaration,
                ask.doc,
                clock.now(conn),
            ),
        )
        slots = {"field": ask.field, "declaration": ask.declaration, "doc": ask.doc}
        event(conn, case_id, "ASKED", question=ask.code, **{k: v for k, v in slots.items() if v})


# --- approvals ---------------------------------------------------------------------------


def live_approval(conn: Conn, case_id: str, lock: bool = False) -> Row | None:
    query = (
        "SELECT * FROM approvals WHERE case_id = %s AND skill_id IS NULL"
        " AND status IN ('PENDING', 'GRANTED')"
    )
    return conn.execute(query + (" FOR UPDATE" if lock else ""), (case_id,)).fetchone()


def supersede_approval(conn: Conn, case_id: str) -> None:
    conn.execute(
        "UPDATE approvals SET status = 'SUPERSEDED' WHERE case_id = %s AND skill_id IS NULL"
        " AND status IN ('PENDING', 'GRANTED')",
        (case_id,),
    )


def _insert_approval(
    conn: Conn, action: str, payload: str, case_id: str | None, skill: SkillBody | None
) -> str:
    approval_id = ids.new("ap")
    now = clock.now(conn)
    conn.execute(
        "INSERT INTO approvals (approval_id, action, payload, payload_hash, case_id, skill_id,"
        " skill_version, created_at, expires_at)"
        " VALUES (%(id)s, %(action)s, %(payload)s, sha256_text(%(payload)s), %(case)s, %(skill)s,"
        " %(version)s, %(now)s, %(expires)s)",
        {
            "id": approval_id,
            "action": action,
            "payload": payload,
            "case": case_id,
            "skill": skill.skill_id if skill else None,
            "version": skill.version if skill else None,
            "now": now,
            "expires": now + APPROVAL_LIFE,
        },
    )
    resource = f"skill:{skill.skill_id}" if skill else case_resource(str(case_id))
    wake(conn, resource, "EXPIRY", now + APPROVAL_LIFE, case_id=None if skill else case_id)
    event(conn, case_id, "APPROVAL_ASKED", approval_id=approval_id, action=action)
    return approval_id


def ask_to_send(conn: Conn, case_id: str, action: str, payload: FilingPayload) -> None:
    """Keep the live approval if it is for exactly this. Otherwise it is worthless; ask again."""
    text = canonical.dumps(payload).decode()
    live = live_approval(conn, case_id, lock=True)
    if live is not None:
        if live["action"] == action and live["payload"] == text:
            return
        supersede_approval(conn, case_id)
    _insert_approval(conn, SendKind(action).value, text, case_id, None)


def ask_about_skill(conn: Conn, action: str, skill: SkillBody, case_id: str | None = None) -> str:
    live = conn.execute(
        "SELECT approval_id FROM approvals WHERE skill_id = %s AND skill_version = %s"
        " AND action = %s AND status IN ('PENDING', 'GRANTED')",
        (skill.skill_id, skill.version, action),
    ).fetchone()
    if live is not None:
        return str(live["approval_id"])
    return _insert_approval(conn, action, canonical.dumps(skill).decode(), case_id, skill)


# --- consents ---------------------------------------------------------------------------


class Consents:
    """What Voice Agents asks before it may call anybody."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def phone(self) -> str | None:
        """The number that the person last agreed to, even if that consent has run out."""
        with self._pool.connection() as conn:
            row = conn.execute("SELECT phone FROM consents WHERE withdrawn_at IS NULL").fetchone()
        return row["phone"] if row else None

    def consent_expiry(self, phone: str) -> datetime | None:
        """None if the person never agreed to calls on this number, or took it back."""
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT expires_at FROM consents WHERE phone = %s AND withdrawn_at IS NULL",
                (phone,),
            ).fetchone()
        return row["expires_at"] if row else None


# --- notices -----------------------------------------------------------------------------


def notice_for(conn: Conn, task: Task, edition: str) -> Row | None:
    return conn.execute(
        "SELECT * FROM notices WHERE status = 'VERIFIED' AND task = %s AND new_edition = %s"
        " ORDER BY seen_at DESC LIMIT 1",
        (task, edition),
    ).fetchone()
