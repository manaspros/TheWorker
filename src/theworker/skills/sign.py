"""Sign and verify skills, profiles and peer requests.

A good signature says who made a thing and that it is unchanged. It says nothing about whether the
thing is true or useful, so a verified peer skill still starts as a candidate.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from theworker.common import ids, signing
from theworker.contracts import (
    EvidenceCounts,
    PublicProfile,
    SignedSkill,
    SkillBody,
    SkillRequest,
    SkillStatus,
    Task,
)

REQUEST_WINDOW = timedelta(minutes=10)


def sign_skill(
    key: signing.Keypair, skill: SkillBody, status: SkillStatus, evidence: EvidenceCounts
) -> SignedSkill:
    signature = key.sign(_skill_statement(skill, status, evidence, key.public_key))
    return SignedSkill(
        skill=skill,
        status=status,
        evidence=evidence,
        public_key=key.public_key,
        signature=signature,
    )


def verify_skill(signed: SignedSkill, expected_key: str | None = None) -> bool:
    """Without `expected_key` this proves only that the skill matches the key it carries."""
    if expected_key is not None and signed.public_key != expected_key:
        return False
    statement = _skill_statement(signed.skill, signed.status, signed.evidence, signed.public_key)
    return signing.verify(signed.public_key, statement, signed.signature)


def build_profile(key: signing.Keypair, skills: Sequence[SignedSkill]) -> PublicProfile:
    return PublicProfile(
        agent_handle=ids.handle_for(key.public_key),
        public_key=key.public_key,
        skills=list(skills),
    )


def verify_profile(profile: PublicProfile, expected_key: str | None = None) -> bool:
    """The profile has no signature of its own. Its handle comes from its key, and every skill
    on it must be signed by that key, so a skill cannot be moved onto another agent's profile."""
    if expected_key is not None and profile.public_key != expected_key:
        return False
    if profile.agent_handle != ids.handle_for(profile.public_key):
        return False
    return all(verify_skill(s, profile.public_key) for s in profile.skills)


def sign_request(
    key: signing.Keypair, task: Task, sent_at: datetime, request_id: str | None = None
) -> SkillRequest:
    """Pass the stored `request_id` and `sent_at` on a retry, so that the bytes are the same."""
    if sent_at.tzinfo is None:
        raise ValueError("sent_at needs a time zone")
    rid = request_id or ids.new("rq")
    signature = key.sign(_request_statement(rid, task, key.public_key, sent_at))
    return SkillRequest(
        request_id=rid,
        task=task,
        requester_key=key.public_key,
        sent_at=sent_at,
        signature=signature,
    )


def verify_request(
    request: SkillRequest, now: datetime | None = None, window: timedelta = REQUEST_WINDOW
) -> bool:
    """With `now`, a request outside the window is refused, which limits replay.

    Leave `now` out when answering a repeated `request_id` from the log.
    """
    if request.sent_at.tzinfo is None:
        return False
    if now is not None and abs(now - request.sent_at) > window:
        return False
    statement = _request_statement(
        request.request_id, request.task, request.requester_key, request.sent_at
    )
    return signing.verify(request.requester_key, statement, request.signature)


def _skill_statement(
    skill: SkillBody, status: SkillStatus, evidence: EvidenceCounts, public_key: str
) -> dict[str, Any]:
    return {
        "skill": skill.model_dump(mode="json"),
        "status": status.value,
        "evidence": evidence.model_dump(mode="json"),
        "public_key": public_key,
    }


def _request_statement(
    request_id: str, task: Task, requester_key: str, sent_at: datetime
) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "task": task.value,
        "requester_key": requester_key,
        # In UTC, because a database may hand the same moment back in another zone.
        "sent_at": sent_at.astimezone(UTC).isoformat(),
    }
