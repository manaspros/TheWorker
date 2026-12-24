"""A01: the story between separate processes and databases, started the way the demo starts them."""

from __future__ import annotations

import secrets
from typing import Any

import httpx

from theworker.demo.people import PEOPLE
from theworker.stack import Stack

from .conftest import Json, wait_for
from .flows import TAKE_DATES


class _Person:
    def __init__(self, stack: Stack, name: str) -> None:
        self.name = name
        token = stack.config["agents"][name]["owner_token"]
        self.http = httpx.Client(
            base_url=stack.url(name), headers={"Authorization": f"Bearer {token}"}, timeout=30
        )

    def post(self, path: str, body: Any = None, **kwargs: Any) -> Any:
        reply = self.http.post(path, json=body, **kwargs)
        assert reply.is_success, reply.text
        return reply.json()

    def get(self, path: str) -> Any:
        return self.http.get(path).raise_for_status().json()

    def start_case(self, text: str) -> str:
        who = PEOPLE[self.name]
        for paper in who.papers:
            files = {"file": ("p", who.path(paper).read_bytes())}
            self.http.post("/papers", files=files, data={"kind": paper.kind}).raise_for_status()
        return str(self.post("/tell", {"text": text})["case_id"])

    def wait(self, case_id: str, state: str) -> Json:
        def look() -> Json | None:
            case = self.get(f"/cases/{case_id}")
            return case if case["state"] == state else None

        return wait_for(look, 60) or {}

    def approve(self, approval: Json) -> None:
        body = {"payload_hash": approval["payload_hash"]}
        self.post(f"/approvals/{approval['approval_id']}/grant", body)


def test_a01_ashas_refusal_saves_ravi_from_the_same_one() -> None:
    prefix = f"t{secrets.token_hex(4)}"
    with Stack(prefix=prefix, parts=["office", "asha", "ravi"], brain="rules") as stack:
        tokens = stack.config["office"]["tokens"]
        desk = httpx.Client(
            base_url=stack.url("office"),
            headers={"Authorization": f"Bearer {tokens['officer']}"},
            timeout=30,
        )

        def decide(case: Json) -> str:
            """The office's own agent drafts, and the officer signs what it drafted."""
            path = f"/desk/filings/{case['filing_id']}"
            drafted = desk.post(path + "/draft").raise_for_status().json()
            body = {
                "outcome": drafted["proposed_outcome"],
                "letter_text": drafted["letter_text"],
                "letter_lang": drafted["letter_lang"],
            }
            desk.post(path + "/decision", json=body).raise_for_status()
            return str(body["outcome"])

        asha, ravi = _Person(stack, "asha"), _Person(stack, "ravi")
        mine = asha.start_case("मेरा पीएफ निकलवा दो")
        asha.post("/lab/kill", {"point": "AFTER_REQUEST_SENT", "kind": "FILE"})
        asha.approve(asha.wait(mine, "AWAITING_APPROVAL")["approval"])
        assert decide(asha.wait(mine, "FILED")) == "REFUSED"
        assert asha.get("/lab/worker")["restarts"] == 1

        fixed = asha.wait(mine, "AWAITING_APPROVAL")
        assert fixed["field_sources"]["service_periods"] == "SERVICE_LETTER"
        (activation,) = [a for a in asha.get("/approvals") if a["action"] == "ACTIVATE_SKILL"]
        asha.approve(activation)
        asha.approve(fixed["approval"])
        assert decide(asha.wait(mine, "FILED")) == "ACCEPTED"
        assert asha.wait(mine, "DONE")["receipt"]["decision"]["outcome"] == "ACCEPTED"
        wait_for(lambda: asha.get("/skills")[0]["status"] == "supported")
        skill_id = asha.get("/skills")[0]["skill"]["skill_id"]
        asha.approve(asha.post(f"/skills/{skill_id}/publish"))

        ravi.post("/peers/request-skill", {"peer": "asha", "task": "PF_WITHDRAWAL"})
        wait_for(lambda: ravi.get("/skills"))
        assert ravi.get("/skills")[0]["status"] == "candidate"
        his = ravi.start_case("Withdraw my PF")
        (warning,) = ravi.wait(his, "AWAITING_APPROVAL")["warnings"]
        assert warning["result"] == "FAIL"
        ravi.post(f"/cases/{his}/moves", {"move": TAKE_DATES})
        case = ravi.wait(his, "AWAITING_APPROVAL")
        assert case["warnings"] == []
        ravi.approve(case["approval"])
        assert decide(ravi.wait(his, "FILED")) == "ACCEPTED"
        ravi.wait(his, "DONE")

        # Two by Asha, one of them past a killed worker, and one by Ravi.
        assert desk.get("/lab/counts").raise_for_status().json()["FILE"] == 3
