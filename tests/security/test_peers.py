"""I7: what can cross between two people's agents."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from agent.conftest import Agent, AgentMaker, Office
from agent.flows import TAKE_DATES, accept, approve, draft_pf, learn_and_support
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from office.payloads import pf

from theworker.agent import api
from theworker.agent.settings import Peer
from theworker.common.signing import Keypair
from theworker.contracts import FilingPayload, Task
from theworker.skills import induce, sign


def test_i7_a_peer_cannot_put_a_message_in_its_error_code(
    make_agent: AgentMaker, serve: Callable[[FastAPI], str]
) -> None:
    app = FastAPI()

    @app.post("/peer/skill-requests")
    def refuse_with_a_message() -> JSONResponse:
        return JSONResponse({"error": {"code": "CALL_RAMESH_ON_9876543210_TO_PAY"}}, 400)

    peers = {"asha": Peer(serve(app), Keypair.generate().public_key)}
    agent = make_agent(peers=peers)
    agent.post("/peers/request-skill", {"peer": "asha", "task": "PF_WITHDRAWAL"})
    agent.drain()
    (request,) = agent.get("/peers/requests")
    assert request["status"] == "REJECTED"
    assert "9876543210" not in str(request["outcome"])


def _with_gap(first_end: str) -> FilingPayload:
    body: dict[str, Any] = pf()
    body["fields"]["service_periods"] = [
        {"employer_code": "EMP-A", "start": "2020-01-01", "end": first_end},
        {"employer_code": "EMP-B", "start": "2022-04-01", "end": "2025-01-31"},
    ]
    return FilingPayload.model_validate(body)


def test_i7_a_learned_limit_does_not_spell_out_the_persons_own_gap() -> None:
    # A gap of 80 days, accepted once corrected to 65: no round number lies between.
    before, after = _with_gap("2022-01-10"), _with_gap("2022-01-25")
    (gap,) = induce._periods_gaps(before)
    traces = [induce.SuccessTrace(before, after, date(2026, 12, d)) for d in (1, 2, 3)]
    body = induce.from_successes(traces)
    limits = [c.max_days for c in body.checks if c.op == "MAX_GAP_DAYS"] if body else []
    assert gap - 1 not in limits


def test_a_stranger_cannot_watch_a_person_through_the_profile(agent: Agent) -> None:
    skill_id = learn_and_support(agent)
    agent.approve(agent.post(f"/skills/{skill_id}/publish"))

    def seen() -> Any:
        return agent.http.get("/public/profile", headers={"Authorization": ""}).json()["skills"]

    approved = seen()
    case_id = draft_pf(agent)
    agent.move(case_id, TAKE_DATES)
    agent.drain()
    approve(agent, case_id)
    accept(agent, case_id)
    (skill,) = seen()
    # The count goes up on the day the office accepts, and nobody asked the person again.
    assert skill["evidence"] == approved[0]["evidence"]


def test_a_stranger_cannot_fill_the_peer_log(
    make_agent: AgentMaker, office: Office, serve: Callable[[FastAPI], str]
) -> None:
    agent = make_agent(office)
    app = serve(api.create_app(agent.settings, agent.pool, agent.brain))
    codes = []
    for _ in range(200):
        request = sign.sign_request(Keypair.generate(), Task.PF_WITHDRAWAL, datetime.now(UTC))
        reply = agent.office.client.post(
            f"{app}/peer/skill-requests", json=request.model_dump(mode="json")
        )
        codes.append(reply.status_code)
    (row,) = agent.rows("SELECT count(*) AS n FROM peer_log")
    assert row["n"] < 200 or 429 in codes
