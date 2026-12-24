"""Kills and races, with the operating system ending real worker processes."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import replace

import psycopg
import pytest
from fastapi import FastAPI

from theworker.agent import api, work
from theworker.agent.lab import KillPoint
from theworker.agent.settings import Peer
from theworker.agent.work import StaleLease
from theworker.contracts import SendKind

from .conftest import QUICK, Agent, AgentMaker, Json, Office, together, wait_for
from .flows import draft_pf, file_exam, file_pf, learn_and_support, refuse

POINTS: list[KillPoint] = [p for p in KillPoint if p is not KillPoint.NOW]


@pytest.fixture
def agent(make_agent: AgentMaker) -> Agent:
    return make_agent(**QUICK)


def _ready_to_file(agent: Agent) -> str:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    return case_id


def _ready_to_refile(agent: Agent) -> str:
    case_id = file_pf(agent)
    refuse(agent, case_id)
    agent.grant(case_id)
    return case_id


def _ready_to_remind(agent: Agent) -> str:
    case_id = file_pf(agent)
    agent.advance(days=3, minutes=1)
    return case_id


def _crash(agent: Agent, point: KillPoint, kind: SendKind) -> subprocess.Popen[bytes]:
    agent.post("/lab/kill", {"point": point, "kind": kind})
    return agent.start_worker()


def _died_there(agent: Agent, proc: subprocess.Popen[bytes]) -> None:
    assert proc.wait(40) == 137, agent.log.read_text("utf-8")[-2000:]
    (kill,) = agent.rows("SELECT armed, fired_pid FROM lab_kills")
    assert kill["armed"] is False
    assert kill["fired_pid"] is not None


# What the dead worker must have left behind for its send.
LEFT_BEHIND: dict[KillPoint, str | None] = {
    KillPoint.BEFORE_INTENT: None,
    KillPoint.AFTER_INTENT: "INTENT",
    KillPoint.AFTER_REQUEST_SENT: "IN_FLIGHT",
    KillPoint.AFTER_REPLY: "IN_FLIGHT",
    KillPoint.AFTER_RECORD: "RECORDED",
}


def _last_send(agent: Agent, kind: SendKind) -> Json | None:
    rows = agent.rows("SELECT * FROM sends WHERE kind = %s ORDER BY created_at", kind)
    return rows[-1] if rows else None


@pytest.mark.parametrize("kind", [SendKind.FILE, SendKind.REFILE, SendKind.REMIND, SendKind.AMEND])
def test_c01_kill_at_every_point_leaves_exactly_one_record(
    kind: SendKind, make_agent: AgentMaker, request: pytest.FixtureRequest
) -> None:
    ready = {
        SendKind.FILE: _ready_to_file,
        SendKind.REFILE: _ready_to_refile,
        SendKind.REMIND: _ready_to_remind,
    }
    if kind is SendKind.AMEND:
        office: Office = request.getfixturevalue("rules_office")
        agents = together(POINTS, lambda _: make_agent(office, **QUICK))
        cases = together(POINTS, lambda p: file_exam(agents[p]))
        office.change_rule()

        def amend(point: KillPoint) -> None:
            agents[point].drain()
            assert agents[point].case(cases[point])["approval"]["action"] == "AMEND"
            agents[point].grant(cases[point])

        together(POINTS, amend)
    else:
        agents = together(POINTS, lambda _: make_agent(**QUICK))
        cases = together(POINTS, lambda p: ready[kind](agents[p]))
    before = {p: len(a.office.records(a.citizen)) for p, a in agents.items()}

    dying = {p: _crash(a, p, kind) for p, a in agents.items()}
    for point, agent in agents.items():
        _died_there(agent, dying[point])
        send = _last_send(agent, kind)
        assert (send["state"] if send else None) == LEFT_BEHIND[point]
    for agent in agents.values():
        agent.start_worker()

    for point, agent in agents.items():

        def recorded(agent: Agent = agent) -> Json | None:
            send = _last_send(agent, kind)
            return send if send and send["state"] == "RECORDED" else None

        send = wait_for(recorded)
        assert send is not None
        agent.wait_state(cases[point], "FILED")
        records = agent.office.records(agent.citizen)
        assert len(records) == before[point] + 1, point
        assert records[-1]["idempotency_key"] == send["idempotency_key"]
        assert records[-1]["payload_hash"] == send["payload_hash"]
        assert len(agent.rows("SELECT 1 FROM sends WHERE kind = %s", kind)) == 1


def test_c01_kill_at_every_point_of_a_skill_request(
    make_agent: AgentMaker, serve: Callable[[FastAPI], str]
) -> None:
    asha = make_agent()
    skill_id = learn_and_support(asha)
    asha.approve(asha.post(f"/skills/{skill_id}/publish"))
    url = serve(api.create_app(asha.settings, asha.pool, asha.brain))
    peers = {"asha": Peer(url, asha.settings.key.public_key)}
    agents = together(POINTS, lambda _: make_agent(peers=peers, **QUICK))
    asked = {}
    for point, agent in agents.items():
        body = {"peer": "asha", "task": "PF_WITHDRAWAL"}
        asked[point] = agent.post("/peers/request-skill", body)["request_id"]
    dying = {p: _crash(a, p, SendKind.SKILL_REQUEST) for p, a in agents.items()}
    for point, agent in agents.items():
        _died_there(agent, dying[point])
        send = _last_send(agent, SendKind.SKILL_REQUEST)
        assert (send["state"] if send else None) == LEFT_BEHIND[point]
        agent.start_worker()
    for point, agent in agents.items():

        def answered(agent: Agent = agent) -> Json | None:
            (row,) = agent.get("/peers/requests")
            return row if row["status"] == "ANSWERED" else None

        row = wait_for(answered)
        assert row is not None
        assert [o["code"] for o in row["outcome"]] == ["HELD_AS_CANDIDATE"]
        log = asha.rows("SELECT * FROM peer_log WHERE request_id = %s", asked[point])
        assert len(log) == 1
        assert len(agent.get("/skills")) == 1


def test_c02_lost_reply_is_found_by_key_and_not_filed_again(
    faultless: Office, agent: Agent
) -> None:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    faultless.fault("DROP_REPLY_AFTER_COMMIT")
    agent.start_worker()
    agent.wait_state(case_id, "FILED")
    assert len(agent.office.records(agent.citizen)) == 1
    assert "REPLY_LOST" in agent.codes(case_id)
    assert agent.event(case_id, "FILED")["how"] == "LOOKUP"


@pytest.mark.parametrize("choice", ["LOOK_AGAIN", "SEND_AGAIN"])
def test_c03_unclear_lookup_asks_the_person(faultless: Office, agent: Agent, choice: str) -> None:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    faultless.fault("DROP_REPLY_AFTER_COMMIT")
    faultless.fault("LOOKUP_500", 3)
    agent.start_worker()
    case = agent.wait_state(case_id, "UNCLEAR")
    assert [q["code"] for q in case["questions"]] == ["SEND_UNCLEAR"]
    assert case["receipt"] is None
    agent.answer(case_id, "YES_DONE", 422)
    agent.answer(case_id, choice)
    agent.wait_state(case_id, "FILED")
    assert len(agent.office.records(agent.citizen)) == 1


def test_c03_one_or_two_unclear_lookups_do_not_bother_the_person(
    faultless: Office, agent: Agent
) -> None:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    faultless.fault("DROP_REPLY_AFTER_COMMIT")
    faultless.fault("LOOKUP_500", 2)
    agent.drain()
    assert agent.case(case_id)["state"] == "FILED"
    assert "SEND_UNCLEAR" not in agent.codes(case_id)


def test_c04_stale_worker_cannot_write(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    old = work.claim(agent.settings, agent.pool, agent.brain, agent.wire, "old")
    assert old is not None
    # The old worker stalls until its lease has run out, and another takes the case.
    agent.run("UPDATE leases SET until = clock_timestamp() WHERE fence = %s", old.fence)
    new = work.claim(agent.settings, agent.pool, agent.brain, agent.wire, "new")
    assert new is not None
    assert new.resource == old.resource
    assert new.fence > old.fence

    with pytest.raises(StaleLease), old.tx():
        pass
    # Even a worker that skipped its own check is refused by the database.
    with agent.pool.connection() as conn:
        conn.execute(
            "SELECT set_config('tw.resource', %s, true), set_config('tw.fence', %s, true)",
            (old.resource, str(old.fence)),
        )
        with pytest.raises(psycopg.DatabaseError, match="stale fence"):
            conn.execute("UPDATE cases SET state = 'READING' WHERE case_id = %s", (case_id,))
        conn.rollback()
    with new.tx() as conn:
        conn.execute("UPDATE cases SET lang = lang WHERE case_id = %s", (case_id,))
    (row,) = agent.rows("SELECT fence FROM cases WHERE case_id = %s", case_id)
    assert row["fence"] == new.fence


def test_b02_two_workers_race_one_send(make_agent: AgentMaker) -> None:
    agent = make_agent()
    cases = []
    agent.add_papers_of("asha")
    for _ in range(6):
        cases.append(agent.tell("पीएफ निकलवा दो"))
    agent.drain()
    workers = [agent.start_worker(), agent.start_worker()]
    wait_for(lambda: len(agent.rows("SELECT 1 FROM worker_runs")) == 2)
    for case_id in cases:
        agent.grant(case_id)
    for case_id in cases:
        agent.wait_state(case_id, "FILED")
    assert all(w.poll() is None for w in workers)
    records = agent.office.records(agent.citizen)
    assert len(records) == len(cases)
    assert len({r["idempotency_key"] for r in records}) == len(cases)
    owners = agent.rows(
        "SELECT count(DISTINCT owner) AS n FROM leases WHERE resource LIKE 'case%%'"
    )
    assert owners[0]["n"] >= 1


def test_a05_follow_up_survives_a_worker_restart(agent: Agent) -> None:
    case_id = file_pf(agent)
    first = agent.start_worker()
    wait_for(lambda: agent.get("/lab/worker")["pid"])
    agent.post("/lab/kill", {"point": "NOW"})
    assert first.wait(20) == 137
    agent.advance(days=3, minutes=1)
    agent.start_worker()

    def reminders() -> int:
        return [r["kind"] for r in agent.office.records(agent.citizen)].count("REMIND")

    wait_for(lambda: reminders() == 1)
    agent.advance(days=4)
    wait_for(lambda: reminders() == 2)
    assert agent.get("/lab/worker")["restarts"] == 1
    assert agent.case(case_id)["state"] == "FILED"


def _unclear(agent: Agent, office: Office) -> str:
    case_id = draft_pf(agent)
    agent.grant(case_id)
    office.fault("DROP_REPLY_AFTER_COMMIT")
    office.fault("LOOKUP_500", 3)
    agent.drain()
    assert agent.case(case_id)["state"] == "UNCLEAR"
    return case_id


def test_i4_an_unclear_send_is_not_forgotten_while_the_office_is_down(
    faultless: Office, agent: Agent
) -> None:
    case_id = _unclear(agent, faultless)
    reachable = agent.wire._settings
    agent.wire._settings = replace(reachable, office_url="http://127.0.0.1:9")
    agent.answer(case_id, "SEND_AGAIN")
    assert agent.once()
    # No connection this time, but the first request did arrive.
    assert [s["state"] for s in agent.rows("SELECT state FROM sends")] == ["IN_FLIGHT"]
    agent.post(f"/cases/{case_id}/cancel", {})
    agent.wire._settings = reachable
    agent.drain()
    (record,) = agent.office.records(agent.citizen)
    assert agent.case(case_id)["filing_id"] == record["filing_id"]


def test_i4_a_cancelled_send_is_looked_up_for_longer_than_three_tries(
    faultless: Office, agent: Agent
) -> None:
    case_id = _unclear(agent, faultless)
    faultless.fault("LOOKUP_500", 4)
    agent.post(f"/cases/{case_id}/cancel", {})
    agent.drain()
    assert "FILED_AFTER_CANCEL" in agent.codes(case_id)


@pytest.mark.parametrize("outcome", ["ACCEPTED", "REFUSED"])
def test_an_unclear_reminder_does_not_delay_the_decision(
    faultless: Office, agent: Agent, outcome: str
) -> None:
    case_id = file_pf(agent)
    faultless.fault("DROP_REPLY_AFTER_COMMIT")
    faultless.fault("LOOKUP_500", 3)
    agent.advance(days=3, hours=1)
    agent.drain()
    assert agent.case(case_id)["state"] == "UNCLEAR"
    agent.office.decide(agent.case(case_id)["filing_id"], outcome)
    agent.drain()
    if outcome == "ACCEPTED":
        assert agent.case(case_id)["state"] == "DONE"
        return
    agent.grant(case_id)  # and the reminder does not stand in the way of the next filing
    agent.drain()
    assert agent.case(case_id)["state"] == "FILED"


def test_i2_an_expired_send_is_asked_about_again_and_then_filed_once(agent: Agent) -> None:
    case_id = draft_pf(agent)
    reachable = agent.wire._settings
    agent.wire._settings = replace(reachable, office_url="http://127.0.0.1:9")
    old = agent.grant(case_id)["approval_id"]
    assert agent.once()
    agent.advance(days=30)
    agent.wire._settings = reachable
    agent.drain()
    assert agent.event(case_id, "APPROVAL_VOID") == {"approval_id": old, "reason": "EXPIRED"}
    case = agent.case(case_id)
    assert (case["state"], case["approval"]["status"]) == ("AWAITING_APPROVAL", "PENDING")
    agent.grant(case_id)
    agent.drain()
    assert len(agent.office.records(agent.citizen)) == 1
