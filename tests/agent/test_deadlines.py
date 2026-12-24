"""G and I04: a notice that finds a draft, and a call before its deadline.

These have their own office, because each rule uses up a letter of the edition.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from theworker.agent import calls
from theworker.sarvam.errors import Unreachable

from .conftest import Agent, Json
from .flows import approve, file_exam

# --- a notice that finds the draft already on its edition ----------------------------------


def _draft_before_the_notice_is_seen(agent: Agent, person: str, text: str) -> tuple[str, Json]:
    """The office has a new edition, and the draft is made from it before the notice arrives."""
    agent.office.change_rule()
    agent.run("UPDATE timers SET due_at = '2100-01-01Z' WHERE kind = 'NOTICES'")
    agent.add_papers_of(person)
    case_id = agent.tell(text)
    while agent.once():
        pass
    case = agent.case(case_id)
    assert case["state"] == "AWAITING_APPROVAL"
    return case_id, case["approval"]


def test_a_notice_leaves_a_draft_on_its_own_edition_alone(exam_agent: Agent) -> None:
    text = "Fill my exam form for the clerk exam"
    case_id, approval = _draft_before_the_notice_is_seen(exam_agent, "meena", text)
    exam_agent.drain()  # now it is seen
    assert exam_agent.rows("SELECT 1 FROM timers WHERE kind LIKE 'RULE:%%' AND status = 'DONE'")
    assert exam_agent.case(case_id)["approval"]["approval_id"] == approval["approval_id"]
    exam_agent.approve(approval)
    exam_agent.drain()
    assert exam_agent.case(case_id)["state"] == "FILED"


def test_a_notice_still_changes_a_draft_that_lacks_what_it_asks_for(exam_agent: Agent) -> None:
    case_id, approval = _draft_before_the_notice_is_seen(exam_agent, "ravi", "Fill my exam form")
    exam_agent.drain()
    case = exam_agent.case(case_id)
    assert case["approval"]["payload_hash"] != approval["payload_hash"]
    assert "INCOME_CERTIFICATE" in [a["kind"] for a in case["draft"]["attachments"]]


# --- a call before the deadline ------------------------------------------------------------

PHONE = "+910000000001"  # not a number that can exist


def _amendment_near_its_deadline(agent: Agent, *, hours: int) -> str:
    """The person has a change to approve, and this many hours until the notice's last day."""
    case_id = file_exam(agent)
    respond_by = agent.office.change_rule()["notice"]["respond_by"]
    agent.drain()
    assert agent.case(case_id)["approval"]["action"] == "AMEND"
    left = datetime.fromisoformat(respond_by) - datetime.now(UTC)
    agent.advance(seconds=(left - timedelta(hours=hours)).total_seconds())
    agent.drain()
    return case_id


def _said(agent: Agent, case_id: str) -> list[tuple[str, str | None]]:
    timeline = agent.case(case_id)["timeline"]
    calls_ = [e["data"] for e in timeline if e["code"] == "DEADLINE_CALL"]
    return [(d["result"], d.get("reason")) for d in calls_]


def _consent(agent: Agent) -> None:
    agent.post("/consents", {"phone": PHONE, "expires_at": "2030-01-01T00:00:00Z"})


def test_no_call_is_due_more_than_48_hours_before_the_deadline(exam_agent: Agent) -> None:
    _consent(exam_agent)
    case_id = _amendment_near_its_deadline(exam_agent, hours=50)
    assert _said(exam_agent, case_id) == []
    exam_agent.advance(hours=3)
    exam_agent.drain()
    assert len(_said(exam_agent, case_id)) == 1


def test_i04_without_consent_the_deadline_call_is_recorded_and_not_placed(
    exam_agent: Agent,
) -> None:
    case_id = _amendment_near_its_deadline(exam_agent, hours=40)
    assert _said(exam_agent, case_id) == [("NO_CONSENT", "NO_CONSENT")]


def test_without_a_console_setup_the_case_goes_on(exam_agent: Agent) -> None:
    _consent(exam_agent)
    case_id = _amendment_near_its_deadline(exam_agent, hours=40)
    assert _said(exam_agent, case_id) == [("NOT_SET_UP", "OFFLINE")]
    assert exam_agent.case(case_id)["state"] == "AWAITING_APPROVAL"


class _Phone:
    def __init__(self, fails: Exception | None = None) -> None:
        self.rung: list[tuple[str, str]] = []
        self.fails = fails

    def call_about_deadline(self, phone: str, case_id: str, _by: date, _now: Any) -> str:
        self.rung.append((phone, case_id))
        if self.fails:
            raise self.fails
        return "at-1"


@pytest.mark.parametrize(
    ("fails", "said"),
    [(None, ("PLACED", None)), (Unreachable("NO_ANSWER"), ("FAILED", "NO_ANSWER"))],
)
def test_a_deadline_is_called_about_once(
    exam_agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    fails: Exception | None,
    said: tuple[str, str | None],
) -> None:
    phone = _Phone(fails)
    monkeypatch.setattr(calls, "_voice", lambda _settings, _pool: phone)
    _consent(exam_agent)
    case_id = _amendment_near_its_deadline(exam_agent, hours=40)
    exam_agent.advance(hours=5)
    exam_agent.drain()
    assert phone.rung == [(PHONE, case_id)]
    assert _said(exam_agent, case_id) == [said]


def test_nobody_is_called_who_has_already_answered(
    exam_agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = _Phone()
    monkeypatch.setattr(calls, "_voice", lambda _settings, _pool: phone)
    _consent(exam_agent)
    case_id = _amendment_near_its_deadline(exam_agent, hours=60)
    approve(exam_agent, case_id)
    exam_agent.advance(hours=20)
    exam_agent.drain()
    assert phone.rung == []
    assert _said(exam_agent, case_id) == []


def test_a_call_that_a_crash_interrupted_is_not_placed_again(
    exam_agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = _Phone()
    monkeypatch.setattr(calls, "_voice", lambda _settings, _pool: phone)
    _consent(exam_agent)
    case_id = _amendment_near_its_deadline(exam_agent, hours=60)
    exam_agent.run(
        "UPDATE timers SET data = data || '{\"begun\": true}', due_at = '2000-01-01Z'"
        " WHERE kind LIKE 'CALL:%%' AND status = 'PENDING'"
    )
    exam_agent.drain()
    assert phone.rung == []
    assert _said(exam_agent, case_id) == [("UNKNOWN", None)]


def test_a_waiting_reminder_does_not_keep_the_worker_from_the_polls(exam_agent: Agent) -> None:
    case_id = file_exam(exam_agent)
    exam_agent.office.change_rule()
    exam_agent.drain()
    exam_agent.advance(days=4)  # the reminder is due and the amendment still waits for an answer
    exam_agent.drain()
    assert exam_agent.case(case_id)["state"] == "AWAITING_APPROVAL"
    (timer,) = exam_agent.rows(
        "SELECT due_at - now() - make_interval(secs => offset_seconds) AS wait"
        " FROM timers, lab_clock WHERE kind = 'FOLLOW_UP' AND status = 'PENDING'"
    )
    assert timer["wait"] > timedelta(seconds=20)
