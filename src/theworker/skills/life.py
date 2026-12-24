"""The life of a skill (SPEC section 5) as data. A pair that is not in the table is refused."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from theworker.contracts import CheckResult, Outcome, SkillStatus

LIVE = frozenset({SkillStatus.CANDIDATE, SkillStatus.SUPPORTED})


class SkillEvent(StrEnum):
    """Each event names a fact that the caller has already established."""

    LEARNED = "LEARNED"  # schema valid; FAILs on the refused payload if it came from a refusal
    BORROWED = "BORROWED"  # signature, schema and expiry good; the peer's status is ignored
    APPROVED = "APPROVED"  # the person approved, and it PASSes on the fix or on its successes
    ACCEPTED_AFTER_PASS = "ACCEPTED_AFTER_PASS"  # noqa: S105  (the office accepted what passed)
    CONTRADICTED = "CONTRADICTED"
    EXPIRY_PASSED = "EXPIRY_PASSED"
    LEFT_BY_ROLLBACK = "LEFT_BY_ROLLBACK"
    REVOKED = "REVOKED"


class TransitionRefused(Exception):
    def __init__(self, current: SkillStatus | None, event: SkillEvent) -> None:
        super().__init__(f"{current.value if current else 'new'} does not allow {event.value}")
        self.current = current
        self.event = event


TRANSITIONS: Mapping[tuple[SkillStatus | None, SkillEvent], SkillStatus] = {
    (None, SkillEvent.LEARNED): SkillStatus.DRAFT,
    (None, SkillEvent.BORROWED): SkillStatus.CANDIDATE,
    (SkillStatus.DRAFT, SkillEvent.APPROVED): SkillStatus.CANDIDATE,
    (SkillStatus.CANDIDATE, SkillEvent.ACCEPTED_AFTER_PASS): SkillStatus.SUPPORTED,
    (SkillStatus.CANDIDATE, SkillEvent.CONTRADICTED): SkillStatus.SUSPENDED,
    (SkillStatus.SUPPORTED, SkillEvent.CONTRADICTED): SkillStatus.SUSPENDED,
    (SkillStatus.CANDIDATE, SkillEvent.LEFT_BY_ROLLBACK): SkillStatus.SUSPENDED,
    (SkillStatus.SUPPORTED, SkillEvent.LEFT_BY_ROLLBACK): SkillStatus.SUSPENDED,
    (SkillStatus.CANDIDATE, SkillEvent.EXPIRY_PASSED): SkillStatus.EXPIRED,
    (SkillStatus.SUPPORTED, SkillEvent.EXPIRY_PASSED): SkillStatus.EXPIRED,
    (SkillStatus.SUSPENDED, SkillEvent.EXPIRY_PASSED): SkillStatus.EXPIRED,
    **{(status, SkillEvent.REVOKED): SkillStatus.REVOKED for status in SkillStatus},
}


def next_status(current: SkillStatus | None, event: SkillEvent) -> SkillStatus:
    """`current` is None for a skill that this agent does not hold yet."""
    try:
        return TRANSITIONS[current, event]
    except KeyError:
        raise TransitionRefused(current, event) from None


def after_decision(
    current: SkillStatus, result: CheckResult, outcome: Outcome, refused_for_this: bool
) -> SkillStatus:
    """What an office decision does to a live skill that ran on the decided payload.

    `result` is what the whole skill said (`checks.overall`). `refused_for_this` says whether the
    refusal is about what the skill checks. A decision that says nothing about the skill leaves it
    as it is.
    """
    if current not in LIVE:
        return current
    if (result is CheckResult.FAIL and outcome is Outcome.ACCEPTED) or (
        result is CheckResult.PASS and outcome is Outcome.REFUSED and refused_for_this
    ):
        return next_status(current, SkillEvent.CONTRADICTED)
    if (
        current is SkillStatus.CANDIDATE
        and result is CheckResult.PASS
        and outcome is Outcome.ACCEPTED
    ):
        return next_status(current, SkillEvent.ACCEPTED_AFTER_PASS)
    return current


def rollback_target(versions: Mapping[int, SkillStatus], leaving: int) -> int | None:
    """The newest earlier version that may still run. None means that there is nothing to go to.

    The caller then applies LEFT_BY_ROLLBACK to the version it leaves, if that one is still live.
    """
    return max((v for v, s in versions.items() if v < leaving and s in LIVE), default=None)
