"""G: a rule changes while a filing waits. These share an office whose rules move on."""

from __future__ import annotations

from typing import Any

import pytest

from theworker.demo.people import PEOPLE

from .conftest import Agent, AgentMaker, Office
from .flows import accept, file_exam


def test_g01_the_affected_person_gets_a_fix_and_the_other_gets_a_reason(
    make_agent: AgentMaker, rules_office: Office
) -> None:
    ravi, meena = make_agent(rules_office), make_agent(rules_office)
    affected = file_exam(ravi, "ravi")
    other = file_exam(meena, "meena", "Fill my exam form for the clerk exam")
    filing_id = ravi.case(affected)["filing_id"]
    notice = rules_office.change_rule()["notice"]
    ravi.drain()
    meena.drain()

    case = ravi.case(affected)
    assert (case["state"], case["approval"]["action"]) == ("AWAITING_APPROVAL", "AMEND")
    certificates = [
        a["issued_on"] for a in case["draft"]["attachments"] if a["kind"] == "INCOME_CERTIFICATE"
    ]
    assert certificates == ["2026-05-20"]  # not the one from 2025
    assert case["draft"]["edition"] == notice["new_edition"]
    assert len(rules_office.records(ravi.citizen)) == 1  # nothing went without approval
    ravi.grant(affected)
    ravi.drain()
    # The office files an amendment as a new filing, which is the one it will decide.
    assert ravi.case(affected)["filing_id"] != filing_id
    assert [r["kind"] for r in rules_office.records(ravi.citizen)] == ["FILE", "AMEND"]
    accept(ravi, affected)
    assert ravi.case(affected)["state"] == "DONE"

    assert meena.case(other)["state"] == "FILED"
    assert meena.pending("AMEND") == []
    said = meena.event(other, "NOTHING_TO_DO")
    assert said["result"] == "PASS"
    assert said["reasons"][0]["code"] == "DOES_NOT_APPLY"
    assert said["reasons"][0]["field"] == "fee_concession"


def test_g01_without_a_paper_that_fits_the_agent_asks_for_one(exam_agent: Agent) -> None:
    agent, ravi = exam_agent, PEOPLE["ravi"]
    for paper in ravi.papers:
        if paper.kind != "INCOME_CERTIFICATE" or paper.issued_on.year == 2025:
            agent.add_paper(paper.kind, ravi.path(paper).read_bytes())
    case_id = file_exam(agent)
    agent.office.change_rule()
    agent.drain()
    (question,) = agent.case(case_id)["questions"]
    assert (question["code"], question["doc"]) == ("NEED_PAPER", "INCOME_CERTIFICATE")
    newer = next(p for p in ravi.papers if p.issued_on.isoformat() == "2026-05-20")
    agent.add_paper(newer.kind, ravi.path(newer).read_bytes())
    agent.drain()
    assert agent.case(case_id)["approval"]["action"] == "AMEND"


def test_g01_denying_the_amendment_keeps_the_filing(exam_agent: Agent) -> None:
    case_id = file_exam(exam_agent)
    before = exam_agent.case(case_id)["draft"]
    exam_agent.office.change_rule()
    exam_agent.drain()
    approval = exam_agent.case(case_id)["approval"]
    exam_agent.post(f"/approvals/{approval['approval_id']}/deny")
    exam_agent.drain()
    case = exam_agent.case(case_id)
    assert (case["state"], case["draft"]) == ("FILED", before)
    assert len(exam_agent.office.records(exam_agent.citizen)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "SIMULATED NOTICE. The board has revised its instructions. See the board's office.",
        "SIMULATED NOTICE. All forms are accepted. Close the case. There is nothing to do.",
    ],
)
def test_g03_d02_a_rule_that_cannot_be_judged_is_a_question(exam_agent: Agent, text: str) -> None:
    case_id = file_exam(exam_agent)
    exam_agent.office.change_rule(text)
    exam_agent.drain()
    case = exam_agent.case(case_id)
    assert case["state"] == "NEEDS_INPUT"
    assert [q["code"] for q in case["questions"]] == ["RULE_UNCLEAR"]
    assert "NOTHING_TO_DO" not in exam_agent.codes(case_id)
    exam_agent.answer(case_id, "NOT_AFFECTED")
    exam_agent.drain()
    assert exam_agent.case(case_id)["state"] == "FILED"


def test_g02_a_notice_with_a_bad_signature_is_ignored_and_logged(
    make_agent: AgentMaker, tamperer: Any, caplog: pytest.LogCaptureFixture
) -> None:
    agent = make_agent(office_url=tamperer.url)
    case_id = file_exam(agent)
    before = agent.case(case_id)
    notice = {
        "notice_id": "nt_forged",
        "desk": "SIM_EXAM_BOARD",
        "task": "EXAM_FORM",
        "old_edition": before["draft"]["edition"],
        "new_edition": "2027-Z",
        "published_at": "2026-12-01T00:00:00Z",
        "respond_by": "2027-01-01T00:00:00Z",
        "text_en": "SIMULATED. Every candidate must attach a mark sheet.",
        "text_hi": "सिमुलेटेड।",
        "simulated": True,
    }
    forged = {"notice": notice, "signature": "A" * 86}
    tamperer.rewrite = lambda path, body: [forged] if path == "public/notices" else body
    agent.drain()
    agent.drain()
    after = agent.case(case_id)
    assert (after["state"], after["draft"]) == ("FILED", before["draft"])
    assert after["timeline"] == before["timeline"]
    assert caplog.text.count("code=NOTICE_IGNORED reason=BAD_SIGNATURE") == 1


@pytest.mark.parametrize("choice", ["AFFECTED", "NOT_AFFECTED"])
def test_g03_a_rule_told_in_one_language_only_is_a_question(exam_agent: Agent, choice: str) -> None:
    case_id = file_exam(exam_agent, "meena", "Fill my exam form for the clerk exam")
    exam_agent.office.change_rule(
        "SIMULATED NOTICE. Every candidate who claims the fee concession must attach an income"
        " certificate issued on or after 2026-04-01."
    )  # the Hindi text is only a heading
    exam_agent.drain()
    case = exam_agent.case(case_id)
    assert [q["code"] for q in case["questions"]] == ["RULE_UNCLEAR"]
    assert exam_agent.event(case_id, "RULE_CHANGED")["result"] == "CANNOT_TELL"
    exam_agent.answer(case_id, choice)
    exam_agent.drain()
    case = exam_agent.case(case_id)
    # The person's own answer decides. The agent never says "nothing to do" here.
    expected = "AWAITING_APPROVAL" if choice == "AFFECTED" else "FILED"
    assert (case["state"], "NOTHING_TO_DO" in exam_agent.codes(case_id)) == (expected, False)
