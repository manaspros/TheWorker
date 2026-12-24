"""The simulated office: decided filings, and what an officer may type."""

from __future__ import annotations

import httpx
from agent.conftest import Agent, AgentMaker, Office
from agent.flows import file_exam, file_pf
from office.payloads import pf


def test_a_decided_filing_cannot_be_amended(agent: Agent) -> None:
    case_id = file_pf(agent)
    filing_id = agent.case(case_id)["filing_id"]
    agent.office.decide(filing_id, "ACCEPTED")
    reply = httpx.post(
        f"{agent.office.url}/filings/{filing_id}/amendments",
        json=pf(corrected=True),
        headers={
            "Authorization": f"Bearer {agent.settings.office_token}",
            "Idempotency-Key": "after-the-decision",
        },
        timeout=20,
    )
    assert reply.status_code == 409


def test_an_acceptance_that_crosses_an_amendment_is_not_lost(
    make_agent: AgentMaker, rules_office: Office
) -> None:
    agent = make_agent(rules_office)
    case_id = file_exam(agent)
    first = agent.case(case_id)["filing_id"]
    rules_office.change_rule()
    agent.drain()
    assert agent.case(case_id)["approval"]["action"] == "AMEND"
    agent.grant(case_id)
    rules_office.decide(first, "ACCEPTED")  # before the worker sends the amendment
    agent.drain()
    assert agent.case(case_id)["state"] == "DONE", "accepted, and the person is not told"


def test_an_edition_typed_in_devanagari_digits_is_refused(
    make_agent: AgentMaker, rules_office: Office
) -> None:
    body = {
        "task": "PF_WITHDRAWAL",
        "new_edition": "२०२७-A",
        "text_en": "SIMULATED NOTICE.",
        "text_hi": "सिमुलेटेड सूचना।",
        "respond_by": "2027-06-30T00:00:00Z",
    }
    reply = httpx.post(
        f"{rules_office.url}/desk/notices",
        json=body,
        headers={"Authorization": f"Bearer {rules_office.officer}"},
        timeout=20,
    )
    assert reply.status_code == 422


def test_a_number_that_json_cannot_carry_is_a_422_and_not_a_crash(agent: Agent) -> None:
    body = pf()
    body["fields"]["claim_amount"] = 2**60
    reply = httpx.post(
        f"{agent.office.url}/filings",
        json=body,
        headers={
            "Authorization": f"Bearer {agent.settings.office_token}",
            "Idempotency-Key": "large",
        },
        timeout=20,
    )
    assert reply.status_code == 422
