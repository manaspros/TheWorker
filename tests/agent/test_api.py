"""What the person can do to a case, and the calls to Sarvam that hang off the worker."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi import FastAPI

from theworker.agent import api, brain, store, work
from theworker.agent.brain import RulesBrain
from theworker.agent.settings import Peer
from theworker.common import db
from theworker.common.signing import Keypair
from theworker.contracts import AttachDoc, DocKind, SkillBody, SkillStatus, Task
from theworker.skills import sign

from .conftest import ROOT, Agent, AgentMaker, pdf
from .flows import TAKE_DATES, approve, draft_pf, file_pf, learn_and_support, refuse
from .test_skills import gap_skill


def test_a_missing_paper_is_asked_for_and_the_case_goes_on_when_it_comes(agent: Agent) -> None:
    agent.add_papers_of("asha", "PASSBOOK")
    case_id = agent.tell("Withdraw my PF")
    agent.drain()
    (question,) = agent.case(case_id)["questions"]
    assert (question["code"], question["doc"]) == ("NEED_PAPER", "BANK_PROOF")
    assert agent.answer(case_id, False, 409)["error"]["code"] == "PAPER_REQUIRED"
    agent.add_papers_of("asha", "BANK_PROOF")
    agent.drain()
    assert agent.case(case_id)["state"] == "AWAITING_APPROVAL"


def test_a_gap_is_asked_about_letter_first_and_a_declaration_needs_the_person(
    agent: Agent,
) -> None:
    """The order changed on purpose: the declaration used to be the first question. Now it comes
    only after the person says that they have no letter, so nobody is led to an untrue one."""
    agent.add_papers_of("asha", "PASSBOOK", "BANK_PROOF")
    case_id = agent.tell("Withdraw my PF")
    agent.drain()
    approve(agent, case_id)
    refuse(agent, case_id)
    case = agent.case(case_id)
    assert case["state"] == "NEEDS_INPUT"
    assert case["draft"]["declarations"] == []
    (question,) = case["questions"]
    assert (question["code"], question["doc"]) == ("NEED_PAPER", "SERVICE_LETTER")
    agent.answer(case_id, False)
    agent.drain()
    case = agent.case(case_id)
    assert case["state"] == "NEEDS_INPUT"
    assert case["draft"]["declarations"] == []
    (question,) = case["questions"]
    assert question["declaration"] == "SERVICE_GAP_EXPLAINED"
    agent.answer(case_id, "yes", 422)
    agent.answer(case_id, True)
    agent.drain()
    case = agent.case(case_id)
    assert case["draft"]["declarations"] == ["SERVICE_GAP_EXPLAINED"]
    assert case["approval"]["action"] == "REFILE"


def test_saying_no_to_the_declaration_never_adds_it(agent: Agent) -> None:
    """The order changed on purpose: the letter is asked for before the declaration, not after."""
    agent.add_papers_of("asha", "PASSBOOK", "BANK_PROOF")
    case_id = agent.tell("Withdraw my PF")
    agent.drain()
    approve(agent, case_id)
    refuse(agent, case_id)
    questions = agent.case(case_id)["questions"]
    assert [(q["code"], q["doc"]) for q in questions] == [("NEED_PAPER", "SERVICE_LETTER")]
    agent.answer(case_id, False)
    agent.drain()
    questions = agent.case(case_id)["questions"]
    assert [q["code"] for q in questions] == ["CONFIRM_DECLARATION"]
    agent.answer(case_id, False)
    agent.drain()
    case = agent.case(case_id)
    assert case["draft"]["declarations"] == []
    before = case["draft"]["fields"]["service_periods"]
    agent.add_papers_of("asha", "SERVICE_LETTER")
    agent.drain()
    case = agent.case(case_id)
    assert case["approval"]["action"] == "REFILE"
    assert case["draft"]["declarations"] == []
    assert case["draft"]["fields"]["service_periods"] != before  # the letter still counts


def test_cancel_stops_everything(agent: Agent) -> None:
    case_id = draft_pf(agent)
    approval = agent.grant(case_id)
    agent.post(f"/cases/{case_id}/cancel")
    agent.drain()
    case = agent.case(case_id)
    assert (case["state"], case["approval"], case["questions"]) == ("CANCELLED", None, [])
    assert agent.office.records(agent.citizen) == []
    assert agent.approve(approval, 409)["error"]["code"] == "APPROVAL_NOT_PENDING"
    assert agent.code(f"/cases/{case_id}/cancel", None, 409) == "CASE_CLOSED"
    assert agent.code(f"/cases/{case_id}/moves", {"move": TAKE_DATES}, 409) == "NOT_EDITABLE"


def test_denying_a_filing_sends_nothing(agent: Agent) -> None:
    case_id = draft_pf(agent)
    approval = agent.case(case_id)["approval"]
    agent.post(f"/approvals/{approval['approval_id']}/deny")
    agent.drain()
    assert [q["code"] for q in agent.case(case_id)["questions"]] == ["DENIED"]
    assert agent.office.records(agent.citizen) == []
    agent.answer(case_id, "PREPARE_AGAIN")
    agent.drain()
    approve(agent, case_id)


def test_unknown_things_are_404_and_nonsense_is_not_a_case(agent: Agent) -> None:
    assert agent.code("/cases/cs_none/cancel", None, 404) == "NOT_FOUND"
    assert agent.code("/approvals/ap_none/grant", {"payload_hash": "x"}, 404) == "NOT_FOUND"
    assert agent.code("/nowhere", None, 404) == "NOT_FOUND"
    assert agent.code("/tell", {"text": "Sing me a song"}, 422) == "NOT_UNDERSTOOD"
    assert agent.add_paper("PHOTO", b"MZ not a picture", 415)
    assert agent.get("/cases") == []


def test_a_case_shows_when_it_wakes_and_speech_needs_a_voice(agent: Agent) -> None:
    case_id = file_pf(agent)
    case = agent.case(case_id)
    assert case["next_wake_at"]
    assert agent.call("GET", f"/cases/{case_id}/speech", 503)["error"]["code"] == (
        "VOICE_NEEDS_SARVAM"
    )


def test_consent_is_kept_replaced_and_withdrawn(agent: Agent) -> None:
    phone, consents = "+910000000000", store.Consents(agent.pool)
    assert consents.consent_expiry(phone) is None
    agent.post("/consents", {"phone": phone, "expires_at": "2020-01-01T00:00:00Z"}, 422)
    agent.post("/consents", {"phone": phone, "expires_at": "2030-01-01T00:00:00Z"})
    expiry = consents.consent_expiry(phone)
    assert expiry is not None
    assert expiry.year == 2030
    assert consents.consent_expiry("+910000000001") is None
    agent.call("DELETE", "/consents")
    assert consents.consent_expiry(phone) is None


def test_a_repeated_peer_request_gets_the_same_bytes(
    make_agent: AgentMaker, serve: Callable[[FastAPI], str]
) -> None:
    asha = make_agent()
    url = serve(api.create_app(asha.settings, asha.pool, asha.brain))
    ravi = make_agent(peers={"asha": Peer(url, asha.settings.key.public_key)})
    ravi.post("/peers/request-skill", {"peer": "asha", "task": "PF_WITHDRAWAL"})
    ravi.drain()
    (send,) = ravi.rows("SELECT body FROM sends")
    headers = {"Content-Type": "application/json"}
    first = asha.http.post("/peer/skill-requests", content=send["body"], headers=headers)
    second = asha.http.post("/peer/skill-requests", content=send["body"], headers=headers)
    assert (first.status_code, first.content) == (200, second.content)
    forged = send["body"].replace("PF_WITHDRAWAL", "EXAM_FORM")
    reply = asha.http.post("/peer/skill-requests", content=forged, headers=headers)
    assert (reply.status_code, reply.json()["error"]["code"]) == (401, "BAD_SIGNATURE")
    assert len(asha.rows("SELECT 1 FROM peer_log")) == 1


def test_strangers_cannot_use_up_the_answers_for_a_known_peer(make_agent: AgentMaker) -> None:
    friend = Keypair.generate()
    asha = make_agent(peers={"ravi": Peer("http://127.0.0.1:9", friend.public_key)})

    def ask(key: Keypair) -> int:
        request = sign.sign_request(key, Task.PF_WITHDRAWAL, datetime.now(UTC))
        body = request.model_dump(mode="json")
        return int(asha.http.post("/peer/skill-requests", json=body).status_code)

    codes = [ask(Keypair.generate()) for _ in range(api.PEER_ANSWERS_PER_HOUR + 1)]
    assert (set(codes[:-1]), codes[-1]) == ({200}, 429)
    assert ask(friend) == 200
    asha.advance(hours=1, minutes=1)
    assert ask(Keypair.generate()) == 200


# --- the calls to Sarvam -------------------------------------------------------------------


class _Note:
    def __init__(self, method: str, by: str | None, why: str | None) -> None:
        self.method, self.by, self.why = method, by, why


class _Hosted(RulesBrain):
    """Stands in for SarvamBrain: offline, but with its extra methods and its notes."""

    def __init__(self) -> None:
        self.failures = 1
        self.mirrored: list[tuple[str, str]] = []

    def plan(self, text: str) -> brain.Plan:
        brain._on_answer(_Note("plan", "rules", "TIMEOUT"))
        return super().plan(text)

    def mirror_skill(self, skill: SkillBody, status: SkillStatus, on: date) -> str:
        if self.failures:
            self.failures -= 1
            return "FAILED"
        self.mirrored.append((skill.skill_id, status.value))
        return "MIRRORED"

    def prepare(self, desk: Any) -> Any:
        assert all("value" not in p.model_dump() for p in desk.papers())
        assert [o.result for o in desk.run_checks()] == ["FAIL"]

        class Done:
            moves = (
                AttachDoc(move="ATTACH_DOC", doc=DocKind.PHOTO),
                store.MOVE.validate_python(TAKE_DATES),
            )

        return Done()


def test_the_timeline_says_which_brain_answered_and_why(make_agent: AgentMaker) -> None:
    agent = make_agent(brain=_Hosted())
    case_id = agent.tell("Withdraw my PF")
    assert agent.event(case_id, "BRAIN_ANSWERED") == {
        "method": "plan",
        "by": "rules",
        "why": "TIMEOUT",
    }


def test_the_mirror_is_retried_and_never_touches_the_registry(make_agent: AgentMaker) -> None:
    hosted = _Hosted()
    agent = make_agent(brain=hosted)
    skill_id = learn_and_support(agent)  # the first copy fails, and nothing else notices
    assert agent.get("/skills")[0]["status"] == "supported"
    agent.advance(seconds=61)
    agent.drain()
    assert hosted.mirrored[-1] == (skill_id, "supported")
    agent.post(f"/skills/{skill_id}/revoke")
    agent.drain()
    assert hosted.mirrored[-1] == (skill_id, "revoked")


@pytest.mark.parametrize("on", [True, False])
def test_a_hosted_agent_only_adds_moves_to_a_warning(make_agent: AgentMaker, on: bool) -> None:
    agent = make_agent(brain=_Hosted(), managed_agents=on)
    agent.post("/lab/inject-skill", gap_skill(agent))
    case_id = draft_pf(agent)
    case = agent.case(case_id)
    assert [w["moves"] for w in case["warnings"]] == [
        [{**TAKE_DATES, "available": True}]
    ]  # the photo answers no gap
    assert case["draft"]["fields"]["service_periods"][0]["end"] == "2023-03-31"


def test_a_wake_up_during_a_step_is_not_lost(agent: Agent) -> None:
    case_id = draft_pf(agent)
    with agent.pool.connection() as conn:
        store.wake_case(conn, case_id, "RECHECK")
    job = work.claim(agent.settings, agent.pool, agent.brain, agent.wire, "test")
    assert job is not None
    assert job.timer["kind"] == "RECHECK"
    with agent.pool.connection() as conn:
        store.wake_case(conn, case_id, "RECHECK")
    with job.tx() as conn:
        job.finish(conn)
    assert agent.rows("SELECT 1 FROM timers WHERE kind = 'RECHECK' AND status = 'PENDING'")


def test_the_schema_can_be_applied_again_over_a_live_database(agent: Agent) -> None:
    case_id = draft_pf(agent)
    with agent.pool.connection() as conn:
        db.migrate(conn, ROOT / "src/theworker/agent/schema.sql")
    approve(agent, case_id)


def _change_bank_letter(agent: Agent) -> str:
    """A newer bank proof than the one in the draft. Returns the hash of the new paper."""
    lines = ["Paper: BANK_PROOF", "Issued on: 2026-12-01", "Account holder name: Asha K Devi"]
    data = pdf(lines)
    agent.add_paper("BANK_PROOF", data)
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("granted", [False, True])
def test_a_newer_paper_voids_the_approval_and_shows_a_new_draft(
    agent: Agent, granted: bool
) -> None:
    case_id = draft_pf(agent)
    before = agent.case(case_id)["approval"]
    if granted:
        agent.grant(case_id)  # and the worker has not come to it yet
    sha = _change_bank_letter(agent)
    agent.drain()
    case = agent.case(case_id)
    assert agent.office.records(agent.citizen) == []
    assert case["state"] == "AWAITING_APPROVAL"
    assert case["approval"]["payload_hash"] != before["payload_hash"]
    assert sha in [a["sha256"] for a in case["draft"]["attachments"]]
    assert case["draft"]["fields"]["account_holder_name"] == "Asha K Devi"
    assert agent.event(case_id, "PAPER_USED") == {"doc": "BANK_PROOF"}
    assert agent.approve(before, 409)["error"]["code"] == "APPROVAL_NOT_PENDING"
    approve(agent, case_id)


def test_a_paper_that_changes_nothing_leaves_the_approval_alone(agent: Agent) -> None:
    case_id = draft_pf(agent)
    before = agent.case(case_id)["approval"]
    agent.add_papers_of("asha")  # the same papers again
    agent.add_paper("MARKSHEET", pdf(["Paper: MARKSHEET", "Exam code: SIM-STORES-D"]))
    agent.drain()
    assert agent.case(case_id)["approval"]["approval_id"] == before["approval_id"]


def test_a_newer_paper_keeps_what_the_person_changed(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.move(case_id, TAKE_DATES)
    agent.drain()
    dates = agent.case(case_id)["draft"]["fields"]["service_periods"]
    _change_bank_letter(agent)
    agent.drain()
    draft = agent.case(case_id)["draft"]
    assert draft["fields"]["service_periods"] == dates
    assert "SERVICE_LETTER" in [a["kind"] for a in draft["attachments"]]


def test_a_gap_warning_puts_the_letter_before_the_statement(agent: Agent) -> None:
    """Also when the skill lists only the statement and the person has not given the letter."""
    declare = {"move": "ADD_DECLARATION", "declaration": "SERVICE_GAP_EXPLAINED"}
    assert agent.post("/lab/inject-skill", gap_skill(agent, move=declare))["accepted"]
    agent.add_papers_of("asha", "PASSBOOK", "BANK_PROOF")
    case_id = agent.tell("Withdraw my PF")
    agent.drain()
    (warning,) = agent.case(case_id)["warnings"]
    assert warning["moves"] == [{**TAKE_DATES, "needs_doc": "SERVICE_LETTER"}, declare]
    assert agent.code(f"/cases/{case_id}/moves", {"move": warning["moves"][0]}, 409) == (
        "NO_SUCH_PAPER"
    )
    before = agent.case(case_id)["approval"]
    agent.add_papers_of("asha", "SERVICE_LETTER")
    agent.drain()
    case = agent.case(case_id)
    assert case["approval"]["approval_id"] != before["approval_id"]
    assert case["warnings"][0]["moves"] == [{**TAKE_DATES, "available": True}, declare]
    agent.move(case_id, case["warnings"][0]["moves"][0])  # as it was offered, mark and all
    agent.drain()
    assert agent.case(case_id)["warnings"] == []
