from __future__ import annotations

from itertools import product

import pytest

from theworker.contracts import CheckResult, Outcome, SkillStatus
from theworker.skills.life import (
    SkillEvent,
    TransitionRefused,
    after_decision,
    next_status,
    rollback_target,
)

S, E = SkillStatus, SkillEvent

# SPEC section 5, written out again by hand so that an edit to the table shows up here.
ALLOWED = {
    (None, E.LEARNED): S.DRAFT,
    (None, E.BORROWED): S.CANDIDATE,
    (S.DRAFT, E.APPROVED): S.CANDIDATE,
    (S.CANDIDATE, E.ACCEPTED_AFTER_PASS): S.SUPPORTED,
    (S.CANDIDATE, E.CONTRADICTED): S.SUSPENDED,
    (S.SUPPORTED, E.CONTRADICTED): S.SUSPENDED,
    (S.CANDIDATE, E.LEFT_BY_ROLLBACK): S.SUSPENDED,
    (S.SUPPORTED, E.LEFT_BY_ROLLBACK): S.SUSPENDED,
    (S.CANDIDATE, E.EXPIRY_PASSED): S.EXPIRED,
    (S.SUPPORTED, E.EXPIRY_PASSED): S.EXPIRED,
    (S.SUSPENDED, E.EXPIRY_PASSED): S.EXPIRED,
    (S.DRAFT, E.REVOKED): S.REVOKED,
    (S.CANDIDATE, E.REVOKED): S.REVOKED,
    (S.SUPPORTED, E.REVOKED): S.REVOKED,
    (S.EXPIRED, E.REVOKED): S.REVOKED,
    (S.SUSPENDED, E.REVOKED): S.REVOKED,
    (S.REVOKED, E.REVOKED): S.REVOKED,
}


@pytest.mark.parametrize(("current", "event"), list(product([None, *S], E)))
def test_e03_only_the_table_moves_a_skill(current: SkillStatus | None, event: SkillEvent) -> None:
    if (current, event) in ALLOWED:
        assert next_status(current, event) is ALLOWED[current, event]
    else:
        with pytest.raises(TransitionRefused):
            next_status(current, event)


def test_e03_supported_is_reached_only_through_an_accepted_filing() -> None:
    ways = [(c, e) for (c, e), to in ALLOWED.items() if to is S.SUPPORTED]
    assert ways == [(S.CANDIDATE, E.ACCEPTED_AFTER_PASS)]


def test_e06_one_contradiction_suspends() -> None:
    fail, passed = CheckResult.FAIL, CheckResult.PASS
    for live in (S.CANDIDATE, S.SUPPORTED):
        assert after_decision(live, fail, Outcome.ACCEPTED, False) is S.SUSPENDED
        assert after_decision(live, passed, Outcome.REFUSED, True) is S.SUSPENDED


def test_a_decision_about_something_else_changes_nothing() -> None:
    for live in (S.CANDIDATE, S.SUPPORTED):
        assert after_decision(live, CheckResult.PASS, Outcome.REFUSED, False) is live
        assert after_decision(live, CheckResult.FAIL, Outcome.REFUSED, True) is live
        assert after_decision(live, CheckResult.CANNOT_TELL, Outcome.ACCEPTED, False) is live
        assert after_decision(live, CheckResult.CANNOT_TELL, Outcome.REFUSED, True) is live


def test_accepted_after_a_pass_supports_a_candidate_and_never_wakes_a_dead_skill() -> None:
    accepted = (CheckResult.PASS, Outcome.ACCEPTED, False)
    assert after_decision(S.CANDIDATE, *accepted) is S.SUPPORTED
    assert after_decision(S.SUPPORTED, *accepted) is S.SUPPORTED
    for dead in (S.DRAFT, S.SUSPENDED, S.EXPIRED, S.REVOKED):
        assert after_decision(dead, *accepted) is dead


def test_e07_rollback_goes_to_the_newest_earlier_version_that_may_run() -> None:
    versions = {1: S.SUPPORTED, 2: S.CANDIDATE, 3: S.REVOKED, 4: S.SUPPORTED, 5: S.SUPPORTED}
    assert rollback_target(versions, 4) == 2
    assert rollback_target(versions, 2) == 1
    assert rollback_target(versions, 1) is None
    assert rollback_target({1: S.EXPIRED, 2: S.SUPPORTED}, 2) is None
    assert next_status(versions[4], E.LEFT_BY_ROLLBACK) is S.SUSPENDED
