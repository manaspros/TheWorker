from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from theworker.agent.brain_sarvam import SarvamBrain
from theworker.common import db
from theworker.contracts import (
    CheckResult,
    Desk,
    DocKind,
    FieldName,
    MaxGapDays,
    Move,
    SkillBody,
    SkillStatus,
    TakeFieldFromDoc,
    Task,
)
from theworker.sarvam.errors import BadInput
from theworker.sarvam.managed_agents import ManagedAgents, Mirror
from theworker.sarvam.prepare import prepare_case
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.tools import CASE_TOOLS, CheckOutcome, Effect, PaperOnFile

from .conftest import RID, Fake, chat, rows

OWNER = "agent-abcdefgh"
GAP = MaxGapDays(op="MAX_GAP_DAYS", field=FieldName.SERVICE_PERIODS, max_days=60)
FIX = TakeFieldFromDoc(
    move="TAKE_FIELD_FROM_DOC", field=FieldName.SERVICE_PERIODS, doc=DocKind.SERVICE_LETTER
)
SKILL = SkillBody(
    skill_id="sk_abcdefghijklmnop",
    version=2,
    task=Task.PF_WITHDRAWAL,
    desk=Desk.SIM_PF_OFFICE,
    edition="2026-A",
    checks=[GAP],
    on_fail=[FIX],
    expires_on=date(2027, 6, 1),
)
TODAY = date(2026, 12, 25)


class Desk1:
    """One invented case: the service letter closes the gap."""

    task = Task.PF_WITHDRAWAL

    def __init__(self) -> None:
        self.fixed = False

    def papers(self) -> list[PaperOnFile]:
        return [PaperOnFile(kind=DocKind.SERVICE_LETTER, supplies=[FieldName.SERVICE_PERIODS])]

    def run_checks(self) -> list[CheckOutcome]:
        result = CheckResult.PASS if self.fixed else CheckResult.FAIL
        return [CheckOutcome(check=GAP, result=result)]

    def propose(self, move: Move) -> bool:
        self.fixed = self.fixed or move == FIX
        return move == FIX


class Remote:
    """The Managed Agents host, as far as we use it."""

    def __init__(self, fake: Fake, script: list[Any] | None = None) -> None:
        self.agents: dict[str, str] = {}
        self.skills: dict[str, str] = {}
        self.shared: set[str] = set()
        self.draft: set[str] = set()
        self.live: set[str] = set()
        self.script = script or []
        self.results: list[Any] = []
        self.log: list[str] = []
        self.broken: str | None = None
        self._n = 0
        fake.handler = self

    def _reply(self, status: int, body: Any = None) -> httpx.Response:
        headers = {"x-kong-request-id": "a" * 32}
        return httpx.Response(status, json=body, headers=headers) if body is not None else (
            httpx.Response(status, headers=headers)
        )  # fmt: skip

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.log.append(f"{method} {path}")
        if self.broken and self.broken in path and method != "GET":
            return self._reply(500, {"error": {"code": "CHAT_INTERNAL", "message": "x"}})
        body = json.loads(request.content) if request.content else {}
        parts = path.strip("/").split("/")
        self._n += 1
        new = f"id{self._n}"
        match method, parts:
            case "GET", ["v2", ("agents" | "skills") as kind]:
                held = self.agents if kind == "agents" else self.skills
                data = [{"id": i, "name": n} for i, n in held.items()]
                return self._reply(200, {"data": data, "hasMore": False})
            case "POST", ["v2", "agents"]:
                self.agents[new] = body["name"]
                self.settings = body["settings"]
                return self._reply(201, {"id": new})
            case "POST", ["v2", "skills"]:
                self.skills[new] = body["name"]
                self.skill_body = body["body"]
                return self._reply(201, {"id": new})
            case "POST", ["v2", "agents", _, "versions"]:
                return self._reply(201, {"version": 1})
            case "POST", ["v2", "agents", _, "deploy"]:
                self.live = set(self.draft)
                return self._reply(200, {"versionState": "live"})
            case "POST", ["v2", "skills", skill, "publish"]:
                assert body == {"targetScope": "workspace"}  # without it, one step more each time
                self.shared.add(skill)
                return self._reply(200, {"id": skill, "scope": "workspace"})
            case "POST", ["v1", "agents", _, "skills", skill]:
                if skill not in self.shared:
                    return self._reply(409, {"error": {"code": "CHAT_CONFLICT"}})
                self.draft.add(skill)
                return self._reply(204)
            case "DELETE", ["v1", "agents", _, "skills", skill]:
                if skill not in self.draft:
                    return self._reply(404, {"error": {"code": "CHAT_NOT_FOUND"}})
                self.draft.discard(skill)
                return self._reply(204)
            case "DELETE", ["v2", "skills", skill]:
                del self.skills[skill]
                return self._reply(204)
            case "DELETE", ["v2", "agents", agent]:
                del self.agents[agent]
                self.draft.clear()
                self.live.clear()
                return self._reply(204)
            case "POST", ["v1", "conversations"]:
                return self._reply(201, {"id": "c1"})
            case "POST", ["v1", "responses"]:
                return self._reply(202, {"responseId": "r1"})
            case "GET", ["v1", "conversations", "c1", "responses", _, "status"]:
                return self._reply(200, self.script.pop(0))
            case "POST", ["v1", "conversations", "c1", "tool-results"]:
                self.results.append(json.loads(body["results"][0]["output"]))
                return self._reply(202, {})
            case "GET", ["v1", "conversations", "c1", "responses", _]:
                text = {"role": "assistant", "parts": [{"type": "text", "text": "Ready."}]}
                usage = {"inputTokens": 30000, "cachedInputTokens": 10000, "outputTokens": 200}
                return self._reply(200, {"output": [text], "usage": usage})
            case ("POST", [*_, "stop"]) | ("DELETE", ["v1", "conversations", "c1"]):
                return self._reply(204)
        raise AssertionError(f"unexpected {method} {path}")


def wants(name: str, **arguments: Any) -> dict[str, Any]:
    call = {"type": "function_call", "requestId": f"cb-{name}", "toolCallId": "call-1"}
    return {
        "status": "requires_action",
        "requiredActions": [{**call, "name": name, "arguments": arguments}],
    }


FIX_IT = wants(
    "propose_move", move="TAKE_FIELD_FROM_DOC", field="service_periods", doc="SERVICE_LETTER"
)


def managed(fake: Fake, **options: Any) -> ManagedAgents:
    return ManagedAgents(fake.transport, OWNER, **options)


# --- tools ---------------------------------------------------------------------------------------


def test_i1_every_tool_reads_or_drafts() -> None:
    assert {(t.name, t.effect) for t in CASE_TOOLS} == {
        ("list_papers", Effect.READ),
        ("run_checks", Effect.READ),
        ("propose_move", Effect.DRAFT),
    }
    assert {e.value for e in Effect} == {"READ", "DRAFT"}


# --- one turn ------------------------------------------------------------------------------------


def test_a_managed_turn_runs_our_tools_and_settles_the_real_cost(fake: Fake, pool: db.Pool) -> None:
    remote = Remote(
        fake, [{"status": "in_progress"}, wants("run_checks"), FIX_IT, {"status": "completed"}]
    )
    desk = Desk1()
    done = prepare_case(desk, fake.sarvam.chat, managed(fake))
    assert (done.by, done.moves, done.ended) == ("managed", (FIX,), "DONE")
    assert desk.fixed
    assert remote.results[1]["checks"][0]["result"] == "PASS"
    assert not any(remote.settings["builtin_tools"].values())
    assert remote.log[-1] == "DELETE /v1/conversations/c1"  # Sarvam keeps it otherwise
    [row] = rows(pool)
    assert (row["product"], row["status"], row["request_id"]) == (
        "managed_agents",
        "SETTLED",
        "a" * 32,
    )
    assert row["cost_inr"] == Decimal("0.2075")


def test_a_turn_that_takes_too_long_is_stopped(fake: Fake) -> None:
    remote = Remote(fake, [{"status": "in_progress"}] * 5)
    times = iter([0.0, 1.0, 91.0])
    done = prepare_case(Desk1(), fake.sarvam.chat, managed(fake, clock=lambda: next(times, 99.0)))
    assert done.ended == "TIME_CAP"
    assert "POST /v1/conversations/c1/stop" in remote.log


def test_the_direct_loop_takes_over_when_managed_agents_fails(fake: Fake) -> None:
    remote = Remote(fake)
    remote.broken = "/v1/responses"
    turns = iter(
        [
            _call("propose_move", FIX_IT["requiredActions"][0]["arguments"]),
            chat("Ready."),
        ]
    )

    def both(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.sarvam.ai":
            return next(turns)
        return remote(request)

    fake.handler = both
    done = prepare_case(Desk1(), fake.sarvam.chat, managed(fake))
    assert (done.by, done.moves, done.fallback) == ("direct", (FIX,), "CHAT_INTERNAL")


def _call(name: str, arguments: Any) -> httpx.Response:
    function = {"name": name, "arguments": json.dumps(arguments)}
    calls = [{"id": "call-1", "type": "function", "function": function}]
    return chat(None, finish="tool_calls", calls=calls)


def test_managed_agents_is_off_unless_asked_for(
    fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TW_MANAGED_AGENTS", raising=False)
    assert SarvamSettings(_env_file=None).tw_managed_agents is False  # type: ignore[call-arg]
    fake.replies = [chat("Nothing to do.")]
    brain = SarvamBrain(fake.sarvam, managed=managed(fake))
    assert brain.prepare(Desk1()).by == "direct"
    assert {r.url.host for r in fake.requests} == {"api.sarvam.ai"}


# --- mirrors -------------------------------------------------------------------------------------


def test_a_supported_skill_is_mirrored_and_a_dead_one_leaves_the_live_version(fake: Fake) -> None:
    remote = Remote(fake)
    agents = managed(fake)
    assert agents.mirror_skill(SKILL, SkillStatus.SUPPORTED, TODAY) is Mirror.MIRRORED
    assert list(remote.skills.values()) == [f"tw-{OWNER}-abcdefghijklmnop-v2"]
    assert remote.live == set(remote.skills)
    assert '"max_days": 60' in remote.skill_body
    assert agents.unmirror_skill(SKILL.skill_id) is Mirror.ABSENT
    assert (remote.skills, remote.live) == ({}, set())
    # Detached and made live before it is deleted.
    deploys = [i for i, line in enumerate(remote.log) if line.endswith("/deploy")]
    deleted = next(i for i, s in enumerate(remote.log) if s.startswith("DELETE /v2/skills/"))
    assert deploys[-1] < deleted


@pytest.mark.parametrize("status", [s for s in SkillStatus if s is not SkillStatus.SUPPORTED])
def test_any_other_status_removes_the_mirror(fake: Fake, status: SkillStatus) -> None:
    remote = Remote(fake)
    agents = managed(fake)
    agents.mirror_skill(SKILL, SkillStatus.SUPPORTED, TODAY)
    assert agents.mirror_skill(SKILL, status, TODAY) is Mirror.ABSENT
    assert (remote.skills, remote.live) == ({}, set())


def test_e08_a_skill_past_its_date_is_not_mirrored(fake: Fake) -> None:
    remote = Remote(fake)
    late = date(2027, 6, 2)
    assert managed(fake).mirror_skill(SKILL, SkillStatus.SUPPORTED, late) is Mirror.ABSENT
    assert remote.skills == {}


def test_a_failed_removal_is_reported_and_can_be_repeated(fake: Fake) -> None:
    remote = Remote(fake)
    agents = managed(fake)
    agents.mirror_skill(SKILL, SkillStatus.SUPPORTED, TODAY)
    remote.broken = "/deploy"
    assert agents.unmirror_skill(SKILL.skill_id) is Mirror.FAILED
    remote.broken = None
    assert agents.unmirror_skill(SKILL.skill_id) is Mirror.ABSENT
    assert (remote.skills, remote.live) == ({}, set())


def test_a_half_made_copy_does_not_block_a_new_agent(fake: Fake) -> None:
    remote = Remote(fake)
    remote.skills["left"] = f"tw-{OWNER}-abcdefghijklmnop-v1"
    agents = managed(fake)
    assert agents.mirror_skill(SKILL, SkillStatus.SUPPORTED, TODAY) is Mirror.MIRRORED
    assert "left" not in remote.skills


def test_one_agent_never_touches_the_copies_of_another(fake: Fake) -> None:
    remote = Remote(fake)
    managed(fake).mirror_skill(SKILL, SkillStatus.SUPPORTED, TODAY)
    other = ManagedAgents(fake.transport, "agent-ponmlkji")
    assert other.unmirror_skill(SKILL.skill_id) is Mirror.ABSENT
    assert len(remote.skills) == 1


def test_f01_the_owner_is_a_public_handle(fake: Fake) -> None:
    with pytest.raises(BadInput):
        ManagedAgents(fake.transport, "asha")
    assert RID not in OWNER
