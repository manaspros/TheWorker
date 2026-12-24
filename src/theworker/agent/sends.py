"""Everything that leaves the agent goes through here, once.

INTENT is committed before anything leaves. IN_FLIGHT means that a request may have left, so the
only way on from an IN_FLIGHT that nobody is holding is to look the key up at the other side.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from theworker.agent import receipts, registry, store
from theworker.agent.drafting import Ask
from theworker.agent.lab import KillPoint
from theworker.agent.settings import FOLLOW_UP_DAYS
from theworker.agent.wire import Absent, Acked, Answered, NotSent, Refused, Unknown
from theworker.agent.work import Work, settle
from theworker.common import canonical, clock, ids
from theworker.common.db import Conn, Row
from theworker.contracts import Ack, SendKind
from theworker.skills import parse

LOOKUP_TRIES = 3
_LONGEST_WAIT = 3600.0


def _load(conn: Conn, send_id: str, lock: bool = False) -> Row:
    query = "SELECT * FROM sends WHERE send_id = %s"
    return store.only(conn.execute(query + (" FOR UPDATE" if lock else ""), (send_id,)).fetchone())


def _insert(
    conn: Conn,
    kind: SendKind,
    key: str,
    body: str,
    *,
    approval_id: str | None = None,
    case_id: str | None = None,
    request_id: str | None = None,
    target: str | None = None,
) -> str:
    send_id = ids.new("sd")
    conn.execute(
        "INSERT INTO sends (send_id, kind, idempotency_key, approval_id, case_id, request_id,"
        " target_filing_id, body, payload_hash, created_at)"
        " VALUES (%(id)s, %(kind)s, %(key)s, %(approval)s, %(case)s, %(request)s, %(target)s,"
        " %(body)s, sha256_text(%(body)s), %(now)s)",
        {
            "id": send_id,
            "kind": kind,
            "key": key,
            "approval": approval_id,
            "case": case_id,
            "request": request_id,
            "target": target,
            "body": body,
            "now": clock.now(conn),
        },
    )
    return send_id


# --- intents -----------------------------------------------------------------------------


def file_what_was_approved(work: Work, case_id: str) -> None:
    """Spend the approval and record the intent in one transaction, or do neither."""
    kind = _next_action(work, case_id)
    work.kill_here(KillPoint.BEFORE_INTENT, kind)
    with work.tx() as conn:
        send_id = _spend_approval(conn, case_id)
        settle(conn, case_id)
    if send_id is not None:
        work.kill_here(KillPoint.AFTER_INTENT, kind)
        drive(work, send_id)


def _next_action(work: Work, case_id: str) -> SendKind:
    with work.pool.connection() as conn:
        row = conn.execute("SELECT next_action FROM cases WHERE case_id = %s", (case_id,))
        return SendKind(store.only(row.fetchone())["next_action"])


def _spend_approval(conn: Conn, case_id: str) -> str | None:
    case = store.only(store.lock_case(conn, case_id))
    approval = store.live_approval(conn, case_id, lock=True)
    if case["state"] != "AWAITING_APPROVAL" or approval is None:
        return None
    if approval["status"] != "GRANTED" or store.open_send(conn, case_id) is not None:
        return None
    # The draft is hashed here again. What was approved is what goes, byte for byte.
    draft = store.draft_of(case)
    body = canonical.dumps(draft.payload).decode() if draft else ""
    problem = None
    if approval["expires_at"] <= clock.now(conn):
        problem = "EXPIRED"
    elif approval["action"] != case["next_action"]:
        problem = "OTHER_ACTION"
    elif approval["payload"] != body:
        problem = "PAYLOAD_CHANGED"
    if problem is not None:
        conn.execute(
            "UPDATE approvals SET status = %s WHERE approval_id = %s",
            ("EXPIRED" if problem == "EXPIRED" else "SUPERSEDED", approval["approval_id"]),
        )
        store.event(
            conn, case_id, "APPROVAL_VOID", approval_id=approval["approval_id"], reason=problem
        )
        store.set_state(conn, case_id, store.WORKING[case["next_action"]])
        return None
    spent = conn.execute(
        "UPDATE approvals SET status = 'CONSUMED', consumed_at = %(now)s"
        " WHERE approval_id = %(id)s AND status = 'GRANTED' AND expires_at > %(now)s RETURNING 1",
        {"id": approval["approval_id"], "now": clock.now(conn)},
    ).fetchone()
    if spent is None:
        return None
    kind = SendKind(approval["action"])
    send_id = _insert(
        conn,
        kind,
        approval["approval_id"],
        body,
        approval_id=approval["approval_id"],
        case_id=case_id,
        target=case["filing_id"] if kind is SendKind.AMEND else None,
    )
    store.set_state(conn, case_id, "SENDING")
    store.event(conn, case_id, "SENDING", kind=kind, send_id=send_id)
    return send_id


def remind(work: Work, case: Row) -> None:
    """The follow-up timer becomes a reminder and the next timer, together or not at all."""
    work.kill_here(KillPoint.BEFORE_INTENT, SendKind.REMIND)
    with work.case_tx(case) as (conn, now):
        send_id = _insert(
            conn,
            SendKind.REMIND,
            work.timer["timer_id"],
            "{}",
            case_id=now["case_id"],
            target=now["filing_id"],
        )
        work.finish(conn)
        filed_at = datetime.fromisoformat(work.timer["data"]["filed_at"])
        _next_follow_up(conn, now["case_id"], filed_at, work.timer["data"]["day"])
        settle(conn, now["case_id"])
    work.kill_here(KillPoint.AFTER_INTENT, SendKind.REMIND)
    drive(work, send_id)


def _next_follow_up(conn: Conn, case_id: str, filed_at: datetime, last_day: int) -> None:
    """Days 3 and 7, then weekly. Days that passed while nobody ran are not made up for."""
    now, day = clock.now(conn), last_day
    while day == last_day or filed_at + timedelta(days=day) <= now:
        day = next((d for d in FOLLOW_UP_DAYS if d > day), day + 7)
    store.wake(
        conn,
        store.case_resource(case_id),
        "FOLLOW_UP",
        filed_at + timedelta(days=day),
        case_id=case_id,
        data={"filed_at": filed_at.isoformat(), "day": day},
    )


def request_skill(work: Work, request: Row) -> None:
    with work.pool.connection() as conn:
        found = conn.execute(
            "SELECT send_id FROM sends WHERE request_id = %s", (request["request_id"],)
        ).fetchone()
    if found is None:
        work.kill_here(KillPoint.BEFORE_INTENT, SendKind.SKILL_REQUEST)
        with work.tx() as conn:
            send_id = _insert(
                conn,
                SendKind.SKILL_REQUEST,
                request["request_id"],
                work.timer["data"]["body"],
                request_id=request["request_id"],
            )
        work.kill_here(KillPoint.AFTER_INTENT, SendKind.SKILL_REQUEST)
    else:
        send_id = found["send_id"]
    drive(work, send_id)


# --- sending -----------------------------------------------------------------------------


def drive(work: Work, send_id: str) -> None:
    with work.pool.connection() as conn:
        send = _load(conn, send_id)
    looks_first = send["state"] == "IN_FLIGHT" and not send["skip_lookup"]
    if looks_first and not _may_send_again(work, send):
        return
    _transmit(work, send)


def _may_send_again(work: Work, send: Row) -> bool:
    """A request that may have left is looked up first (I4). True only after a definite no."""
    if send["kind"] == SendKind.SKILL_REQUEST:
        return True  # a peer answers a repeated request_id from its log, so asking is the lookup
    found = work.wire.look_up(send["idempotency_key"])
    if isinstance(found, Acked) and receipts.ack_fits(found.ack, send):
        _record(work, send, found.ack, how="LOOKUP")
        return False
    if isinstance(found, Absent):
        with work.tx() as conn:
            conn.execute("UPDATE sends SET lookup_tries = 0 WHERE send_id = %s", (send["send_id"],))
            store.event(conn, send["case_id"], "LOOKUP_ABSENT", send_id=send["send_id"])
        return True
    _count_unclear(work, send)
    return False


def _count_unclear(work: Work, send: Row) -> None:
    tries = send["lookup_tries"] + 1
    unclear = tries >= LOOKUP_TRIES
    case_id = send["case_id"]
    with work.tx() as conn:
        if case_id is not None:
            case = store.only(store.lock_case(conn, case_id))
            # Nobody can be asked about a closed case, so the agent keeps looking by itself.
            unclear = unclear and case["state"] not in store.CLOSED
        conn.execute(
            "UPDATE sends SET lookup_tries = %s, state = %s WHERE send_id = %s",
            (tries, "UNCLEAR" if unclear else "IN_FLIGHT", send["send_id"]),
        )
        if unclear:
            _mark_unclear(work, conn, send)
        elif case_id is None:
            work.again(conn, work.settings.retry_seconds * 2**tries)
        else:
            wait = work.settings.retry_seconds * 2 ** min(tries - 1, 20)
            settle(conn, case_id, min(wait, _LONGEST_WAIT))


def _mark_unclear(work: Work, conn: Conn, send: Row) -> None:
    case_id = send["case_id"]
    if case_id is None:
        conn.execute(
            "UPDATE skill_requests SET status = 'UNCLEAR' WHERE request_id = %s",
            (send["request_id"],),
        )
        work.finish(conn)
        return
    store.event(conn, case_id, "SEND_UNCLEAR", send_id=send["send_id"], kind=send["kind"])
    store.set_state(conn, case_id, "UNCLEAR")
    store.set_questions(conn, case_id, [Ask("SEND_UNCLEAR")])
    settle(conn, case_id)


def _transmit(work: Work, send: Row) -> None:
    kind, send_id, case_id = SendKind(send["kind"]), send["send_id"], send["case_id"]
    peer_url = None
    with work.tx() as conn:
        case = store.lock_case(conn, case_id) if case_id else None
        before = _load(conn, send_id, lock=True)["state"]
        if before not in ("INTENT", "IN_FLIGHT"):
            return
        if case is not None and _called_off(conn, case, send, before):
            return
        conn.execute(
            "UPDATE sends SET state = 'IN_FLIGHT', skip_lookup = false WHERE send_id = %s",
            (send_id,),
        )
        if kind is SendKind.SKILL_REQUEST:
            peer_url = store.only(
                conn.execute(
                    "SELECT p.url FROM skill_requests r JOIN peers p ON p.name = r.peer"
                    " WHERE r.request_id = %s",
                    (send["request_id"],),
                ).fetchone()
            )["url"]
    result = work.wire.send(
        kind,
        send["idempotency_key"],
        send["body"],
        filing_id=send["target_filing_id"],
        peer_url=peer_url,
        on_sent=lambda: work.kill_here(KillPoint.AFTER_REQUEST_SENT, kind),
    )
    match result:
        case Acked(ack) if receipts.ack_fits(ack, send):
            work.kill_here(KillPoint.AFTER_REPLY, kind)
            _record(work, send, ack, how="REPLY")
            work.kill_here(KillPoint.AFTER_RECORD, kind)
        case Answered(raw):
            work.kill_here(KillPoint.AFTER_REPLY, kind)
            _record_skills(work, send, raw)
            work.kill_here(KillPoint.AFTER_RECORD, kind)
        case NotSent():
            _wait_for_connection(work, send, before)
        case Refused(status, code):
            _rejected(work, send, status, code)
        case Acked() | Unknown():
            # Stays IN_FLIGHT, so the next step looks it up.
            if case_id is None:
                _count_unclear(work, send)
            else:
                with work.tx() as conn:
                    store.lock_case(conn, case_id)
                    store.event(conn, case_id, "REPLY_LOST", send_id=send_id)
                    settle(conn, case_id)


def _called_off(conn: Conn, case: Row, send: Row, state: str) -> bool:
    """The office does not have it, and it should not get it any more. Cancels the send if so."""
    case_id, closed = case["case_id"], case["state"] in store.CLOSED
    # An approval has a last day only until something may have left (I2).
    late = None
    if state == "INTENT" and not closed:
        late = conn.execute(
            "SELECT 1 FROM approvals WHERE approval_id = %s AND expires_at <= %s",
            (send["approval_id"], clock.now(conn)),
        ).fetchone()
    if not closed and late is None:
        return False
    conn.execute("UPDATE sends SET state = 'CANCELLED' WHERE send_id = %s", (send["send_id"],))
    if late is not None:
        store.event(
            conn, case_id, "APPROVAL_VOID", approval_id=send["approval_id"], reason="EXPIRED"
        )
        store.set_state(conn, case_id, store.WORKING[case["next_action"]])
    settle(conn, case_id)
    return True


def _wait_for_connection(work: Work, send: Row, before: str) -> None:
    """Nothing left this time. An earlier request may have, and then the send stays IN_FLIGHT."""
    tries = send["connect_tries"] + 1
    wait = min(work.settings.retry_seconds * 2 ** min(tries, 20), _LONGEST_WAIT)
    case_id = send["case_id"]
    with work.tx() as conn:
        if case_id is not None:
            store.lock_case(conn, case_id)
        conn.execute(
            "UPDATE sends SET state = %s, connect_tries = %s WHERE send_id = %s",
            (before, tries, send["send_id"]),
        )
        if case_id is None:
            work.again(conn, wait)
            return
        if tries == 1:
            store.event(conn, case_id, "OFFICE_UNREACHABLE", send_id=send["send_id"])
        settle(conn, case_id, wait)


def _rejected(work: Work, send: Row, status: int, code: str) -> None:
    """A definite no to the request itself. It is not a decision on the case."""
    case_id = send["case_id"]
    with work.tx() as conn:
        if case_id is None:
            conn.execute(
                "UPDATE sends SET state = 'REJECTED' WHERE send_id = %s", (send["send_id"],)
            )
            conn.execute(
                "UPDATE skill_requests SET status = 'REJECTED', outcome = %s WHERE request_id = %s",
                (Jsonb([{"code": code}]), send["request_id"]),
            )
            work.finish(conn)
            return
        case = store.only(store.lock_case(conn, case_id))
        conn.execute("UPDATE sends SET state = 'REJECTED' WHERE send_id = %s", (send["send_id"],))
        store.event(
            conn, case_id, "SEND_REJECTED", send_id=send["send_id"], status=status, reason=code
        )
        if case["state"] == "SENDING" and code == "ALREADY_DECIDED":
            # The answer to the first filing crossed this change to it. Go and read it.
            store.set_state(conn, case_id, "FILED")
            store.wake_case(conn, case_id, "POLL")
        elif case["state"] == "SENDING":
            store.set_state(conn, case_id, "NEEDS_INPUT")
            store.set_questions(conn, case_id, [Ask("SEND_REJECTED")])
        elif case["state"] == "UNCLEAR":
            store.set_state(conn, case_id, "FILED")
        settle(conn, case_id)


# --- recording ---------------------------------------------------------------------------


def _record(work: Work, send: Row, ack: Ack, how: str) -> None:
    case_id = send["case_id"]
    kind = SendKind(send["kind"])
    with work.tx() as conn:
        case = store.only(store.lock_case(conn, case_id))
        conn.execute(
            "UPDATE sends SET state = 'RECORDED', ack = %s WHERE send_id = %s",
            (Jsonb(ack.model_dump(mode="json")), send["send_id"]),
        )
        open_ = case["state"] not in store.CLOSED
        if kind is SendKind.REMIND:
            store.event(conn, case_id, "REMINDED", filing_id=ack.filing_id, how=how)
            if case["state"] == "UNCLEAR":
                store.set_state(conn, case_id, "FILED")
        else:
            now = clock.now(conn)
            conn.execute(
                "UPDATE cases SET filing_id = %s, filed_send_id = %s, state = %s"
                " WHERE case_id = %s",
                (
                    ack.filing_id,
                    send["send_id"],
                    "FILED" if open_ else case["state"],
                    case_id,
                ),
            )
            store.event(
                conn,
                case_id,
                "FILED" if open_ else "FILED_AFTER_CANCEL",
                kind=kind,
                filing_id=ack.filing_id,
                payload_hash=ack.payload_hash,
                how=how,
            )
            store.drop_timers(conn, case_id, "FOLLOW_UP", "POLL")
            if open_:
                _next_follow_up(conn, case_id, now, 0)
                store.wake_case(conn, case_id, "POLL")
        if open_:
            store.set_questions(conn, case_id, [])
        settle(conn, case_id)


def _record_skills(work: Work, send: Row, raw: bytes) -> None:
    """The peer's bytes meet the parser here and go no further. Only codes are kept."""
    with work.tx() as conn:
        key = store.only(
            conn.execute(
                "SELECT p.public_key FROM skill_requests r JOIN peers p ON p.name = r.peer"
                " WHERE r.request_id = %s",
                (send["request_id"],),
            ).fetchone()
        )["public_key"]
        outcome: list[dict[str, object]] = []
        try:
            good, bad = parse.parse_skill_response(
                raw,
                request_id=send["request_id"],
                on=registry.today(conn),
                expected_key=key,
            )
        except parse.SkillRejected as refusal:
            good, bad = [], [refusal.code]
        for signed in good:
            code = registry.admit(conn, signed)
            skill = signed.skill
            outcome.append({"code": code, "skill_id": skill.skill_id, "version": skill.version})
        for refused in bad:
            outcome.append({"code": refused.value})
            store.event(conn, None, "SKILL_REJECTED", reason=refused.value)
        conn.execute(
            "UPDATE sends SET state = 'RECORDED', ack = %s WHERE send_id = %s",
            (Jsonb({"answers": len(outcome)}), send["send_id"]),
        )
        conn.execute(
            "UPDATE skill_requests SET status = 'ANSWERED', outcome = %s WHERE request_id = %s",
            (Jsonb(outcome), send["request_id"]),
        )
        work.finish(conn)
