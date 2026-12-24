"""What a worker does for one timer. Each step reads, thinks outside any transaction, then writes
in one transaction that is refused if the case or the lease has moved on."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter, ValidationError

from theworker.agent import drafting, receipts, registry, sends, store
from theworker.agent.brain import BrainUnavailable, CheckDraft, listening
from theworker.agent.drafting import Ask, Draft, Paper
from theworker.agent.registry import Held
from theworker.agent.work import Work, settle
from theworker.common import canonical, clock, signing
from theworker.common.db import Conn, Row
from theworker.contracts import (
    DESK_FOR_TASK,
    AskUser,
    Check,
    CheckResult,
    FilingPayload,
    Move,
    Outcome,
    SignedDecision,
    SignedNotice,
    SkillStatus,
    Task,
)
from theworker.sarvam.tools import CheckOutcome, PaperOnFile
from theworker.skills import checks as checking
from theworker.skills import induce, parse

log = logging.getLogger("theworker.agent")

CHECK: TypeAdapter[Check] = TypeAdapter(Check)
NOTICE_SECONDS = 5.0
MIRROR_RETRY_SECONDS = 60.0
Wanted = list[tuple[Check, list[Move]]]


class _Judge:
    """Evaluates checks on this agent's date, asking the brain about each pair of names once."""

    def __init__(self, work: Work, on: date) -> None:
        self._work = work
        self.on = on
        self._names: dict[tuple[str, str], CheckResult] = {}

    def names(self, a: str, b: str) -> CheckResult:
        if (a, b) not in self._names:
            self._work.before_slow_call()
            try:
                self._names[a, b] = CheckResult(self._work.brain.names_match(a, b))
            except (BrainUnavailable, ValueError):
                self._names[a, b] = CheckResult.CANNOT_TELL
        return self._names[a, b]

    def check(self, check: Check, payload: FilingPayload) -> CheckResult:
        return checking.evaluate(check, payload, self.on, self.names)

    def skill(self, skill: Held, payload: FilingPayload) -> CheckResult | None:
        runs = checking.run(skill.body, payload, self.on, self.names)
        return checking.overall(r.result for r in runs) if runs else None


def _judge(work: Work) -> _Judge:
    with work.pool.connection() as conn:
        return _Judge(work, registry.today(conn))


def _stored(checks: Sequence[Mapping[str, Any]]) -> Wanted:
    return [
        (CHECK.validate_python(c["check"]), [store.MOVE.validate_python(m) for m in c["moves"]])
        for c in checks
    ]


def _storable(draft: CheckDraft | None, task: Task) -> Wanted:
    """A model's proposal, cut down to the checks and moves that make sense for the task."""
    if draft is None:
        return []
    proposed = [m for m in draft.on_fail if parse.unfit_part(m, task) is None]
    wanted: Wanted = []
    for check in draft.checks:
        if parse.unfit_part(check, task) is None:
            moves = {m.model_dump_json(): m for m in [*proposed, *induce.default_moves(check)]}
            wanted.append((check, list(moves.values())))
    return wanted


def _as_json(wanted: Wanted) -> Jsonb:
    return Jsonb(
        [
            {
                "check": c.model_dump(mode="json"),
                "moves": [m.model_dump(mode="json") for m in moves],
            }
            for c, moves in wanted
        ]
    )


# --- one step of a case ------------------------------------------------------------------


def step(work: Work) -> None:
    case_id = work.timer["case_id"]
    with work.pool.connection() as conn:
        case = store.only(
            conn.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,)).fetchone()
        )
        send = store.open_send(conn, case_id)
    if send is not None and send["state"] != "UNCLEAR":
        sends.drive(work, send["send_id"])
        return
    match case["state"]:
        case "INTAKE":
            with work.case_tx(case) as (conn, _):
                store.set_state(conn, case_id, "READING")
                store.event(conn, case_id, "READING", papers=len(store.papers(conn)))
                settle(conn, case_id)
        case "READING" | "FIXING" | "RULE_CHANGED":
            _prepare(work, case)
        case "REFUSED":
            _study_refusal(work, case)
        case "AWAITING_APPROVAL":
            sends.file_what_was_approved(work, case_id)
        case _:
            with work.tx() as conn:
                store.lock_case(conn, case_id)
                settle(conn, case_id)


@dataclass(frozen=True)
class _SkillLook:
    """What the live skills say about a draft."""

    said: list[tuple[Held, CheckResult]]
    warnings: list[dict[str, Any]]


def _ask_skills(
    judge: _Judge, skills: Sequence[Held], draft: Draft, papers: Sequence[Paper]
) -> _SkillLook:
    said: list[tuple[Held, CheckResult]] = []
    warnings: list[dict[str, Any]] = []
    for skill in skills:
        overall = judge.skill(skill, draft.payload)
        if overall is None:
            continue
        said.append((skill, overall))
        for check in skill.body.checks:
            result = judge.check(check, draft.payload)
            if result is CheckResult.PASS:
                continue
            moves = skill.body.on_fail or induce.default_moves(check)
            warnings.append(
                {
                    "skill_id": skill.body.skill_id,
                    "version": skill.body.version,
                    "check": check.model_dump(mode="json"),
                    "result": result.value,
                    "moves": [
                        m.model_dump(mode="json") for m in drafting.offers(moves, draft, papers)
                    ],
                }
            )
    return _SkillLook(said, warnings)


@dataclass
class _Desk:
    """What a model may see and try while it prepares a case: no values, and only a copy."""

    draft: Draft
    held: Sequence[Paper]
    checks: Sequence[Check]
    judge: _Judge

    @property
    def task(self) -> Task:
        return self.draft.payload.task

    def papers(self) -> list[PaperOnFile]:
        return [PaperOnFile(kind=p.kind, supplies=sorted(p.fields)) for p in self.held]

    def run_checks(self) -> list[CheckOutcome]:
        payload = self.draft.payload
        return [CheckOutcome(check=c, result=self.judge.check(c, payload)) for c in self.checks]

    def propose(self, move: Move) -> bool:
        if isinstance(move, AskUser):
            return True
        after = drafting.apply_move(self.draft, move, self.held)
        if after is None:
            return False
        self.draft = after
        return True


def _with_proposals(
    work: Work, judge: _Judge, draft: Draft, papers: Sequence[Paper], look: _SkillLook
) -> _SkillLook:
    """A hosted agent may add moves to a warning. Like the others, only the person can take them."""
    prepare = getattr(work.brain, "prepare", None)
    if not (work.settings.managed_agents and prepare and look.warnings):
        return look
    checks = [CHECK.validate_python(w["check"]) for w in look.warnings]
    work.before_slow_call()
    done = _try(lambda: prepare(_Desk(draft, papers, checks, judge)))
    if done is None:
        return look
    warnings = []
    for warning, check in zip(look.warnings, checks, strict=True):
        fitting = [m for m in done.moves if drafting.concerns(m, check)]
        offered = [m.model_dump(mode="json") for m in drafting.offers(fitting, draft, papers)]
        moves = warning["moves"] + [m for m in offered if m not in warning["moves"]]
        warnings.append({**warning, "moves": moves})
    return _SkillLook(look.said, warnings)


def _save_look(conn: Conn, case_id: str, payload: FilingPayload, look: _SkillLook) -> None:
    payload_hash = canonical.sha256_hex(payload)
    for skill, result in look.said:
        new = conn.execute(
            "INSERT INTO skill_runs (case_id, skill_id, version, payload_hash, result, at)"
            " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
            (case_id, *skill.key, payload_hash, result, clock.now(conn)),
        ).fetchone()
        if new is not None:
            store.event(
                conn,
                case_id,
                "SKILL_RAN",
                skill_id=skill.body.skill_id,
                version=skill.body.version,
                result=result,
            )
    conn.execute(
        "UPDATE cases SET warnings = %s WHERE case_id = %s", (Jsonb(look.warnings), case_id)
    )


def _prepare(work: Work, case: Row) -> None:
    """Bring the draft to the point where the person can approve it, or ask what is missing."""
    task, case_id, action = Task(case["task"]), case["case_id"], case["next_action"]
    with work.tx() as conn:
        registry.expire(conn)
    with work.pool.connection() as conn:
        papers = store.papers(conn)
        edits = store.edits(conn, case_id)
        skills = registry.live(conn, task)
        filed = store.filed_send(conn, case)
        untested = _untested_drafts(conn, case_id)
    draft = store.draft_of(case)
    asks: list[Ask] = []
    if draft is None or not case["draft_complete"]:
        checklist = work.wire.checklist(task)
        if checklist is None:
            with work.case_tx(case) as (conn, _):
                settle(conn, case_id, work.settings.retry_seconds * 5)
            return
        said = store.FIELDS.validate_python(case["said"])
        draft, asks = drafting.build(checklist, papers, said, case["heard"])
        for move in edits:
            draft = drafting.apply_move(draft, move, papers) or draft
        asks = [a for a in asks if a.doc is None or not _attached(draft, a)]
    if asks:
        with work.case_tx(case) as (conn, _):
            store.save_draft(conn, case_id, draft, complete=False)
            store.supersede_approval(conn, case_id)
            store.set_state(conn, case_id, "NEEDS_INPUT")
            store.set_questions(conn, case_id, asks)
            settle(conn, case_id)
        return

    judge = _judge(work)
    with work.pool.connection() as conn:
        notice = store.notice_for(conn, task, draft.payload.edition)
    wanted = _stored(case["fix_checks"]) + (_stored(notice["checks"]) if notice else [])
    repaired = drafting.repair(draft, wanted, papers, judge.check)
    draft = repaired.draft
    skips = list(case["skips"])
    asks = []
    for fault in repaired.left:
        ask = drafting.ask_about(fault, draft.payload, skips)
        if ask.key not in skips and ask not in asks:
            asks.append(ask)
    if notice and not notice["checks"] and action == "AMEND" and "RULE_UNCLEAR" not in skips:
        asks.append(Ask("RULE_UNCLEAR"))
    if action == "AMEND" and filed is not None and notice and not asks and not repaired.left:
        original = FilingPayload.model_validate_json(filed["body"])
        if notice["checks"] and _only_more_known(original, draft.payload):
            _nothing_to_do(work, case, notice, original)
            return
    look = _ask_skills(judge, skills, draft, papers)
    look = _with_proposals(work, judge, draft, papers, look)
    proven = [
        s
        for s in untested
        if all(judge.check(c, draft.payload) is CheckResult.PASS for c in s.body.checks)
    ]
    with work.case_tx(case) as (conn, _):
        store.save_draft(conn, case_id, draft, complete=True)
        if case["first_draft"] is None and not edits:
            conn.execute("UPDATE cases SET first_draft = draft WHERE case_id = %s", (case_id,))
        for move in repaired.applied:
            store.event(conn, case_id, "FIX_APPLIED", move=move)
        _save_look(conn, case_id, draft.payload, look)
        store.set_questions(conn, case_id, asks)
        if asks:
            store.supersede_approval(conn, case_id)
            store.set_state(conn, case_id, "NEEDS_INPUT")
        else:
            for skill in proven:
                store.event(
                    conn,
                    case_id,
                    "CHECK_PROVEN",
                    skill_id=skill.body.skill_id,
                    version=skill.body.version,
                    refused="FAIL",
                    fixed="PASS",
                )
                store.ask_about_skill(conn, "ACTIVATE_SKILL", skill.body, case_id)
            store.set_state(conn, case_id, "AWAITING_APPROVAL")
            store.ask_to_send(conn, case_id, action, draft.payload)
        settle(conn, case_id)


def _attached(draft: Draft, ask: Ask) -> bool:
    return any(a.kind is ask.doc for a in draft.payload.attachments)


def _untested_drafts(conn: Conn, case_id: str) -> list[Held]:
    """Checks learned from this case that the person has not been asked about yet."""
    rows = conn.execute(
        "SELECT s.skill_id, s.version FROM skills s WHERE s.source_case = %s"
        " AND s.status = 'draft' AND s.origin = 'learned' AND NOT EXISTS"
        " (SELECT 1 FROM approvals a WHERE a.skill_id = s.skill_id"
        "  AND a.skill_version = s.version)",
        (case_id,),
    ).fetchall()
    return [h for r in rows if (h := registry.get(conn, r["skill_id"], r["version"]))]


def _only_more_known(filed: FilingPayload, draft: FilingPayload) -> bool:
    """True if the draft differs from the filing only by its edition or an answer it lacked."""
    return (
        filed.attachments == draft.attachments
        and filed.declarations == draft.declarations
        and all(draft.fields.get(k) == v for k, v in filed.fields.items())
    )


# --- after a refusal ---------------------------------------------------------------------


def _study_refusal(work: Work, case: Row) -> None:
    """The letter is data. What comes back is a check, kept only if it FAILs on what was refused."""
    task, case_id = Task(case["task"]), case["case_id"]
    judge = _judge(work)
    with work.pool.connection() as conn:
        send = store.only(store.filed_send(conn, case))
        decided = store.only(
            conn.execute(
                "SELECT * FROM decisions WHERE filing_id = %s", (case["filing_id"],)
            ).fetchone()
        )
        skills = registry.live(conn, task)
    refused = FilingPayload.model_validate_json(send["body"])
    letter = SignedDecision.model_validate(decided["signed"]).decision.letter_text
    work.before_slow_call()
    sort = _try(lambda: work.brain.sort_refusal(letter))
    proposal = _try(lambda: work.brain.draft_check(letter, refused))
    wanted = [
        (c, moves)
        for c, moves in _storable(proposal, task)
        if judge.check(c, refused) is CheckResult.FAIL
    ]
    checks = [c for c, _ in wanted]
    said = {s.key: r for s in skills if (r := judge.skill(s, refused)) is not None}
    with work.case_tx(case) as (conn, _):
        if sort is not None:
            store.event(conn, case_id, "REFUSAL_SORTED", kind=sort.kind, by=sort.by)
        registry.learn_from_decision(
            conn, decided["decision_id"], Outcome.REFUSED, said, refused_for=checks
        )
        if wanted and proposal is not None:
            conn.execute(
                "UPDATE cases SET fix_checks = %s WHERE case_id = %s", (_as_json(wanted), case_id)
            )
            body = _place_learned(work, conn, refused, checks, proposal.on_fail, judge, case_id)
            store.event(
                conn,
                case_id,
                "CHECK_DRAFTED",
                checks=[c.model_dump(mode="json") for c in checks],
                refused="FAIL",
                by=proposal.by,
                **({"skill_id": body[0], "version": body[1]} if body else {}),
            )
            store.set_state(conn, case_id, "FIXING")
        else:
            store.event(conn, case_id, "LETTER_NOT_UNDERSTOOD")
            store.set_state(conn, case_id, "NEEDS_INPUT")
            store.set_questions(conn, case_id, [Ask("REFUSAL_UNCLEAR")])
        settle(conn, case_id)


def _place_learned(
    work: Work,
    conn: Conn,
    refused: FilingPayload,
    checks: Sequence[Check],
    on_fail: Sequence[Move],
    judge: _Judge,
    case_id: str,
) -> tuple[str, int] | None:
    own_key = work.settings.key.public_key
    place = registry.place_for(conn, own_key, refused.task, refused.edition, checks, "learned")
    if place is None:
        return None
    body = induce.from_refusal(
        refused,
        checks,
        on_fail,
        on=judge.on,
        match_names=judge.names,
        skill_id=place[0],
        version=place[1],
    )
    if body is None:
        return None
    registry.add_draft(conn, body, "learned", own_key, case_id)
    return body.skill_id, body.version


def _try[T](ask: Callable[[], T]) -> T | None:
    """A model that fails or breaks its schema has proposed nothing."""
    try:
        return ask()
    except BrainUnavailable as error:
        log.info("code=BRAIN_UNAVAILABLE reason=%s", error.code)
    except (ValidationError, ValueError) as error:
        log.warning("code=BRAIN_BAD_REPLY error=%s", type(error).__name__)
    return None


# --- watching a filing -------------------------------------------------------------------


def _watched(work: Work) -> tuple[Row, Row | None, Row | None]:
    with work.pool.connection() as conn:
        case = store.only(
            conn.execute(
                "SELECT * FROM cases WHERE case_id = %s", (work.timer["case_id"],)
            ).fetchone()
        )
        return case, store.open_send(conn, case["case_id"]), store.filed_send(conn, case)


def poll(work: Work) -> None:
    case, open_send, filed = _watched(work)
    if case["state"] in store.CLOSED or filed is None:
        with work.tx() as conn:
            work.finish(conn)
        return
    if open_send is None and _take_decision(work, case, filed):
        return
    with work.tx() as conn:
        work.again(conn, work.settings.poll_seconds)


def follow_up(work: Work) -> None:
    case, open_send, filed = _watched(work)
    if case["state"] in store.CLOSED or filed is None:
        with work.tx() as conn:
            work.finish(conn)
        return
    if open_send is None and _take_decision(work, case, filed):
        return
    if open_send is not None or case["state"] != "FILED":
        # The person has something to answer first. The reminder can wait a moment.
        with work.tx() as conn:
            work.again(conn, work.settings.poll_seconds)
        return
    sends.remind(work, case)


def _take_decision(work: Work, case: Row, filed: Row) -> bool:
    """True when the office has decided this very filing and its signature holds."""
    with work.pool.connection() as conn:
        known = conn.execute(
            "SELECT 1 FROM decisions WHERE filing_id = %s", (case["filing_id"],)
        ).fetchone()
    if known is not None:
        with work.tx() as conn:
            work.finish(conn)
        return True
    view = work.wire.filing(case["filing_id"])
    if view is None or view.decision is None:
        return False
    signed = view.decision
    problem = receipts.why_not(
        signed,
        work.settings.office_public_key,
        send=filed,
        filing_id=case["filing_id"],
        task=Task(case["task"]),
    )
    if problem is not None:
        _refuse_receipt(work, case, signed, problem)
        return False
    judge = _judge(work)
    payload = FilingPayload.model_validate_json(filed["body"])
    with work.pool.connection() as conn:
        skills = registry.live(conn, payload.task)
        before = _runs(conn, case["case_id"])
    said: dict[tuple[str, int], CheckResult] = {}
    for skill in skills:
        result = before.get((*skill.key, filed["payload_hash"])) or judge.skill(skill, payload)
        if result is not None:
            said[skill.key] = result
    caught = frozenset(
        (i, v)
        for (i, v, payload_hash), result in before.items()
        if result is CheckResult.FAIL and payload_hash != filed["payload_hash"]
    )
    with work.case_tx(case) as (conn, _):
        _close_or_reopen(conn, case, signed, payload, said, caught)
    return True


def _runs(conn: Conn, case_id: str) -> dict[tuple[str, int, str], CheckResult]:
    rows = conn.execute("SELECT * FROM skill_runs WHERE case_id = %s", (case_id,)).fetchall()
    return {
        (r["skill_id"], r["version"], r["payload_hash"]): CheckResult(r["result"]) for r in rows
    }


def _refuse_receipt(work: Work, case: Row, signed: SignedDecision, problem: str) -> None:
    digest = canonical.sha256_hex(signed)
    log.warning("code=RECEIPT_REFUSED case=%s reason=%s", case["case_id"], problem)
    with work.tx() as conn:
        seen = conn.execute(
            "SELECT 1 FROM events WHERE case_id = %s AND code = 'RECEIPT_REFUSED'"
            " AND data ->> 'digest' = %s",
            (case["case_id"], digest),
        ).fetchone()
        if seen is None:
            store.event(conn, case["case_id"], "RECEIPT_REFUSED", reason=problem, digest=digest)


def _close_or_reopen(
    conn: Conn,
    case: Row,
    signed: SignedDecision,
    payload: FilingPayload,
    said: Mapping[tuple[str, int], CheckResult],
    caught: frozenset[tuple[str, int]],
) -> None:
    case_id, decision = case["case_id"], signed.decision
    conn.execute(
        "INSERT INTO decisions (decision_id, case_id, filing_id, outcome, signed, received_at)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (
            decision.decision_id,
            case_id,
            decision.filing_id,
            decision.outcome,
            Jsonb(signed.model_dump(mode="json")),
            clock.now(conn),
        ),
    )
    store.drop_timers(conn, case_id, "POLL", "FOLLOW_UP")
    store.supersede_approval(conn, case_id)
    store.set_questions(conn, case_id, [])
    if decision.outcome is Outcome.ACCEPTED:
        conn.execute(
            "UPDATE cases SET state = 'DONE', receipt_decision_id = %s,"
            " receipt_outcome = 'ACCEPTED', draft = %s, warnings = '[]' WHERE case_id = %s",
            (decision.decision_id, Jsonb(payload.model_dump(mode="json")), case_id),
        )
        store.event(conn, case_id, "ACCEPTED", decision_id=decision.decision_id)
        registry.learn_from_decision(
            conn, decision.decision_id, decision.outcome, said, caught=caught
        )
        store.wake_case(conn, case_id, "LEARN")
    else:
        conn.execute(
            "UPDATE cases SET state = 'REFUSED', next_action = 'REFILE', draft = %s,"
            " draft_complete = true, warnings = '[]', skips = '[]', fix_checks = '[]'"
            " WHERE case_id = %s",
            (Jsonb(payload.model_dump(mode="json")), case_id),
        )
        store.event(
            conn,
            case_id,
            "REFUSED",
            decision_id=decision.decision_id,
            letter_text=decision.letter_text,
            letter_lang=decision.letter_lang,
        )
    settle(conn, case_id)


# --- rule changes ------------------------------------------------------------------------


def notices(work: Work) -> None:
    """Look for new notices about tasks that this person has open."""
    with work.pool.connection() as conn:
        tasks = conn.execute(
            "SELECT DISTINCT task FROM cases WHERE state NOT IN ('DONE', 'CANCELLED')"
        ).fetchall()
        seen = {r["doc_hash"] for r in conn.execute("SELECT doc_hash FROM notices").fetchall()}
    for row in tasks:
        task = Task(row["task"])
        for item in work.wire.notices(task):
            try:
                digest = canonical.sha256_hex(item)
            except ValueError:
                continue
            if digest not in seen:
                _take_notice(work, task, item, digest)
    with work.tx() as conn:
        work.again(conn, NOTICE_SECONDS)


def _take_notice(work: Work, task: Task, item: Any, digest: str) -> None:
    signed, problem = _verified(item, task, work.settings.office_public_key)
    if signed is None:
        log.warning("code=NOTICE_IGNORED reason=%s", problem)
        with work.tx() as conn:
            conn.execute(
                "INSERT INTO notices (doc_hash, status, seen_at) VALUES (%s, 'IGNORED', %s)"
                " ON CONFLICT DO NOTHING",
                (digest, clock.now(conn)),
            )
            store.event(conn, None, "NOTICE_IGNORED", reason=problem)
        return
    notice = signed.notice
    work.before_slow_call()
    wanted: Wanted = []
    for text in (notice.text_en, notice.text_hi):
        wanted = _storable(_try(lambda t=text: work.brain.check_from_notice(t, task)), task)  # type: ignore[misc]
        if wanted:
            break
    with work.tx() as conn:
        new = conn.execute(
            "INSERT INTO notices (doc_hash, notice_id, status, task, new_edition, signed, checks,"
            " seen_at) VALUES (%s, %s, 'VERIFIED', %s, %s, %s, %s, %s)"
            " ON CONFLICT DO NOTHING RETURNING 1",
            (
                digest,
                notice.notice_id,
                task,
                notice.new_edition,
                Jsonb(signed.model_dump(mode="json")),
                _as_json(wanted),
                clock.now(conn),
            ),
        ).fetchone()
        if new is None:
            return
        for row in conn.execute(
            "SELECT case_id FROM cases WHERE task = %s AND state NOT IN ('DONE', 'CANCELLED')",
            (task,),
        ).fetchall():
            store.wake_case(
                conn, row["case_id"], f"RULE:{notice.notice_id}", notice_id=notice.notice_id
            )


def _verified(item: Any, task: Task, office_key: str) -> tuple[SignedNotice | None, str]:
    try:
        signed = SignedNotice.model_validate(item)
    except ValidationError:
        return None, "BAD_SCHEMA"
    notice = signed.notice
    if not signing.verify(office_key, notice, signed.signature):
        return None, "BAD_SIGNATURE"
    if notice.task is not task or notice.desk is not DESK_FOR_TASK[task]:
        return None, "OTHER_DESK"
    if notice.new_edition <= notice.old_edition:
        return None, "OLD_EDITION"
    return signed, ""


def rule(work: Work) -> None:
    """Does a verified rule change touch this case? Judge what was filed, not what is remembered."""
    case, open_send, filed = _watched(work)
    case_id = case["case_id"]
    if case["state"] in store.CLOSED:
        with work.tx() as conn:
            work.finish(conn)
        return
    if open_send is not None or case["state"] in ("SENDING", "UNCLEAR", "REFUSED"):
        with work.tx() as conn:
            work.again(conn, work.settings.retry_seconds)
        return
    with work.pool.connection() as conn:
        notice = store.only(
            conn.execute(
                "SELECT * FROM notices WHERE notice_id = %s", (work.timer["data"]["notice_id"],)
            ).fetchone()
        )
    edition, wanted = notice["new_edition"], _stored(notice["checks"])
    if case["state"] != "FILED" or filed is None:
        with work.case_tx(case) as (conn, _):
            _redraft_for(conn, case, edition)
            work.finish(conn)
            settle(conn, case_id)
        return
    payload = FilingPayload.model_validate_json(filed["body"])
    judge = _judge(work)
    if payload.edition >= edition:
        with work.tx() as conn:
            work.finish(conn)
        return
    result = checking.overall(judge.check(c, payload) for c, _ in wanted)
    if result is CheckResult.PASS:
        _nothing_to_do(work, case, notice, payload)
        return
    with work.case_tx(case) as (conn, _):
        amended = drafting.change(payload, edition=edition)
        sources = (store.draft_of(case) or Draft(payload)).sources
        store.save_draft(conn, case_id, Draft(amended, sources), complete=True)
        conn.execute(
            "UPDATE cases SET state = 'RULE_CHANGED', next_action = 'AMEND', skips = '[]',"
            " fix_checks = '[]' WHERE case_id = %s",
            (case_id,),
        )
        store.event(
            conn,
            case_id,
            "RULE_CHANGED",
            notice_id=notice["notice_id"],
            edition=edition,
            result=result,
            checks=[c.model_dump(mode="json") for c, _ in wanted],
            respond_by=notice["signed"]["notice"]["respond_by"],
        )
        work.finish(conn)
        settle(conn, case_id)


def _redraft_for(conn: Conn, case: Row, edition: str) -> None:
    """The rule changed under a draft. Whatever was approved was for the old form."""
    case_id, draft = case["case_id"], store.draft_of(case)
    if case["next_action"] == "FILE":
        conn.execute(
            "UPDATE cases SET draft_complete = false, state = 'READING' WHERE case_id = %s",
            (case_id,),
        )
    elif draft is not None and draft.payload.edition < edition:
        newer = Draft(drafting.change(draft.payload, edition=edition), draft.sources)
        store.save_draft(conn, case_id, newer, complete=True)
        store.set_state(conn, case_id, store.WORKING[case["next_action"]])


def _nothing_to_do(work: Work, case: Row, notice: Row, filed: FilingPayload) -> None:
    case_id = case["case_id"]
    reasons = [_why_it_passes(c, filed) for c, _ in _stored(notice["checks"])]
    with work.case_tx(case) as (conn, _):
        store.event(
            conn,
            case_id,
            "NOTHING_TO_DO",
            notice_id=notice["notice_id"],
            edition=notice["new_edition"],
            result="PASS",
            reasons=reasons,
        )
        store.supersede_approval(conn, case_id)
        store.set_questions(conn, case_id, [])
        store.save_draft(
            conn, case_id, Draft(filed, (store.draft_of(case) or Draft(filed)).sources), True
        )
        store.set_state(conn, case_id, "FILED")
        if work.timer["kind"].startswith("RULE:"):
            work.finish(conn)
        settle(conn, case_id)


def _why_it_passes(check: Check, filed: FilingPayload) -> dict[str, Any]:
    condition = getattr(check, "when_true", None)
    met = {"check": check.model_dump(mode="json")}
    if condition is not None and filed.fields.get(condition) is not True:
        return {"code": "DOES_NOT_APPLY", "field": condition.value, "value": False, **met}
    return {"code": "ALREADY_MET", **met}


# --- learning from successes, and small timers ---------------------------------------------


def learn(work: Work) -> None:
    """After an acceptance: has the person made the same change to three accepted drafts?"""
    case_id = work.timer["case_id"]
    with work.pool.connection() as conn:
        case = store.only(
            conn.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,)).fetchone()
        )
        rows = conn.execute(
            "SELECT c.case_id, c.first_draft, c.draft, d.received_at FROM cases c"
            " JOIN decisions d ON d.decision_id = c.receipt_decision_id"
            " WHERE c.task = %s AND c.state = 'DONE' AND c.first_draft IS NOT NULL"
            " ORDER BY d.received_at",
            (case["task"],),
        ).fetchall()
        moves = {
            r["case_id"]: tuple(
                store.MOVE.validate_python(e["move"])
                for e in conn.execute(
                    "SELECT move FROM case_edits WHERE case_id = %s AND via = 'MOVE'"
                    " ORDER BY edit_id",
                    (r["case_id"],),
                ).fetchall()
            )
            for r in rows
        }
    traces = []
    for r in rows:
        accepted = FilingPayload.model_validate(r["draft"])
        # Only the person's own edits teach here. A case without one can still prove a rule wrong.
        first = FilingPayload.model_validate(r["first_draft"]) if moves[r["case_id"]] else accepted
        traces.append(
            induce.SuccessTrace(first, accepted, r["received_at"].date(), moves[r["case_id"]])
        )
    judge = _judge(work)
    body = induce.from_successes(traces, match_names=judge.names)
    with work.tx() as conn:
        work.finish(conn)
        if body is None:
            return
        own_key = work.settings.key.public_key
        place = registry.place_for(
            conn, own_key, body.task, body.edition, body.checks, "self_proposed"
        )
        if place is None:
            return
        body = body.model_copy(update={"skill_id": place[0] or body.skill_id, "version": place[1]})
        registry.add_draft(conn, body, "self_proposed", own_key, case_id)
        store.event(conn, case_id, "SKILL_PROPOSED", skill_id=body.skill_id, version=body.version)
        store.ask_about_skill(conn, "ACTIVATE_SKILL", body, case_id)


def recheck(work: Work) -> None:
    """The live skills changed while a draft waits. Refresh the warnings; keep the approval."""
    case_id = work.timer["case_id"]
    with work.tx() as conn:
        registry.expire(conn)
    with work.pool.connection() as conn:
        case = store.only(
            conn.execute("SELECT * FROM cases WHERE case_id = %s", (case_id,)).fetchone()
        )
        papers = store.papers(conn)
        skills = registry.live(conn, Task(case["task"]))
    draft = store.draft_of(case)
    waiting = case["state"] in ("AWAITING_APPROVAL", "NEEDS_INPUT") and case["draft_complete"]
    look = None
    if waiting and draft is not None:
        look = _ask_skills(_judge(work), skills, draft, papers)
    with work.case_tx(case) as (conn, _):
        if look is not None and draft is not None:
            _save_look(conn, case_id, draft.payload, look)
        work.finish(conn)


def credit(work: Work) -> None:
    """A check that the person approved after its own case was accepted has its evidence already."""
    skill_id, version = work.resource.removeprefix("skill:"), work.timer["data"]["version"]
    with work.pool.connection() as conn:
        skill = registry.get(conn, skill_id, version)
        row = conn.execute(
            "SELECT c.draft, c.receipt_decision_id FROM cases c WHERE c.case_id = %s"
            " AND c.state = 'DONE'",
            (skill.source_case if skill else None,),
        ).fetchone()
    result = None
    if skill is not None and row is not None and skill.status is SkillStatus.CANDIDATE:
        result = _judge(work).skill(skill, FilingPayload.model_validate(row["draft"]))
    with work.tx() as conn:
        if skill is not None and row is not None and result is not None:
            registry.learn_from_decision(
                conn, row["receipt_decision_id"], Outcome.ACCEPTED, {skill.key: result}
            )
        work.finish(conn)


def mirror(work: Work) -> None:
    """Bring the copy at Sarvam, if there is one, in line with the skill that runs here."""
    skill_id = work.resource.removeprefix("skill:")
    copy = getattr(work.brain, "mirror_skill", None)
    if copy is not None:
        with work.pool.connection() as conn:
            skill, on = registry.active(conn, skill_id), registry.today(conn)
        work.before_slow_call()
        if skill is None:
            result = work.brain.unmirror_skill(skill_id)  # type: ignore[attr-defined]
        else:
            result = copy(skill.body, skill.status, on)
        log.info("code=SKILL_MIRROR skill=%s result=%s", skill_id, result)
        if result == "FAILED":
            with work.tx() as conn:
                work.again(conn, MIRROR_RETRY_SECONDS)
            return
    with work.tx() as conn:
        work.finish(conn)


def expiry(work: Work) -> None:
    """An approval ran out. The case is not lost: ask again with a fresh card."""
    case_id = work.timer["case_id"]
    with work.tx() as conn:
        now = clock.now(conn)
        case = store.lock_case(conn, case_id) if case_id else None
        column = "case_id" if case_id else "skill_id"
        value = case_id or work.resource.removeprefix("skill:")
        rows = conn.execute(
            f"SELECT * FROM approvals WHERE {column} = %s"  # noqa: S608
            " AND (skill_id IS NULL) = %s AND status IN ('PENDING', 'GRANTED') FOR UPDATE",
            (value, case_id is not None),
        ).fetchall()
        work.finish(conn)
        for row in rows:
            if row["expires_at"] > now:
                store.wake(conn, work.resource, "EXPIRY", row["expires_at"], case_id=case_id)
                continue
            conn.execute(
                "UPDATE approvals SET status = 'EXPIRED' WHERE approval_id = %s",
                (row["approval_id"],),
            )
            store.event(
                conn,
                row["case_id"],
                "APPROVAL_VOID",
                approval_id=row["approval_id"],
                reason="EXPIRED",
            )
            if row["action"] == "ACTIVATE_SKILL":
                skill = registry.get(conn, row["skill_id"], row["skill_version"])
                if skill is not None and skill.status is SkillStatus.DRAFT:
                    store.ask_about_skill(conn, "ACTIVATE_SKILL", skill.body, row["case_id"])
            elif case is not None and case["state"] == "AWAITING_APPROVAL":
                store.set_state(conn, case_id, store.WORKING[case["next_action"]])
        if case is not None:
            settle(conn, case_id)


def peer(work: Work) -> None:
    with work.pool.connection() as conn:
        request = store.only(
            conn.execute(
                "SELECT * FROM skill_requests WHERE request_id = %s",
                (work.resource.removeprefix("request:"),),
            ).fetchone()
        )
    if request["status"] == "QUEUED":
        sends.request_skill(work, request)
    else:
        with work.tx() as conn:
            work.finish(conn)


HANDLERS: Mapping[str, Callable[[Work], None]] = {
    "STEP": step,
    "POLL": poll,
    "FOLLOW_UP": follow_up,
    "NOTICES": notices,
    "RULE": rule,
    "LEARN": learn,
    "RECHECK": recheck,
    "CREDIT": credit,
    "EXPIRY": expiry,
    "MIRROR": mirror,
    "PEER": peer,
}


def run(work: Work) -> None:
    with listening() as answers:
        HANDLERS[work.timer["kind"].partition(":")[0]](work)
    if answers:
        with work.tx() as conn:
            store.brain_answers(conn, work.timer["case_id"], answers)
