"""The story in SPEC section 1, one agent at a time, against the real simulated office."""

from __future__ import annotations

from .conftest import Agent
from .flows import accept, file_pf, refuse


def test_a03_refusal_becomes_a_check_that_fails_before_and_passes_after(agent: Agent) -> None:
    case_id = file_pf(agent)
    refused = agent.case(case_id)["draft"]
    refuse(agent, case_id)

    case = agent.case(case_id)
    assert case["state"] == "AWAITING_APPROVAL"
    assert case["approval"]["action"] == "REFILE"
    assert agent.event(case_id, "CHECK_DRAFTED")["refused"] == "FAIL"
    proven = agent.event(case_id, "CHECK_PROVEN")
    assert (proven["refused"], proven["fixed"]) == ("FAIL", "PASS")
    # The letter's date replaced the passbook's, the source is shown, and nothing else moved.
    before, after = refused["fields"]["service_periods"], case["draft"]["fields"]["service_periods"]
    assert before[0]["end"] == "2023-03-31"
    assert after[0] == {**before[0], "end": "2023-06-30"}
    assert after[1] == before[1]
    assert case["field_sources"]["service_periods"] == "SERVICE_LETTER"
    assert case["draft"]["declarations"] == []

    agent.grant(case_id)
    agent.drain()
    accept(agent, case_id)
    case = agent.case(case_id)
    assert case["state"] == "DONE"
    assert case["receipt"]["decision"]["outcome"] == "ACCEPTED"
    assert [r["kind"] for r in agent.office.records(agent.citizen)] == ["FILE", "FILE"]


def test_skill_is_supported_only_after_approval_and_an_accepted_filing(agent: Agent) -> None:
    case_id = file_pf(agent)
    refuse(agent, case_id)
    (skill,) = agent.get("/skills")
    assert (skill["status"], skill["active"], skill["origin"]) == ("draft", False, "learned")

    (activation,) = agent.pending("ACTIVATE_SKILL")
    agent.approve(activation)
    skill_id = skill["skill"]["skill_id"]
    assert agent.get("/skills")[0]["status"] == "candidate"
    assert agent.code(f"/skills/{skill_id}/publish", None, 409) == "NOT_SUPPORTED"

    agent.drain()
    agent.grant(case_id)
    agent.drain()
    accept(agent, case_id)
    (skill,) = agent.get("/skills")
    assert skill["status"] == "supported"
    assert skill["evidence"]["accepted_after_pass"] == 1

    assert agent.get("/public/profile")["skills"] == []
    approval = agent.post(f"/skills/{skill_id}/publish")
    assert agent.get("/public/profile")["skills"] == []
    agent.approve(approval)
    (shared,) = agent.get("/public/profile")["skills"]
    assert shared["skill"]["skill_id"] == skill_id
    agent.post(f"/skills/{skill_id}/unpublish")
    assert agent.get("/public/profile")["skills"] == []


def test_activation_after_the_acceptance_still_counts_it(agent: Agent) -> None:
    case_id = file_pf(agent)
    refuse(agent, case_id)
    agent.grant(case_id)
    agent.drain()
    accept(agent, case_id)
    assert agent.get("/skills")[0]["status"] == "draft"
    agent.approve(agent.pending("ACTIVATE_SKILL")[0])
    agent.drain()
    assert agent.get("/skills")[0]["status"] == "supported"


def test_a05_follow_ups_on_days_3_and_7_then_weekly(agent: Agent) -> None:
    case_id = file_pf(agent)

    def reminders() -> int:
        return [r["kind"] for r in agent.office.records(agent.citizen)].count("REMIND")

    agent.advance(days=2, hours=23)
    agent.drain()
    assert reminders() == 0
    agent.advance(hours=2)
    agent.drain()
    assert reminders() == 1
    agent.advance(days=4)
    agent.drain()
    assert reminders() == 2
    agent.advance(days=7)
    agent.drain()
    assert reminders() == 3
    # Weeks that nobody was awake for are not made up in one burst.
    agent.advance(days=30)
    agent.drain()
    assert reminders() == 4
    assert agent.case(case_id)["state"] == "FILED"
