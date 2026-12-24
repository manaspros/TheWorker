"""What the person does to a case. Each function runs inside the caller's transaction."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from psycopg.types.json import Jsonb

from theworker.agent import drafting, reading, registry, store
from theworker.agent.brain import PaperReading, Plan
from theworker.agent.drafting import Ask, Draft
from theworker.agent.work import settle
from theworker.common import canonical, clock, ids, pii
from theworker.common.db import Conn, Row
from theworker.common.errors import ApiError
from theworker.contracts import (
    AddDeclaration,
    AskUser,
    Declaration,
    DocKind,
    FieldName,
    FilingPayload,
    Move,
    Task,
)

# Answers that are a choice. The others take a typed value.
CHOICES = {
    "SEND_UNCLEAR": ["LOOK_AGAIN", "SEND_AGAIN"],
    "SEND_REJECTED": ["PREPARE_AGAIN"],
    "DENIED": ["PREPARE_AGAIN"],
    "REFUSAL_UNCLEAR": ["READY"],
    "RULE_UNCLEAR": ["AFFECTED", "NOT_AFFECTED"],
}
_ON_PAPER: dict[DocKind, frozenset[FieldName]] = {
    DocKind.PASSBOOK: frozenset(
        {FieldName.MEMBER_NAME, FieldName.SERVICE_PERIODS, FieldName.PASSBOOK_BALANCE}
    ),
    DocKind.SERVICE_LETTER: frozenset({FieldName.MEMBER_NAME, FieldName.SERVICE_PERIODS}),
    DocKind.BANK_PROOF: frozenset({FieldName.ACCOUNT_HOLDER_NAME}),
    DocKind.MARKSHEET: frozenset(
        {
            FieldName.CANDIDATE_NAME,
            FieldName.MARKSHEET_NAME,
            FieldName.EXAM_CODE,
            FieldName.FEE_CONCESSION,
        }
    ),
    DocKind.PHOTO: frozenset(),
    DocKind.INCOME_CERTIFICATE: frozenset(),
}


def refuse_pii(*texts: str) -> None:
    for text in texts:
        if found := pii.scan(text):
            raise ApiError(
                422,
                "PII_REFUSED",
                f"not stored: {', '.join(found)}. Please remove it and try again",
            )


# --- intake ------------------------------------------------------------------------------


def open_case(conn: Conn, plan: Plan, heard: str) -> str:
    if plan.task is None:
        raise ApiError(422, "NOT_UNDERSTOOD", "say which paperwork you need done")
    said = {k: v for k, v in plan.said.items() if reading.valid_field(plan.task, k, v)}
    case_id = ids.new("cs")
    conn.execute(
        "INSERT INTO cases (case_id, task, lang, brain, heard, said, state, created_at)"
        " VALUES (%s, %s, %s, %s, %s, %s, 'INTAKE', %s)",
        (
            case_id,
            plan.task,
            plan.lang,
            plan.by,
            heard,
            Jsonb(store.FIELDS.dump_python(said, mode="json")),
            clock.now(conn),
        ),
    )
    store.event(conn, case_id, "OPENED", task=plan.task, by=plan.by)
    settle(conn, case_id)
    return case_id


def add_paper(conn: Conn, kind: DocKind, mime: str, data: bytes, read: PaperReading) -> Row:
    """The reading has been scanned. Only fields that belong on this kind of paper are kept."""
    fields = {
        name: value
        for name, value in read.fields.items()
        if name in _ON_PAPER[kind] and any(reading.valid_field(task, name, value) for task in Task)
    }
    digest = hashlib.sha256(data).hexdigest()
    added = conn.execute(
        "INSERT INTO papers (paper_id, kind, mime, sha256, data, fields, issued_on, read_by,"
        " added_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (kind, sha256)"
        " DO NOTHING RETURNING 1",
        (
            ids.new("pp"),
            kind,
            mime,
            digest,
            data,
            Jsonb(store.FIELDS.dump_python(fields, mode="json")),
            read.issued_on,
            read.by,
            clock.now(conn),
        ),
    ).fetchone()
    if added is not None:
        _use_paper(conn, kind)
    return store.only(
        conn.execute(
            "SELECT * FROM papers WHERE kind = %s AND sha256 = %s", (kind, digest)
        ).fetchone()
    )


_DRAFTING = ("READING", "FIXING", "RULE_CHANGED", "NEEDS_INPUT", "AWAITING_APPROVAL")


def _use_paper(conn: Conn, kind: DocKind) -> None:
    """Every draft that has not gone out yet gets to see a new paper."""
    papers = store.papers(conn)
    rows = conn.execute(
        "SELECT case_id FROM cases WHERE state = ANY(%s) ORDER BY case_id", (list(_DRAFTING),)
    ).fetchall()
    for row in rows:
        case = store.only(store.lock_case(conn, row["case_id"]))
        state, draft = case["state"], store.draft_of(case)
        if state not in _DRAFTING:
            continue  # it was sent in the meantime
        changed = False
        if draft is not None and case["draft_complete"]:
            fresh = drafting.refresh(draft, kind, papers)
            changed = fresh != draft
            if changed:
                store.save_draft(conn, case["case_id"], fresh, complete=True)
                store.event(conn, case["case_id"], "PAPER_USED", doc=kind)
        if state == "NEEDS_INPUT":
            redraft = _paper_may_answer(conn, case, changed)
        elif state == "AWAITING_APPROVAL":
            redraft = changed or _was_missing(case, kind)
        else:
            # A step may be busy with the papers as they were. This write makes it start over.
            redraft = True
        if redraft:
            _look_again(conn, case)


def _was_missing(case: Row, kind: DocKind) -> bool:
    """A warning asks for this paper, or the person said earlier that they did not have it."""
    offered = [m.get("needs_doc") for w in case["warnings"] for m in w["moves"]]
    return kind in offered or Ask("NEED_PAPER", doc=kind).key in case["skips"]


def _paper_may_answer(conn: Conn, case: Row, changed: bool) -> bool:
    codes = ["NEED_PAPER", "NEED_FIELD", "CONFIRM_DECLARATION"] + ["DENIED"] * changed
    found = conn.execute(
        "SELECT 1 FROM questions WHERE case_id = %s AND status = 'OPEN' AND code = ANY(%s)",
        (case["case_id"], codes),
    ).fetchone()
    return found is not None


# --- one case ----------------------------------------------------------------------------


def _case(conn: Conn, case_id: str) -> Row:
    case = store.lock_case(conn, case_id)
    if case is None:
        raise ApiError(404, "NOT_FOUND", "no such case")
    return case


def _look_again(conn: Conn, case: Row) -> None:
    """The draft or what is known has changed: any approval was for something else."""
    store.supersede_approval(conn, case["case_id"])
    store.set_state(conn, case["case_id"], store.WORKING[case["next_action"]])
    settle(conn, case["case_id"])


def _editable(case: Row) -> Draft:
    draft = store.draft_of(case)
    if draft is None or case["state"] not in ("NEEDS_INPUT", "AWAITING_APPROVAL"):
        raise ApiError(409, "NOT_EDITABLE", "the draft cannot be changed now")
    return draft


def _record_edit(conn: Conn, case_id: str, move: Move, via: str) -> None:
    conn.execute(
        "INSERT INTO case_edits (case_id, move, via, at) VALUES (%s, %s, %s, %s)",
        (case_id, Jsonb(move.model_dump(mode="json")), via, clock.now(conn)),
    )


def edit(conn: Conn, case_id: str, move: Move) -> None:
    case = _case(conn, case_id)
    draft = _editable(case)
    if isinstance(move, AskUser):
        store.supersede_approval(conn, case_id)
        store.set_questions(conn, case_id, [Ask("NEED_FIELD", field=move.field)])
        store.set_state(conn, case_id, "NEEDS_INPUT")
        settle(conn, case_id)
        return
    changed = drafting.apply_move(draft, move, store.papers(conn))
    if changed is None:
        raise ApiError(409, "NO_SUCH_PAPER", "none of your papers supports this change")
    if changed == draft:
        return
    _record_edit(conn, case_id, move, "MOVE")
    store.save_draft(conn, case_id, changed, case["draft_complete"])
    store.event(conn, case_id, "PERSON_EDITED", move=move)
    _look_again(conn, case)


def cancel(conn: Conn, case_id: str) -> None:
    case = _case(conn, case_id)
    if case["state"] in store.CLOSED:
        raise ApiError(409, "CASE_CLOSED", "this case is closed")
    conn.execute(
        "UPDATE sends SET state = 'CANCELLED' WHERE case_id = %s AND state = 'INTENT'", (case_id,)
    )
    # One that may have left is looked up all the same, so that its outcome is recorded.
    conn.execute(
        "UPDATE sends SET state = 'IN_FLIGHT', skip_lookup = false, lookup_tries = 0"
        " WHERE case_id = %s AND state IN ('IN_FLIGHT', 'UNCLEAR')",
        (case_id,),
    )
    store.supersede_approval(conn, case_id)
    store.set_questions(conn, case_id, [])
    store.set_state(conn, case_id, "CANCELLED")
    store.event(conn, case_id, "CANCELLED", filing_id=case["filing_id"])
    settle(conn, case_id)


def answer(conn: Conn, case_id: str, question_id: str, value: Any) -> None:
    case = _case(conn, case_id)
    question = conn.execute(
        "SELECT * FROM questions WHERE question_id = %s AND case_id = %s FOR UPDATE",
        (question_id, case_id),
    ).fetchone()
    if question is None:
        raise ApiError(404, "NOT_FOUND", "no such question")
    if question["status"] != "OPEN" or case["state"] in store.CLOSED:
        raise ApiError(409, "NOT_OPEN", "this question is no longer open")
    code = question["code"]
    if code in CHOICES and value not in CHOICES[code]:
        raise ApiError(422, "BAD_ANSWER", f"one of {', '.join(CHOICES[code])}")
    conn.execute("UPDATE questions SET status = 'ANSWERED' WHERE question_id = %s", (question_id,))
    store.event(
        conn,
        case_id,
        "ANSWERED",
        question=code,
        **({"choice": value} if code in CHOICES or isinstance(value, bool) else {}),
    )
    match code:
        case "NEED_FIELD":
            _answer_field(conn, case, FieldName(question["field"]), value)
        case "NEED_PAPER":
            if value is not False:
                raise ApiError(422, "BAD_ANSWER", "add the paper, or answer false if there is none")
            if not case["draft_complete"]:
                raise ApiError(409, "PAPER_REQUIRED", "the office's checklist asks for this paper")
            _skip(conn, case, Ask(code, doc=DocKind(question["doc"])))
        case "CONFIRM_DECLARATION":
            _answer_declaration(conn, case, Declaration(question["declaration"]), value)
        case "SEND_UNCLEAR":
            _answer_unclear(conn, case, value)
            return
        case "RULE_UNCLEAR":
            if value == "NOT_AFFECTED":
                _keep_filing(conn, case)
                return
            _skip(conn, case, Ask(code))
    _look_again(conn, case)


def _answer_field(conn: Conn, case: Row, name: FieldName, value: Any) -> None:
    refuse_pii(value if isinstance(value, str) else json.dumps(value))
    if not reading.valid_field(Task(case["task"]), name, value):
        raise ApiError(422, "BAD_ANSWER", f"not a valid {name.value}")
    typed = store.FIELDS.validate_python({name: value})
    said = {**case["said"], **store.FIELDS.dump_python(typed, mode="json")}
    conn.execute("UPDATE cases SET said = %s WHERE case_id = %s", (Jsonb(said), case["case_id"]))
    draft = store.draft_of(case)
    if draft is not None:
        if draft.payload.fields.get(name) == typed[name]:
            # The person stands by it. Asking for ever would stop them from filing (I6).
            _skip(conn, case, Ask("NEED_FIELD", field=name))
        payload = drafting.with_fields(draft.payload, typed)
        sources = {k: v for k, v in draft.sources.items() if k is not name}
        store.save_draft(conn, case["case_id"], Draft(payload, sources), case["draft_complete"])


def _answer_declaration(conn: Conn, case: Row, declaration: Declaration, value: Any) -> None:
    if not isinstance(value, bool):
        raise ApiError(422, "BAD_ANSWER", "true or false")
    if not value:
        _skip(conn, case, Ask("CONFIRM_DECLARATION", declaration=declaration))
        return
    move = AddDeclaration(move="ADD_DECLARATION", declaration=declaration)
    draft = store.draft_of(case)
    changed = drafting.apply_move(draft, move, []) if draft else None
    if changed is None:
        raise ApiError(409, "NOT_EDITABLE", "the draft cannot be changed now")
    _record_edit(conn, case["case_id"], move, "ANSWER")
    store.save_draft(conn, case["case_id"], changed, case["draft_complete"])
    store.event(conn, case["case_id"], "DECLARED", declaration=declaration)


def _skip(conn: Conn, case: Row, ask: Ask) -> None:
    conn.execute(
        "UPDATE cases SET skips = skips || %s WHERE case_id = %s",
        (Jsonb([ask.key]), case["case_id"]),
    )


def _answer_unclear(conn: Conn, case: Row, choice: str) -> None:
    case_id = case["case_id"]
    # Sending again uses the same key, so an office that has it answers with the first receipt.
    # It is not a new INTENT: the first request may have arrived.
    send = conn.execute(
        "UPDATE sends SET state = 'IN_FLIGHT', skip_lookup = %s, lookup_tries = 0"
        " WHERE case_id = %s AND state = 'UNCLEAR' RETURNING kind",
        (choice == "SEND_AGAIN", case_id),
    ).fetchone()
    if send is None:
        raise ApiError(409, "NOT_OPEN", "nothing is unclear now")
    store.set_state(conn, case_id, "FILED" if send["kind"] == "REMIND" else "SENDING")
    settle(conn, case_id)


def _keep_filing(conn: Conn, case: Row) -> None:
    case_id = case["case_id"]
    filed = store.only(store.filed_send(conn, case))
    payload = FilingPayload.model_validate_json(filed["body"])
    store.save_draft(conn, case_id, Draft(payload), complete=True)
    store.event(conn, case_id, "PERSON_SAID_NOT_AFFECTED")
    store.set_questions(conn, case_id, [])
    store.supersede_approval(conn, case_id)
    store.set_state(conn, case_id, "FILED")
    settle(conn, case_id)


# --- approvals ---------------------------------------------------------------------------


def _approval(conn: Conn, approval_id: str) -> tuple[Row, Row | None]:
    """The approval and its case, locked in the order that the worker locks them."""
    found = conn.execute(
        "SELECT case_id, skill_id FROM approvals WHERE approval_id = %s", (approval_id,)
    ).fetchone()
    if found is None:
        raise ApiError(404, "NOT_FOUND", "no such approval")
    case = None if found["skill_id"] else _case(conn, found["case_id"])
    row = conn.execute(
        "SELECT * FROM approvals WHERE approval_id = %s FOR UPDATE", (approval_id,)
    ).fetchone()
    return store.only(row), case


def _set_approval(conn: Conn, approval_id: str, status: str) -> None:
    now = clock.now(conn)
    conn.execute(
        "UPDATE approvals SET status = %(status)s,"
        " granted_at = CASE WHEN %(status)s = 'GRANTED' THEN %(now)s ELSE granted_at END,"
        " consumed_at = CASE WHEN %(status)s = 'CONSUMED' THEN %(now)s END"
        " WHERE approval_id = %(id)s",
        {"status": status, "now": now, "id": approval_id},
    )


def grant(conn: Conn, approval_id: str, payload_hash: str) -> None:
    row, case = _approval(conn, approval_id)
    if row["status"] != "PENDING":
        raise ApiError(409, "APPROVAL_NOT_PENDING", f"this approval is {row['status'].lower()}")
    if row["expires_at"] <= clock.now(conn):
        raise ApiError(409, "APPROVAL_EXPIRED", "this approval has expired")
    if payload_hash != row["payload_hash"]:
        raise ApiError(409, "PAYLOAD_CHANGED", "this is not what the approval is for")
    if case is not None:
        draft = store.draft_of(case)
        current = canonical.sha256_hex(draft.payload) if draft else None
        if case["state"] != "AWAITING_APPROVAL" or current != payload_hash:
            raise ApiError(409, "PAYLOAD_CHANGED", "the draft has changed; look at it again")
    _set_approval(conn, approval_id, "GRANTED")
    store.event(conn, row["case_id"], "APPROVED", approval_id=approval_id, action=row["action"])
    if case is not None:
        settle(conn, case["case_id"])
        return
    _set_approval(conn, approval_id, "CONSUMED")
    if row["action"] == "ACTIVATE_SKILL":
        registry.activate(conn, row["skill_id"], row["skill_version"])
    else:
        registry.publish(conn, row["skill_id"], row["skill_version"])


def deny(conn: Conn, approval_id: str) -> None:
    row, case = _approval(conn, approval_id)
    if row["status"] != "PENDING":
        raise ApiError(409, "APPROVAL_NOT_PENDING", f"this approval is {row['status'].lower()}")
    _set_approval(conn, approval_id, "DENIED")
    store.event(conn, row["case_id"], "DENIED", approval_id=approval_id, action=row["action"])
    if case is None:
        return
    if row["action"] == "AMEND":
        _keep_filing(conn, case)  # the filing that the office has still stands
        return
    store.set_state(conn, case["case_id"], "NEEDS_INPUT")
    store.set_questions(conn, case["case_id"], [Ask("DENIED")])
    settle(conn, case["case_id"])
