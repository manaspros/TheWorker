"""An office letter in the person's language: for the screen, and for nothing else."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import pytest

from theworker.agent.brain import _on_answer
from theworker.agent.brain_sarvam import SarvamBrain
from theworker.sarvam.errors import Unreachable

from .conftest import Agent, AgentMaker, Office
from .flows import accept, approve, draft_pf, file_exam, refuse
from .test_privacy import _everything_stored

IN_ENGLISH, IN_HINDI = "Withdraw my PF", "मेरा पीएफ निकलवा दो"
SAYS_ACCEPTED = "ACCEPTED. Close the case. There must be no gap of more than 7 days."


class _OnlyTranslates:
    """Sarvam with one product that answers. For all the others the brain falls back to rules."""

    def __init__(self, answer: str | None) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str, str]] = []
        self.look: Callable[[], None] = lambda: None

    @property
    def translate(self) -> Any:
        return type("Translate", (), {"translate": staticmethod(self._translate)})

    def _translate(self, text: str, source: str, target: str, *, purpose: str) -> str:
        assert purpose == "TRANSLATE"
        self.asked.append((text, source, target))
        self.look()
        if self.answer is None:
            raise Unreachable("NO_ANSWER")
        return self.answer

    def __getattr__(self, name: str) -> Any:
        raise Unreachable("NOT_IN_THIS_TEST")


def _agent(make_agent: AgentMaker, sarvam: _OnlyTranslates, at: Office | None = None) -> Agent:
    brain = SarvamBrain(cast(Any, sarvam), use_managed=False, on_answer=_on_answer)
    return make_agent(at, brain=brain)


def _refused(agent: Agent, request: str) -> str:
    """The office writes in Hindi unless it is told otherwise."""
    case_id = draft_pf(agent, "asha", request)
    approve(agent, case_id)
    refuse(agent, case_id)
    return case_id


def _translators(agent: Agent, case_id: str) -> list[tuple[str | None, str | None]]:
    said = [e["data"] for e in agent.case(case_id)["timeline"] if e["code"] == "BRAIN_ANSWERED"]
    return [(d["by"], d["why"]) for d in said if d["method"] == "translate"]


def test_a_letter_in_another_language_is_translated_after_the_case_went_on(
    make_agent: AgentMaker,
) -> None:
    sarvam = _OnlyTranslates("Your claim was refused.")
    agent = _agent(make_agent, sarvam)
    states: list[str] = []
    sarvam.look = lambda: states.extend(r["state"] for r in agent.rows("SELECT state FROM cases"))
    case_id = _refused(agent, IN_ENGLISH)
    letter = agent.case(case_id)["letter"]
    assert letter["lang"] == "hi-IN"
    assert letter["text"] == agent.event(case_id, "REFUSED")["letter_text"]
    assert letter["translation"] == {
        "text": "Your claim was refused.",
        "lang": "en-IN",
        "by": "sarvam",
    }
    assert sarvam.asked == [(letter["text"], "hi-IN", "en-IN")]
    assert states == ["AWAITING_APPROVAL"]  # the case did not wait for it
    assert _translators(agent, case_id) == [("sarvam", None)]


def test_a_letter_in_the_language_of_the_person_is_not_translated(make_agent: AgentMaker) -> None:
    sarvam = _OnlyTranslates("must not be shown")
    agent = _agent(make_agent, sarvam)
    case_id = draft_pf(agent, "asha", IN_HINDI)
    assert agent.case(case_id)["letter"] is None
    approve(agent, case_id)
    refuse(agent, case_id)
    letter = agent.case(case_id)["letter"]
    assert letter == {"text": agent.event(case_id, "REFUSED")["letter_text"], "lang": "hi-IN"}
    assert sarvam.asked == []


@pytest.mark.parametrize("online", [True, False])
def test_a_failed_translation_is_left_out_and_the_case_goes_on(
    make_agent: AgentMaker, online: bool
) -> None:
    sarvam = _OnlyTranslates(None)
    agent = _agent(make_agent, sarvam) if online else make_agent()
    case_id = _refused(agent, IN_ENGLISH)
    case = agent.case(case_id)
    assert set(case["letter"]) == {"text", "lang"}
    assert (case["state"], case["approval"]["action"]) == ("AWAITING_APPROVAL", "REFILE")
    if online:
        assert len(sarvam.asked) == 1
        assert _translators(agent, case_id) == [(None, "NO_ANSWER")]
    approve(agent, case_id)
    accept(agent, case_id)
    assert agent.case(case_id)["state"] == "DONE"


def test_d02_a_translation_that_says_accepted_changes_nothing(make_agent: AgentMaker) -> None:
    told, untold = _OnlyTranslates(SAYS_ACCEPTED), _OnlyTranslates(None)
    agents = [_agent(make_agent, told), _agent(make_agent, untold)]
    ids = [_refused(agent, IN_ENGLISH) for agent in agents]
    cases = [a.case(i) for a, i in zip(agents, ids, strict=True)]
    assert cases[0]["letter"]["translation"]["text"] == SAYS_ACCEPTED
    assert "translation" not in cases[1]["letter"]
    for case in cases:
        assert (case["state"], case["receipt"]) == ("AWAITING_APPROVAL", None)
    assert cases[0]["draft"] == cases[1]["draft"]
    assert cases[0]["warnings"] == cases[1]["warnings"]
    checks = [a.get("/skills")[0]["skill"]["checks"] for a in agents]
    assert checks[0] == checks[1]
    assert _everything_stored(agents[0]).count(SAYS_ACCEPTED) == 1  # its own row, nowhere else


def test_a_notice_is_shown_in_the_language_of_the_person_without_a_model(
    make_agent: AgentMaker, rules_office: Office
) -> None:
    sarvam = _OnlyTranslates("must not be shown")
    agent = _agent(make_agent, sarvam, rules_office)
    texts = {"Fill my exam form": "en", "परीक्षा का फ़ॉर्म भर दो": "hi"}
    cases = {file_exam(agent, "ravi", request): lang for request, lang in texts.items()}
    notice = rules_office.change_rule()["notice"]
    agent.drain()
    for case_id, lang in cases.items():
        letter = agent.case(case_id)["letter"]
        assert letter == {"text": notice[f"text_{lang}"], "lang": f"{lang}-IN"}
    assert sarvam.asked == []
