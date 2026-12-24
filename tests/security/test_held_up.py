"""Attacks that the product withstood. They pass, and are kept so that they go on passing."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from agent.conftest import Agent, AgentMaker, Office
from agent.flows import draft_pf
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from theworker.agent import worker
from theworker.agent.settings import Peer
from theworker.agent.wire import Wire
from theworker.common.signing import Keypair


class _PausedAfterReply(Wire):
    """The office has answered, and then this worker's machine goes to sleep."""

    def __init__(self, settings: Any) -> None:
        super().__init__(settings)
        self.asleep, self.wake = threading.Event(), threading.Event()

    def send(self, *args: Any, **kwargs: Any) -> Any:
        result = super().send(*args, **kwargs)
        self.asleep.set()
        assert self.wake.wait(60)
        return result


def test_a_paused_worker_that_comes_back_changes_nothing(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.run("UPDATE timers SET status = 'DONE' WHERE kind = 'NOTICES'")
    agent.grant(case_id)
    wire = _PausedAfterReply(agent.settings)

    def paused() -> None:
        worker.run_once(agent.settings, agent.pool, agent.brain, wire, "paused")

    sleeper = threading.Thread(target=paused)
    sleeper.start()
    assert wire.asleep.wait(30)
    agent.run("UPDATE leases SET until = clock_timestamp() - interval '1 second'")
    agent.drain()
    before = (agent.case(case_id), agent.rows("SELECT * FROM sends"))
    assert before[0]["state"] == "FILED"
    wire.wake.set()
    sleeper.join(30)
    wire.close()
    assert (agent.case(case_id), agent.rows("SELECT * FROM sends")) == before
    assert len(agent.office.records(agent.citizen)) == 1


def test_many_grants_at_once_make_one_send(agent: Agent) -> None:
    case_id = draft_pf(agent)
    approval = agent.case(case_id)["approval"]
    path = f"/approvals/{approval['approval_id']}/grant"
    body = {"payload_hash": approval["payload_hash"]}
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(lambda _: agent.http.post(path, json=body), range(16)))
    assert sorted({r.status_code for r in replies}) == [200, 409]
    assert [r.status_code for r in replies].count(200) == 1
    agent.drain()
    assert len(agent.office.records(agent.citizen)) == 1


def test_a_peer_cannot_send_the_agent_somewhere_else(
    make_agent: AgentMaker, serve: Callable[[FastAPI], str]
) -> None:
    hits: list[str] = []
    inside, peer = FastAPI(), FastAPI()

    @inside.api_route("/{path:path}", methods=["GET", "POST"])
    def secret(path: str) -> dict[str, str]:
        hits.append(path)
        return {}

    target = serve(inside)

    @peer.post("/peer/skill-requests")
    def elsewhere() -> RedirectResponse:
        return RedirectResponse(f"{target}/desk/queue", 307)

    agent = make_agent(peers={"asha": Peer(serve(peer), Keypair.generate().public_key)})
    agent.post("/peers/request-skill", {"peer": "asha", "task": "PF_WITHDRAWAL"})
    for _ in range(10):
        agent.once()
    assert hits == []


def test_every_office_route_checks_the_role(office: Office) -> None:
    spec = office.client.get(f"{office.url}/openapi.json").json()
    desk = {
        (method.upper(), path.replace("{filing_id}", "fl_none"))
        for path, methods in spec["paths"].items()
        for method in methods
        if path.startswith("/desk/")
    }
    assert len(desk) >= 5
    citizen = next(iter(office.agents.values()))
    for method, path in sorted(desk):
        for token, expected in ((citizen, 403), ("wrong", 401), (None, 401)):
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            reply = office.client.request(method, office.url + path, headers=headers, json={})
            assert reply.status_code == expected, (method, path)
