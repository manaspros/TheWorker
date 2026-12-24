"""Managed Agents: Sarvam runs the loop, our functions run here.

Docs: managed-agents/features/{agents-and-models,function-tools,skills,send-messages}

Nothing is remembered on our side. The remote agent and the remote copies of skills are found by
their names, so a restart in the middle of a change leaves nothing that the next call cannot find.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from theworker.contracts import SkillBody, SkillStatus
from theworker.sarvam import prices
from theworker.sarvam.chat import MODEL, LoopReply
from theworker.sarvam.errors import BadInput, BadReply, Rejected, SarvamError
from theworker.sarvam.tools import CASE_TOOLS, Tool, by_name, run_tool
from theworker.sarvam.transport import MANAGED, Bill, Json, Reply, Transport

INSTRUCTIONS = (
    "You prepare a draft filing for a person. Call run_checks first. For each FAIL, call "
    "list_papers and then propose_move with a move that can make the check pass. Prefer "
    "TAKE_FIELD_FROM_DOC when a paper supplies the field. Use ASK_USER when no paper can help. "
    "Stop when no check says FAIL, or when nothing more can be done. You cannot approve, send or "
    "file anything. End with one short sentence."
)
MAX_STEPS = 6
MAX_OUTPUT = 300
_OWNER = re.compile(r"agent-[a-p]{8}")


class Mirror(StrEnum):
    MIRRORED = "MIRRORED"
    ABSENT = "ABSENT"  # no copy there, as it should be
    FAILED = "FAILED"  # the remote state is not known: call again later


class ManagedAgents:
    def __init__(
        self,
        transport: Transport,
        owner: str,
        *,
        seconds: float = 90,
        token_cap: int = 60_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`owner` is the agent's public handle, so two agents never touch each other's copies."""
        if not _OWNER.fullmatch(owner):
            raise BadInput("OWNER_HANDLE")
        self._transport = transport
        self._seconds = seconds
        self._token_cap = token_cap
        self._clock = clock
        self._prefix = f"tw-{owner}-"
        self._settings: Json = {
            "version": 1,
            "model": MODEL,
            "reasoning": "none",
            "max_output_tokens": MAX_OUTPUT,
            "limits": {
                "max_turns": MAX_STEPS,
                "max_tool_calls_per_turn": MAX_STEPS,
                "max_tokens_per_turn": token_cap,
            },
            # Every built-in tool is on unless it is named here.
            "builtin_tools": dict.fromkeys(
                (
                    *("web_search", "clarify", "sandbox", "code_mode"),
                    *("todo", "schedules", "subagents"),
                ),
                False,
            ),
            "functions": [t.declaration() for t in CASE_TOOLS],
            "function_timeout_seconds": 60,
        }
        shape = json.dumps([INSTRUCTIONS, self._settings], sort_keys=True).encode()
        self._agent_name = f"{self._prefix}prep-{hashlib.sha256(shape).hexdigest()[:8]}"

    # --- one turn --------------------------------------------------------------------------

    def run(self, message: str, tools: Sequence[Tool], *, purpose: str) -> LoopReply:
        known = by_name(tools)
        if set(known) != {t.name for t in CASE_TOOLS}:
            raise BadInput("TOOLS_NOT_DECLARED")
        agent = self._find_agent() or self._create_agent()
        started = self._post("/v1/conversations", {"agentId": agent, "title": "case"})
        conversation = f"/v1/conversations/{_text(started, 'id')}"
        try:
            return self._turn(agent, conversation, message, known, purpose)
        finally:
            # Otherwise Sarvam keeps it until the owner of the account sets a period.
            with contextlib.suppress(SarvamError):
                self._call("DELETE", conversation)

    def _turn(
        self, agent: str, conversation: str, message: str, known: dict[str, Tool], purpose: str
    ) -> LoopReply:
        stop_at = self._clock() + self._seconds
        price = prices.CHAT[MODEL]
        # The cap is checked between model calls, so the last call can go past it.
        most = price.cost(2 * self._token_cap, MAX_STEPS * MAX_OUTPUT)
        sent = self._transport.paid(
            Bill("managed_agents", MODEL, purpose, most, None),
            "POST",
            f"{MANAGED}/v1/responses",
            json={
                "id": conversation.rsplit("/", 1)[1],
                "agentId": agent,
                "stream": False,
                "message": {
                    "id": str(uuid.uuid4()),
                    "role": "user",
                    "parts": [{"type": "text", "text": message}],
                },
            },
        )
        usage: Json | None = None
        used: list[str] = []
        try:
            turn = _text(sent, "responseId")
            status = "in_progress"
            while status in ("in_progress", "requires_action"):
                if self._clock() >= stop_at:
                    with contextlib.suppress(SarvamError):
                        self._call("POST", f"{conversation}/stop")
                    break
                body = self._call("GET", f"{conversation}/responses/{turn}/status").body
                status = str(body.get("status"))
                if status == "requires_action":
                    turn = self._answer(conversation, body, known, used) or turn
                elif status == "in_progress":
                    self._transport.sleep(1.0)
            final = self._call("GET", f"{conversation}/responses/{turn}").body
            usage = final.get("usage")
        finally:
            tokens = self._settle(sent, usage)
        ended = {
            "completed": "DONE",
            "in_progress": "TIME_CAP",
            "requires_action": "TIME_CAP",
        }.get(status)
        if ended is None:
            raise BadReply("TURN_" + ("FAILED" if status == "failed" else "STOPPED"))
        ids = (sent.request_id,) if sent.request_id else ()
        return LoopReply(_last_text(final), tuple(used), tokens, ended, ids)

    def _answer(
        self, conversation: str, body: Json, known: dict[str, Tool], used: list[str]
    ) -> str | None:
        """Run every call of the request and send all the results together."""
        try:
            calls = [
                (str(a["requestId"]), str(a["toolCallId"]), str(a["name"]), a["arguments"])
                for a in body["requiredActions"]
                if a["type"] == "function_call"
            ]
        except (KeyError, TypeError):
            calls = []
        if not calls or len({c[0] for c in calls}) != 1:
            raise BadReply("BAD_TOOL_CALL")
        results = []
        for _, call_id, name, arguments in calls:
            output, worked = run_tool(known, name, arguments)
            used.append(name if name in known else "UNKNOWN_TOOL")
            results.append({"toolCallId": call_id, "output": output, "isError": not worked})
        reply = self._call(
            "POST",
            f"{conversation}/tool-results",
            headers={"Idempotency-Key": calls[0][0]},
            json={"requestId": calls[0][0], "stream": False, "results": results},
        )
        following = reply.body.get("responseId")
        return following if isinstance(following, str) else None

    def _settle(self, sent: Reply, usage: Json | None) -> int:
        ledger = self._transport.ledger
        assert sent.entry is not None  # noqa: S101
        try:
            assert usage is not None  # noqa: S101
            fresh, out = int(usage["inputTokens"]), int(usage["outputTokens"])
            cached = int(usage.get("cachedInputTokens") or 0)
        except (AssertionError, KeyError, TypeError, ValueError):
            ledger.unknown(sent.entry, sent.request_id, sent.status)
            return 0
        cost: Decimal = prices.CHAT[MODEL].cost(fresh, out, cached)
        ledger.settle(sent.entry, cost, sent.request_id, sent.status)
        return fresh + out

    # --- copies of supported skills ----------------------------------------------------------

    def mirror_skill(self, skill: SkillBody, status: SkillStatus, on: date) -> Mirror:
        """Copy a supported skill there. With any other status, or past its date, remove it."""
        if status is not SkillStatus.SUPPORTED or on > skill.expires_on:
            return self.unmirror_skill(skill.skill_id)
        name = f"{self._skill_prefix(skill.skill_id)}v{skill.version}"
        try:
            agent = self._find_agent() or self._create_agent()
            self._remove(agent, self._skill_prefix(skill.skill_id))
            made = self._post(
                "/v2/skills",
                {"name": name, "description": _description(skill), "body": _body(skill)},
            )
            copy = _text(made, "id")
            # Deploying gives the agent the scope of the workspace, and it takes no skill with a
            # smaller one (409). A copy holds a public skill's rules, so nothing private widens.
            self._post(f"/v2/skills/{copy}/publish", {"targetScope": "workspace"})
            self._call("POST", f"/v1/agents/{agent}/skills/{copy}")
            self._publish(agent)
        except SarvamError:
            return Mirror.FAILED
        return Mirror.MIRRORED

    def unmirror_skill(self, skill_id: str) -> Mirror:
        """Call it when a skill is suspended, expired or revoked. On FAILED, call it again."""
        try:
            self._remove(self._find_agent(), self._skill_prefix(skill_id))
        except SarvamError:
            return Mirror.FAILED
        return Mirror.ABSENT

    def remove_everything(self) -> None:
        """The remote agent and every copy of a skill. Used by the live script."""
        for agent in self._list("/v2/agents", self._prefix):
            self._call("DELETE", f"/v2/agents/{agent}")
        for skill in self._list("/v2/skills", self._prefix):
            self._call("DELETE", f"/v2/skills/{skill}")

    def _skill_prefix(self, skill_id: str) -> str:
        return f"{self._prefix}{skill_id.removeprefix('sk_')}-"

    def _remove(self, agent: str | None, prefix: str) -> None:
        copies = self._list("/v2/skills", prefix)
        if agent is not None and copies:
            for copy in copies:
                self._detach(agent, copy)
            # The live version keeps its own copy of the files, so detaching is not enough. This
            # runs even if nothing was attached: an earlier try may have stopped before it.
            self._publish(agent)
        for copy in copies:
            self._call("DELETE", f"/v2/skills/{copy}")

    def _detach(self, agent: str, skill: str) -> None:
        try:
            self._call("DELETE", f"/v1/agents/{agent}/skills/{skill}")
        except Rejected as refusal:
            if refusal.status != 404:
                raise

    # --- the remote agent --------------------------------------------------------------------

    def _find_agent(self) -> str | None:
        found = self._list("/v2/agents", self._agent_name)
        return found[0] if found else None

    def _create_agent(self) -> str:
        """The name ends in a hash of the settings, so changed settings make a new agent."""
        for old in self._list("/v2/agents", f"{self._prefix}prep-"):
            self._call("DELETE", f"/v2/agents/{old}")
        made = self._post(
            "/v2/agents",
            {"name": self._agent_name, "instructions": INSTRUCTIONS, "settings": self._settings},
        )
        agent = _text(made, "id")
        # Copies that an earlier agent used. All of them are supported, or they would be gone.
        for skill in self._list("/v2/skills", self._prefix):
            try:
                self._call("POST", f"/v1/agents/{agent}/skills/{skill}")
            except Rejected:
                # Left half made by a run that stopped. The next mirror_skill makes it again.
                self._call("DELETE", f"/v2/skills/{skill}")
        self._publish(agent)
        return agent

    def _publish(self, agent: str) -> None:
        self._post(f"/v2/agents/{agent}/versions", {"note": "theworker"})
        self._post(f"/v2/agents/{agent}/deploy", {})

    def _list(self, path: str, prefix: str) -> list[str]:
        """Ids of what we own whose name starts with `prefix`."""
        found: list[str] = []
        offset = 0
        while True:
            page = self._call("GET", path, params={"q": prefix, "limit": 50, "offset": offset}).body
            data = page.get("data")
            if not isinstance(data, list):
                raise BadReply("NO_LIST")
            found += [str(d["id"]) for d in data if str(d.get("name", "")).startswith(prefix)]
            if not page.get("hasMore") or not data:
                return found
            offset += len(data)

    def _post(self, path: str, body: Json) -> Reply:
        return self._call("POST", path, json=body, headers={"Idempotency-Key": str(uuid.uuid4())})

    def _call(self, method: str, path: str, **request: Any) -> Reply:
        return self._transport.free(method, f"{MANAGED}{path}", **request)


def _text(reply: Reply, key: str) -> str:
    value = reply.body.get(key)
    if not isinstance(value, str):
        raise BadReply("NO_ID", status=reply.status, request_id=reply.request_id)
    return value


def _last_text(final: Json) -> str:
    texts = [
        part.get("text", "")
        for item in final.get("output") or []
        if item.get("role") == "assistant"
        for part in item.get("parts") or []
        if part.get("type") == "text"
    ]
    return str(texts[-1]).strip() if texts else ""


def _description(skill: SkillBody) -> str:
    return f"Checks for {skill.task.value}, form edition {skill.edition}. Use before drafting."


def _body(skill: SkillBody) -> str:
    """Only closed values reach the text, because a skill has no slot for a sentence (I7)."""
    checks = [json.dumps(c.model_dump(mode="json"), sort_keys=True) for c in skill.checks]
    moves = [json.dumps(m.model_dump(mode="json"), sort_keys=True) for m in skill.on_fail]
    return "\n".join(
        [
            f"Task: {skill.task.value}. Edition: {skill.edition}. Until: {skill.expires_on}.",
            "These checks warn. Our own code runs them; call run_checks for the result.",
            *(f"- check {c}" for c in checks),
            "If one says FAIL, these moves helped before:",
            *(f"- move {m}" for m in moves or ["none"]),
        ]
    )
