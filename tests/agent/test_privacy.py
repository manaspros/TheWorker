"""F: what must never be stored, and what must never leave."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI

from theworker.agent import actions, api
from theworker.agent.settings import Peer
from theworker.common import pii
from theworker.demo.people import PEOPLE

from .conftest import Agent, AgentMaker, pdf
from .flows import approve, draft_pf, learn_and_support

_BODY = "23456789012"
AADHAAR_SHAPED = next(_BODY + str(d) for d in range(10) if pii.verhoeff_ok(_BODY + str(d)))


def _everything_stored(agent: Agent) -> str:
    tables = agent.rows(
        "SELECT table_name AS t FROM information_schema.tables"
        " WHERE table_schema = current_schema()"
    )
    found = []
    for table in tables:
        for row in agent.rows(f"SELECT to_jsonb(x) AS row FROM {table['t']} x"):
            text = json.dumps(row["row"], ensure_ascii=False)
            found.append(text)
            if table["t"] == "papers":
                found.append(bytes.fromhex(row["row"]["data"].removeprefix("\\x")).decode("latin1"))
    return "\n".join(found)


@pytest.mark.parametrize(
    "text",
    [
        f"Withdraw my PF. My number is {AADHAAR_SHAPED}",
        f"मेरा पीएफ निकलवा दो {AADHAAR_SHAPED[:4]} {AADHAAR_SHAPED[4:8]} {AADHAAR_SHAPED[8:]}",
        "Withdraw my PF. The OTP is 482913",
    ],
)
def test_f03_forbidden_numbers_in_speech_are_refused_and_not_stored(
    agent: Agent, text: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    reply = agent.post("/tell", {"text": text}, 422)
    assert reply["error"]["code"] == "PII_REFUSED"
    assert agent.get("/cases") == []
    for secret in (AADHAAR_SHAPED, AADHAAR_SHAPED[4:8], "482913"):
        assert secret not in _everything_stored(agent)
        assert secret not in json.dumps(reply)
        assert secret not in caplog.text


def test_f03_a_paper_with_a_forbidden_number_is_refused_and_not_stored(agent: Agent) -> None:
    data = pdf(["Paper: PASSBOOK", "Member name: Asha Kumari", f"Id: {AADHAAR_SHAPED}"])
    reply = agent.add_paper("PASSBOOK", data, 422)
    assert reply["error"]["code"] == "PII_REFUSED"
    assert agent.get("/papers") == []
    assert AADHAAR_SHAPED not in _everything_stored(agent)


def test_f03_a_picture_of_a_paper_is_refused_when_nobody_can_read_it(agent: Agent) -> None:
    photo = next(p for p in PEOPLE["asha"].papers if p.kind == "PHOTO")
    data = PEOPLE["asha"].path(photo).read_bytes()
    reply = agent.add_paper("PASSBOOK", data, 422)
    assert reply["error"]["code"] == "PICTURE_NEEDS_OCR"
    assert agent.get("/papers") == []


def test_f03_an_answer_with_a_forbidden_number_is_refused(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.ask_for(case_id, "account_holder_name")
    assert agent.answer(case_id, AADHAAR_SHAPED, 422)["error"]["code"] == "PII_REFUSED"
    assert AADHAAR_SHAPED not in _everything_stored(agent)


def test_f01_private_values_stay_out_of_profiles_peer_traffic_and_logs(
    make_agent: AgentMaker, serve: Callable[[FastAPI], str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    asha = make_agent()
    skill_id = learn_and_support(asha)
    asha.approve(asha.post(f"/skills/{skill_id}/publish"))
    url = serve(api.create_app(asha.settings, asha.pool, asha.brain))
    ravi = make_agent(peers={"asha": Peer(url, asha.settings.key.public_key)})
    ravi.post("/peers/request-skill", {"peer": "asha", "task": "PF_WITHDRAWAL"})
    ravi.drain()
    approve(ravi, draft_pf(ravi, "ravi"))

    sent = ravi.rows("SELECT body FROM sends WHERE kind = 'SKILL_REQUEST'")
    answered = asha.rows("SELECT response, requester_key FROM peer_log")
    assert sent
    assert answered
    public = json.dumps(
        [asha.get("/public/profile"), ravi.get("/public/profile"), sent, answered],
        ensure_ascii=False,
    )
    assert "Asha Kumari" in PEOPLE["asha"].private_values()
    for person in PEOPLE.values():
        for value in person.private_values():
            assert value not in public
            assert value not in caplog.text
    for agent in (asha, ravi):
        for secret in (agent.settings.owner_token, agent.settings.office_token):
            assert secret not in caplog.text


def test_f01_an_unexpected_error_shows_and_logs_no_values(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError("Asha Kumari 184500")

    monkeypatch.setattr(actions, "open_case", broken)
    reply = agent.post("/tell", {"text": "Withdraw my PF"}, 500)
    assert reply["error"]["code"] == "INTERNAL"
    bad = agent.post("/tell", {"txt": "Asha Kumari"}, 422)
    assert bad["error"]["code"] == "INVALID_REQUEST"
    assert "Asha" not in caplog.text + json.dumps([reply, bad])


def test_f02_the_office_gets_only_the_papers_that_the_filing_names(agent: Agent) -> None:
    case_id = draft_pf(agent)
    approve(agent, case_id)
    held = {p["kind"]: p["sha256"] for p in agent.get("/papers")}
    named = {a["kind"] for a in agent.case(case_id)["draft"]["attachments"]}
    assert set(held) - named == {"SERVICE_LETTER", "PHOTO", "MARKSHEET"}
    (body,) = agent.rows("SELECT body FROM sends WHERE case_id = %s", case_id)
    for kind in set(held) - named:
        assert held[kind] not in body["body"]
