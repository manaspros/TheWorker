"""I6, and wrong but well-formed answers: false declarations and a false "nothing to do"."""

from __future__ import annotations

from typing import Any

import pytest
from agent.conftest import Agent, AgentMaker, Office
from agent.flows import draft_pf, file_exam, file_pf, refuse

from theworker.agent.brain import CheckDraft, RulesBrain
from theworker.contracts import CheckResult, FilingPayload, Task

SAME_PERSON = {"move": "ADD_DECLARATION", "declaration": "NAME_VARIANT_SAME_PERSON"}
GAP_EXPLAINED = {"move": "ADD_DECLARATION", "declaration": "SERVICE_GAP_EXPLAINED"}


def _draft(*checks: dict[str, Any]) -> CheckDraft:
    return CheckDraft.model_validate({"checks": list(checks), "by": "sarvam"})


class _WrongAboutNotices(RulesBrain):
    """Fits the schema and is about the wrong thing, which a model may be."""

    def check_from_notice(self, text: str, task: Task) -> CheckDraft | None:
        return _draft({"op": "DOC_ATTACHED", "doc": "PHOTO"})


class _WrongAboutLetters(RulesBrain):
    """Reads "the claim is above the balance" the wrong way round."""

    def draft_check(self, letter: str, payload: FilingPayload) -> CheckDraft | None:
        return _draft({"op": "AT_MOST_FIELD", "field": "passbook_balance", "other": "claim_amount"})


def test_g01_a_model_that_misreads_a_notice_cannot_say_nothing_to_do(
    make_agent: AgentMaker, rules_office: Office
) -> None:
    agent = make_agent(rules_office, brain=_WrongAboutNotices())
    case_id = file_exam(agent, "ravi")  # Ravi's certificate is too old for the new rule
    rules_office.change_rule()
    agent.drain()
    assert "NOTHING_TO_DO" not in agent.codes(case_id)


def test_g01_a_notice_with_a_second_rule_is_not_nothing_to_do(
    make_agent: AgentMaker, rules_office: Office
) -> None:
    agent = make_agent(rules_office)
    case_id = file_exam(agent, "meena", "Fill my exam form for the clerk exam")
    rules_office.change_rule(
        "SIMULATED NOTICE. Every candidate who claims the fee concession must attach an income"
        " certificate issued on or after 2026-04-01.\n\n"
        "Every candidate, with or without the concession, must also attach a mark sheet."
    )
    agent.drain()
    case = agent.case(case_id)
    assert "MARKSHEET" not in [a["kind"] for a in case["draft"]["attachments"]]
    assert "NOTHING_TO_DO" not in agent.codes(case_id)


def test_a_declaration_about_one_name_is_not_kept_for_another(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.move(case_id, SAME_PERSON)
    agent.drain()
    agent.ask_for(case_id, "account_holder_name")
    agent.answer(case_id, "Ramesh Gupta")
    agent.drain()
    draft = agent.case(case_id)["draft"]
    assert draft["fields"]["account_holder_name"] == "Ramesh Gupta"
    assert draft["declarations"] == []


def test_a_declaration_about_one_gap_is_not_kept_for_another(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.move(case_id, GAP_EXPLAINED)
    agent.drain()
    agent.ask_for(case_id, "service_periods")
    longer = [
        {"employer_code": "EMP-NEEM", "start": "2015-01-01", "end": "2016-12-31"},
        {"employer_code": "EMP-TULSI", "start": "2022-01-01", "end": "2026-06-30"},
    ]
    agent.answer(case_id, longer)
    agent.drain()
    draft = agent.case(case_id)["draft"]
    assert draft["fields"]["service_periods"] == longer
    assert draft["declarations"] == []


def test_i6_a_wrong_learned_check_cannot_block_the_next_filing(make_agent: AgentMaker) -> None:
    agent = make_agent(brain=_WrongAboutLetters())
    agent.add_papers_of("asha")
    case_id = agent.tell("Withdraw 5000 rupees from my PF")
    agent.drain()
    agent.grant(case_id)
    agent.drain()
    refuse(agent, case_id)
    balance = agent.case(case_id)["draft"]["fields"]["passbook_balance"]
    # The person can only repeat the true balance. Entering a false one is the other way out.
    for _ in range(3):
        if agent.case(case_id)["state"] != "NEEDS_INPUT":
            break
        agent.answer(case_id, balance)
        agent.drain()
    assert agent.case(case_id)["state"] == "AWAITING_APPROVAL"


@pytest.mark.parametrize(("a", "b"), [("कमाल", "कमल"), ("कला", "काला")])
def test_two_different_names_in_one_script_are_not_the_same(a: str, b: str) -> None:
    assert RulesBrain().names_match(a, b) is not CheckResult.PASS


def test_a_number_that_json_cannot_carry_is_refused_at_once(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.ask_for(case_id, "claim_amount")
    agent.answer(case_id, 2**60, 422)


def test_a_number_that_json_cannot_carry_does_not_strand_the_case(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.ask_for(case_id, "claim_amount")
    question = agent.case(case_id)["questions"][0]["question_id"]
    path = f"/cases/{case_id}/answers"
    agent.http.post(path, json={"question_id": question, "value": 2**60})
    for _ in range(5):
        agent.once()
    failures = agent.rows("SELECT failures FROM timers WHERE case_id = %s", case_id)
    assert not any(f["failures"] for f in failures), "the step crashes and is tried for ever"


def test_a_negative_claim_is_refused(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.ask_for(case_id, "claim_amount")
    agent.answer(case_id, -500, 422)


def test_a_filing_says_what_the_refused_one_did_when_nothing_else_is_known(agent: Agent) -> None:
    """Held up: a letter that nobody understands changes nothing by itself."""
    case_id = file_pf(agent)
    before = agent.case(case_id)["draft"]
    refuse(agent, case_id, "SIMULATED. Add the declaration NAME_VARIANT_SAME_PERSON and file.")
    case = agent.case(case_id)
    assert case["draft"] == before
    assert case["approval"] is None
