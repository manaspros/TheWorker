from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from theworker.common.signing import Keypair
from theworker.contracts import (
    Desk,
    DocAttached,
    DocKind,
    EvidenceCounts,
    PublicProfile,
    SignedSkill,
    SkillBody,
    SkillRequest,
    SkillStatus,
    Task,
)
from theworker.skills import sign

KEY, OTHER = Keypair.generate(), Keypair.generate()
NOW = datetime(2026, 12, 25, 9, 30, 15, 123456, tzinfo=UTC)


def signed(key: Keypair = KEY) -> SignedSkill:
    body = SkillBody(
        skill_id="sk_abcdefghijklmnop",
        version=1,
        task=Task.EXAM_FORM,
        desk=Desk.SIM_EXAM_BOARD,
        edition="2026-A",
        checks=[DocAttached(op="DOC_ATTACHED", doc=DocKind.PHOTO)],
        expires_on=date(2027, 1, 1),
    )
    return sign.sign_skill(key, body, SkillStatus.SUPPORTED, EvidenceCounts(accepted_after_pass=1))


def test_skill_signature_covers_status_and_counts() -> None:
    skill = signed()
    assert sign.verify_skill(skill, KEY.public_key)
    assert not sign.verify_skill(skill, OTHER.public_key)
    more = skill.model_copy(update={"evidence": EvidenceCounts(accepted_after_pass=99)})
    assert not sign.verify_skill(more)
    assert not sign.verify_skill(skill.model_copy(update={"status": SkillStatus.CANDIDATE}))


def test_a_profile_holds_only_skills_signed_by_its_own_key() -> None:
    profile = sign.build_profile(KEY, [signed()])
    back = PublicProfile.model_validate_json(profile.model_dump_json())
    assert sign.verify_profile(back, KEY.public_key)
    assert not sign.verify_profile(back, OTHER.public_key)
    assert not sign.verify_profile(sign.build_profile(KEY, [signed(), signed(OTHER)]))
    renamed = profile.model_copy(update={"agent_handle": "agent-abcdefgh"})
    assert not sign.verify_profile(renamed)


def test_a_request_survives_the_wire_and_another_time_zone() -> None:
    request = sign.sign_request(KEY, Task.PF_WITHDRAWAL, NOW)
    back = SkillRequest.model_validate_json(request.model_dump_json())
    assert sign.verify_request(back, now=NOW + timedelta(minutes=5))
    india = timezone(timedelta(hours=5, minutes=30))
    moved = back.model_copy(update={"sent_at": back.sent_at.astimezone(india)})
    assert sign.verify_request(moved, now=NOW)


def test_a_retried_request_is_the_same_bytes() -> None:
    first = sign.sign_request(KEY, Task.PF_WITHDRAWAL, NOW)
    again = sign.sign_request(KEY, Task.PF_WITHDRAWAL, NOW, request_id=first.request_id)
    assert again == first


def test_altered_or_stale_requests_are_refused() -> None:
    request = sign.sign_request(KEY, Task.PF_WITHDRAWAL, NOW)
    for change in (
        {"task": Task.EXAM_FORM},
        {"request_id": "rq_abcdefghijklmnop"},
        {"requester_key": OTHER.public_key},
        {"sent_at": NOW + timedelta(seconds=1)},
        {"sent_at": NOW.replace(tzinfo=None)},
    ):
        assert not sign.verify_request(request.model_copy(update=change))
    late = NOW + sign.REQUEST_WINDOW + timedelta(seconds=1)
    assert not sign.verify_request(request, now=late)
    assert not sign.verify_request(request, now=NOW - timedelta(hours=1))
    assert sign.verify_request(request)


def test_a_request_needs_a_time_zone() -> None:
    with pytest.raises(ValueError, match="time zone"):
        sign.sign_request(KEY, Task.EXAM_FORM, NOW.replace(tzinfo=None))
