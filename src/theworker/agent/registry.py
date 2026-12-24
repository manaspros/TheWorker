"""The skills this agent holds: versions, status, evidence and which version runs.

`theworker.skills.life` decides every status change. This module only stores what it says.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from theworker.agent import store
from theworker.common import clock
from theworker.common.db import Conn, Row
from theworker.common.errors import ApiError
from theworker.common.signing import Keypair
from theworker.contracts import (
    Check,
    CheckResult,
    EvidenceCounts,
    Outcome,
    SignedSkill,
    SkillBody,
    SkillStatus,
    Task,
)
from theworker.skills import induce, life, sign
from theworker.skills.life import SkillEvent


@dataclass(frozen=True)
class Held:
    body: SkillBody
    status: SkillStatus
    origin: str
    source_case: str | None

    @property
    def key(self) -> tuple[str, int]:
        return self.body.skill_id, self.body.version


def _held(row: Row) -> Held:
    return Held(
        SkillBody.model_validate(row["body"]),
        SkillStatus(row["status"]),
        row["origin"],
        row["source_case"],
    )


def today(conn: Conn) -> date:
    return clock.now(conn).date()


def last_day(learned_on: date) -> date:
    """The end of a month, so that a shared skill does not give away the day it was learned."""
    end = learned_on + timedelta(days=induce.DEFAULT_LIFE_DAYS)
    return (end.replace(day=1) + timedelta(days=31)).replace(day=1) - timedelta(days=1)


def get(conn: Conn, skill_id: str, version: int, lock: bool = False) -> Held | None:
    query = "SELECT * FROM skills WHERE skill_id = %s AND version = %s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (skill_id, version)).fetchone()
    return _held(row) if row else None


def active(conn: Conn, skill_id: str) -> Held | None:
    row = conn.execute(
        "SELECT active_version FROM skill_pointers WHERE skill_id = %s", (skill_id,)
    ).fetchone()
    return get(conn, skill_id, row["active_version"]) if row else None


def _set(conn: Conn, skill: Held, status: SkillStatus) -> None:
    conn.execute(
        "UPDATE skills SET status = %s WHERE skill_id = %s AND version = %s",
        (status, *skill.key),
    )
    store.event(
        conn,
        skill.source_case,
        "SKILL_STATUS",
        skill_id=skill.body.skill_id,
        version=skill.body.version,
        old=skill.status,
        new=status,
    )
    store.wake(conn, f"skill:{skill.body.skill_id}", "MIRROR", clock.now(conn))


def _insert(
    conn: Conn,
    body: SkillBody,
    status: SkillStatus,
    origin: str,
    author_key: str,
    source_case: str | None = None,
    claimed: Mapping[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO skills (skill_id, version, body, status, origin, claimed, author_key,"
        " source_case, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            body.skill_id,
            body.version,
            Jsonb(body.model_dump(mode="json")),
            status,
            origin,
            Jsonb(dict(claimed)) if claimed is not None else None,
            author_key,
            source_case,
            clock.now(conn),
        ),
    )


def _point(conn: Conn, skill_id: str, version: int) -> None:
    conn.execute(
        "INSERT INTO skill_pointers (skill_id, active_version) VALUES (%s, %s)"
        " ON CONFLICT (skill_id) DO UPDATE SET active_version = EXCLUDED.active_version",
        (skill_id, version),
    )


def expire(conn: Conn) -> None:
    for row in conn.execute(
        "SELECT * FROM skills WHERE status IN ('candidate', 'supported', 'suspended')"
        " AND (body ->> 'expires_on')::date < %s FOR UPDATE",
        (today(conn),),
    ).fetchall():
        skill = _held(row)
        _set(conn, skill, life.next_status(skill.status, SkillEvent.EXPIRY_PASSED))


def live(conn: Conn, task: Task) -> list[Held]:
    """The versions that may run now: pointed at, candidate or supported, and not expired."""
    rows = conn.execute(
        "SELECT s.* FROM skills s JOIN skill_pointers p"
        " ON p.skill_id = s.skill_id AND p.active_version = s.version"
        " WHERE s.status IN ('candidate', 'supported') AND s.body ->> 'task' = %s"
        " AND (s.body ->> 'expires_on')::date >= %s ORDER BY s.created_at, s.skill_id",
        (task, today(conn)),
    ).fetchall()
    return [_held(r) for r in rows]


# --- new skills --------------------------------------------------------------------------


def _subject(check: Check) -> str:
    """What a check is about, without its limits: two versions of one rule share a subject."""
    return check.model_dump_json(exclude={"max_days", "on_or_after", "waived_by"})


def _rules(checks: Sequence[Check]) -> set[str]:
    return {c.model_dump_json() for c in checks}


def place_for(
    conn: Conn, own_key: str, task: Task, edition: str, checks: Sequence[Check], origin: str
) -> tuple[str | None, int] | None:
    """Where a new draft goes: a new skill, or the next version of one about the same thing.

    None when it would only repeat what is already held, or what the person has turned down.
    """
    rows = conn.execute(
        "SELECT * FROM skills WHERE body ->> 'task' = %s AND body ->> 'edition' = %s"
        " ORDER BY version",
        (task, edition),
    ).fetchall()
    next_version: tuple[str | None, int] = (None, 1)
    for row in rows:
        held = _held(row)
        gone = held.status in (SkillStatus.SUSPENDED, SkillStatus.EXPIRED)
        repeats = _rules(held.body.checks) == _rules(checks)
        if repeats and (origin == "self_proposed" or not gone):
            return None
        same = {_subject(c) for c in held.body.checks} == {_subject(c) for c in checks}
        if same and row["author_key"] == own_key:
            next_version = (held.body.skill_id, held.body.version + 1)
    return next_version


def add_draft(
    conn: Conn, body: SkillBody, origin: str, author_key: str, source_case: str | None
) -> None:
    _insert(conn, body, life.next_status(None, SkillEvent.LEARNED), origin, author_key, source_case)


def admit(conn: Conn, signed: SignedSkill) -> str:
    """A verified skill from a peer. Its status and counts are stored as claims and never used."""
    body = signed.skill
    rows = conn.execute(
        "SELECT * FROM skills WHERE skill_id = %s ORDER BY version FOR UPDATE", (body.skill_id,)
    ).fetchall()
    if any(r["author_key"] != signed.public_key for r in rows):
        return "ID_TAKEN"
    if any(r["status"] == SkillStatus.REVOKED for r in rows):
        return "REVOKED_HERE"
    if any(r["version"] == body.version for r in rows):
        same = any(r["body"] == body.model_dump(mode="json") for r in rows)
        return "ALREADY_HELD" if same else "VERSION_TAKEN"
    _insert(
        conn,
        body,
        life.next_status(None, SkillEvent.BORROWED),
        "borrowed",
        signed.public_key,
        claimed={
            "status": signed.status,
            "evidence": signed.evidence.model_dump(mode="json"),
        },
    )
    if all(body.version > r["version"] for r in rows):
        _point(conn, body.skill_id, body.version)
    store.event(
        conn, None, "SKILL_BORROWED", skill_id=body.skill_id, version=body.version, task=body.task
    )
    store.recheck_drafts(conn, body.task)
    return "HELD_AS_CANDIDATE"


# --- what the person does ----------------------------------------------------------------


def activate(conn: Conn, skill_id: str, version: int) -> None:
    """The person approved a draft whose checks were proven before the approval was offered."""
    skill = _need(conn, skill_id, version)
    _step(conn, skill, SkillEvent.APPROVED)
    _point(conn, skill_id, version)
    if skill.origin == "learned":
        # The filing that taught it may have been accepted already.
        store.wake(conn, f"skill:{skill_id}", "CREDIT", clock.now(conn), data={"version": version})
    store.recheck_drafts(conn, skill.body.task)


def _need(conn: Conn, skill_id: str, version: int) -> Held:
    skill = get(conn, skill_id, version, lock=True)
    if skill is None:
        raise ApiError(404, "NOT_FOUND", "no such skill")
    return skill


def _step(conn: Conn, skill: Held, happened: SkillEvent) -> SkillStatus:
    try:
        status = life.next_status(skill.status, happened)
    except life.TransitionRefused:
        raise ApiError(
            409, "TRANSITION_REFUSED", "the skill's status does not allow this"
        ) from None
    _set(conn, skill, status)
    return status


def _pointer(conn: Conn, skill_id: str) -> Row:
    row = conn.execute(
        "SELECT * FROM skill_pointers WHERE skill_id = %s FOR UPDATE", (skill_id,)
    ).fetchone()
    if row is None:
        known = conn.execute("SELECT 1 FROM skills WHERE skill_id = %s", (skill_id,)).fetchone()
        if known is None:
            raise ApiError(404, "NOT_FOUND", "no such skill")
        raise ApiError(409, "NOT_ACTIVE", "no version of this skill is active")
    return row


def ask_to_publish(conn: Conn, skill_id: str) -> str:
    expire(conn)
    skill = _need(conn, skill_id, _pointer(conn, skill_id)["active_version"])
    if skill.status is not SkillStatus.SUPPORTED:
        raise ApiError(409, "NOT_SUPPORTED", "only a supported skill can be shared")
    return store.ask_about_skill(conn, "PUBLISH_SKILL", skill.body)


def publish(conn: Conn, skill_id: str, version: int) -> None:
    """`version` is the one the person approved. A newer version needs its own approval."""
    if _need(conn, skill_id, version).status is not SkillStatus.SUPPORTED:
        raise ApiError(409, "NOT_SUPPORTED", "only a supported skill can be shared")
    _pointer(conn, skill_id)
    conn.execute(
        "UPDATE skill_pointers SET published_version = %s, published_evidence = %s"
        " WHERE skill_id = %s",
        (version, Jsonb(counts(conn, skill_id, version).model_dump()), skill_id),
    )
    store.event(conn, None, "SKILL_PUBLISHED", skill_id=skill_id, version=version)


def unpublish(conn: Conn, skill_id: str) -> None:
    _pointer(conn, skill_id)
    conn.execute(
        "UPDATE skill_pointers SET published_version = NULL WHERE skill_id = %s", (skill_id,)
    )
    store.event(conn, None, "SKILL_UNPUBLISHED", skill_id=skill_id)


def revoke(conn: Conn, skill_id: str) -> None:
    rows = conn.execute(
        "SELECT * FROM skills WHERE skill_id = %s ORDER BY version FOR UPDATE", (skill_id,)
    ).fetchall()
    if not rows:
        raise ApiError(404, "NOT_FOUND", "no such skill")
    for skill in map(_held, rows):
        if skill.status is not SkillStatus.REVOKED:
            _step(conn, skill, SkillEvent.REVOKED)
    conn.execute(
        "UPDATE skill_pointers SET published_version = NULL WHERE skill_id = %s", (skill_id,)
    )
    conn.execute(
        "UPDATE approvals SET status = 'SUPERSEDED' WHERE skill_id = %s"
        " AND status IN ('PENDING', 'GRANTED')",
        (skill_id,),
    )
    store.recheck_drafts(conn, rows[0]["body"]["task"])


def rollback(conn: Conn, skill_id: str) -> int:
    expire(conn)
    leaving = _pointer(conn, skill_id)["active_version"]
    rows = conn.execute(
        "SELECT version, status FROM skills WHERE skill_id = %s FOR UPDATE", (skill_id,)
    ).fetchall()
    target = life.rollback_target({r["version"]: SkillStatus(r["status"]) for r in rows}, leaving)
    if target is None:
        raise ApiError(409, "NO_PREVIOUS_VERSION", "no earlier version can run")
    left = _need(conn, skill_id, leaving)
    if left.status in life.LIVE:
        _step(conn, left, SkillEvent.LEFT_BY_ROLLBACK)
    _point(conn, skill_id, target)
    store.wake(conn, f"skill:{skill_id}", "MIRROR", clock.now(conn))
    store.event(conn, None, "SKILL_ROLLED_BACK", skill_id=skill_id, old=leaving, new=target)
    store.recheck_drafts(conn, left.body.task)
    return target


# --- what the office's decision says about the skills ----------------------------------------


def _evidence(conn: Conn, skill: Held, decision_id: str, kind: str) -> None:
    conn.execute(
        "INSERT INTO skill_evidence (skill_id, version, decision_id, kind) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT DO NOTHING",
        (*skill.key, decision_id, kind),
    )


def learn_from_decision(
    conn: Conn,
    decision_id: str,
    outcome: Outcome,
    said: Mapping[tuple[str, int], CheckResult],
    *,
    caught: frozenset[tuple[str, int]] = frozenset(),
    refused_for: Sequence[Check] = (),
) -> None:
    """`said` is what each live skill said about the decided payload."""
    about = {_subject(c) for c in refused_for}
    for key, result in said.items():
        skill = get(conn, *key, lock=True)
        if skill is None or skill.status not in life.LIVE:
            continue
        relevant = any(_subject(c) in about for c in skill.body.checks)
        status = life.after_decision(skill.status, result, outcome, relevant)
        if status is SkillStatus.SUSPENDED:
            _evidence(conn, skill, decision_id, "CONTRADICTED")
        elif result is CheckResult.PASS and outcome is Outcome.ACCEPTED:
            _evidence(conn, skill, decision_id, "ACCEPTED_AFTER_PASS")
            if key in caught:
                _evidence(conn, skill, decision_id, "CAUGHT_BEFORE_FILING")
        if status is not skill.status:
            _set(conn, skill, status)
        if status is SkillStatus.SUSPENDED:
            store.recheck_drafts(conn, skill.body.task)


# --- views -------------------------------------------------------------------------------


def counts(conn: Conn, skill_id: str, version: int) -> EvidenceCounts:
    rows = conn.execute(
        "SELECT kind, count(*) AS n FROM skill_evidence WHERE skill_id = %s AND version = %s"
        " GROUP BY kind",
        (skill_id, version),
    ).fetchall()
    return EvidenceCounts(**{r["kind"].lower(): r["n"] for r in rows})


def published(conn: Conn, key: Keypair, task: Task | None = None) -> list[SignedSkill]:
    """With the counts that the person approved. A skill that stopped being supported is gone."""
    rows = conn.execute(
        "SELECT s.*, p.published_evidence FROM skills s JOIN skill_pointers p"
        " ON p.skill_id = s.skill_id AND p.published_version = s.version"
        " WHERE s.status = 'supported' AND (s.body ->> 'expires_on')::date >= %(today)s"
        " AND (%(task)s::text IS NULL OR s.body ->> 'task' = %(task)s)"
        " ORDER BY s.created_at, s.skill_id",
        {"today": today(conn), "task": task},
    ).fetchall()
    return [
        sign.sign_skill(
            key, h.body, h.status, EvidenceCounts.model_validate(r["published_evidence"])
        )
        for r in rows
        for h in [_held(r)]
    ]


def views(conn: Conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT s.*, p.active_version, p.published_version FROM skills s"
        " LEFT JOIN skill_pointers p ON p.skill_id = s.skill_id"
        " ORDER BY s.created_at, s.skill_id, s.version"
    ).fetchall()
    by_id: dict[str, list[Row]] = {}
    for row in rows:
        by_id.setdefault(row["skill_id"], []).append(row)
    found = []
    for versions in by_id.values():
        shown = next((r for r in versions if r["version"] == r["active_version"]), versions[-1])
        status = SkillStatus(shown["status"])
        view = {
            "skill": shown["body"],
            "status": status,
            "origin": shown["origin"],
            "evidence": counts(conn, shown["skill_id"], shown["version"]),
            "active": shown["version"] == shown["active_version"] and status in life.LIVE,
            "published": shown["published_version"] is not None,
            "versions": [{"version": r["version"], "status": r["status"]} for r in versions],
        }
        if shown["claimed"] is not None:
            view["claimed_evidence"] = shown["claimed"]["evidence"]
        found.append(view)
    return found
