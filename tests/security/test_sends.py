"""I2, I4 and I10: what can go wrong between the approval and the office's record."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace

from agent.conftest import QUICK, Agent, AgentMaker
from agent.flows import draft_pf, file_pf
from fastapi import Response

from theworker.agent import work, worker
from theworker.agent.settings import Peer
from theworker.common.signing import Keypair

from .conftest import Gateway


def _lose_first_reply_and_every_lookup(gateway: Gateway) -> None:
    """The office commits the filing, and the agent can learn nothing about it."""
    gateway.lookups_work = False

    def lose(_: str, forward: Callable[[], Response]) -> Response:
        forward()
        return Response("bad gateway", 502)

    gateway.on_post = lose


def _until_unclear(agent: Agent) -> str:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    agent.drain()
    assert agent.case(case_id)["state"] == "UNCLEAR"
    assert len(agent.office.records(agent.citizen)) == 1  # the office has it
    return case_id


def test_i4_cancelling_an_unclear_send_still_finds_the_filing(
    make_agent: AgentMaker, gateway: Gateway
) -> None:
    agent = make_agent(office_url=gateway.url)
    _lose_first_reply_and_every_lookup(gateway)
    case_id = _until_unclear(agent)
    agent.post(f"/cases/{case_id}/cancel", {})
    gateway.lookups_work = True
    agent.drain()
    (record,) = agent.office.records(agent.citizen)
    assert agent.case(case_id)["filing_id"] == record["filing_id"]


def test_i4_send_again_then_cancel_still_finds_the_filing(
    make_agent: AgentMaker, gateway: Gateway
) -> None:
    agent = make_agent(office_url=gateway.url)
    _lose_first_reply_and_every_lookup(gateway)
    case_id = _until_unclear(agent)
    agent.answer(case_id, "SEND_AGAIN")
    agent.post(f"/cases/{case_id}/cancel", {})  # before the worker gets to it
    gateway.lookups_work = True
    agent.drain()
    (record,) = agent.office.records(agent.citizen)
    assert agent.case(case_id)["filing_id"] == record["filing_id"]


def test_a_cancelled_case_is_not_filed_afterwards(make_agent: AgentMaker, gateway: Gateway) -> None:
    agent = make_agent(office_url=gateway.url)
    # The request is lost before the office, so the office can truthfully say it has nothing.
    gateway.on_post = lambda _path, _forward: Response("bad gateway", 502)
    case_id = draft_pf(agent)
    agent.grant(case_id)
    assert agent.once()
    assert [s["state"] for s in agent.rows("SELECT state FROM sends")] == ["IN_FLIGHT"]
    agent.post(f"/cases/{case_id}/cancel", {})
    gateway.on_post = lambda _path, forward: forward()
    agent.drain()
    assert agent.case(case_id)["state"] == "CANCELLED"
    assert agent.office.records(agent.citizen) == []


def test_i4_a_4xx_that_is_not_from_the_office_is_not_a_definite_no(
    make_agent: AgentMaker, gateway: Gateway
) -> None:
    agent = make_agent(office_url=gateway.url)
    _lose_first_reply_and_every_lookup(gateway)
    case_id = _until_unclear(agent)
    # The person asks to send again while a proxy answers for an office that is being moved.
    gateway.on_post = lambda _path, _forward: Response("<h1>404 Not Found</h1>", 404)
    agent.answer(case_id, "SEND_AGAIN")
    agent.drain()
    gateway.on_post = lambda _path, forward: forward()
    gateway.lookups_work = True
    agent.drain()
    if "SEND_REJECTED" in agent.codes(case_id):
        # Told that the office refused the request, the person does what the app offers.
        agent.answer(case_id, "PREPARE_AGAIN")
        agent.drain()
        agent.grant(case_id)
        agent.drain()
    kinds = [r["kind"] for r in agent.office.records(agent.citizen)]
    assert kinds == ["FILE"], "one approved request, two filings at the office"


def test_i10_a_slow_peer_cannot_hold_the_worker_past_its_lease(
    make_agent: AgentMaker, dripping_url: str
) -> None:
    peers = {"slow": Peer(dripping_url, Keypair.generate().public_key)}
    agent = make_agent(peers=peers, **QUICK)
    agent.run("UPDATE timers SET status = 'DONE' WHERE kind = 'NOTICES'")
    agent.post("/peers/request-skill", {"peer": "slow", "task": "PF_WITHDRAWAL"})
    began = time.monotonic()
    assert agent.once()
    assert time.monotonic() - began < agent.settings.lease_seconds


def test_i10_a_worker_that_lost_its_lease_cannot_move_a_timer(agent: Agent) -> None:
    draft_pf(agent)
    agent.run("UPDATE timers SET status = 'DONE'")
    case_id = agent.tell("मेरा पीएफ निकलवा दो")

    def claim(owner: str) -> work.Work:
        job = work.claim(agent.settings, agent.pool, agent.brain, agent.wire, owner)
        assert job is not None
        assert job.timer["case_id"] == case_id
        return job

    paused = claim("paused")
    agent.run("UPDATE leases SET until = clock_timestamp() - interval '1 second'")
    current = claim("current")
    assert current.fence > paused.fence
    query = "SELECT due_at, failures FROM timers WHERE timer_id = %s"
    before = agent.rows(query, current.timer["timer_id"])
    # The paused worker wakes up, and its step fails for a reason that is not the fence.
    worker._back_off(paused)
    assert agent.rows(query, current.timer["timer_id"]) == before


def test_one_reminder_after_a_long_absence(agent: Agent) -> None:
    file_pf(agent)
    agent.advance(days=8)  # the phone was off on day 3 and on day 7
    agent.drain()
    kinds = [r["kind"] for r in agent.office.records(agent.citizen)]
    assert kinds.count("REMIND") == 1


def test_i2_an_approval_does_not_outlive_its_day_while_the_office_is_unreachable(
    agent: Agent,
) -> None:
    case_id = draft_pf(agent)
    reachable = agent.wire._settings
    agent.wire._settings = replace(reachable, office_url="http://127.0.0.1:9")
    agent.grant(case_id)
    assert agent.once()
    assert "OFFICE_UNREACHABLE" in agent.codes(case_id)
    agent.advance(days=30)
    agent.wire._settings = reachable
    agent.drain()
    assert agent.office.records(agent.citizen) == []
