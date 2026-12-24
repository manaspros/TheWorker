"""Short ways to bring a case to a known point."""

from __future__ import annotations

from .conftest import Agent

TAKE_DATES = {
    "move": "TAKE_FIELD_FROM_DOC",
    "field": "service_periods",
    "doc": "SERVICE_LETTER",
}


def draft_pf(agent: Agent, person: str = "asha", text: str = "मेरा पीएफ निकलवा दो") -> str:
    agent.add_papers_of(person)
    case_id = agent.tell(text)
    agent.drain()
    assert agent.case(case_id)["state"] == "AWAITING_APPROVAL"
    return case_id


def approve(agent: Agent, case_id: str) -> None:
    agent.grant(case_id)
    agent.drain()
    assert agent.case(case_id)["state"] == "FILED"


def file_pf(agent: Agent, person: str = "asha") -> str:
    case_id = draft_pf(agent, person)
    approve(agent, case_id)
    return case_id


def file_exam(agent: Agent, person: str = "ravi", text: str = "Fill my exam form") -> str:
    if not agent.get("/papers"):
        agent.add_papers_of(person)
    case_id = agent.tell(text)
    agent.drain()
    approve(agent, case_id)
    return case_id


def refuse(agent: Agent, case_id: str, letter: str | None = None) -> None:
    agent.office.decide(agent.case(case_id)["filing_id"], "REFUSED", letter)
    agent.drain()


def accept(agent: Agent, case_id: str) -> None:
    agent.office.decide(agent.case(case_id)["filing_id"], "ACCEPTED")
    agent.drain()


def learn_and_support(agent: Agent) -> str:
    """Asha's whole first task. Returns the id of the skill it leaves behind."""
    case_id = file_pf(agent)
    refuse(agent, case_id)
    agent.approve(agent.pending("ACTIVATE_SKILL")[0])
    agent.drain()
    approve(agent, case_id)
    accept(agent, case_id)
    (skill,) = agent.get("/skills")
    assert skill["status"] == "supported"
    return str(skill["skill"]["skill_id"])
