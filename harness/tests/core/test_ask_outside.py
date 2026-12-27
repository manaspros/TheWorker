"""Questions about the person's own Claude Code and Codex sessions. All of them are made up."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from core_support import make
from mcp import Client
from session_support import AGENT_ID, CLAUDE_ID, CODEX_ID, Claude, Codex, repository

from theworker_harness import ask_server
from theworker_harness.context.messages import Message
from theworker_harness.core import answering, asks, outside
from theworker_harness.core.asking import Asker
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Price, Scripted
from theworker_harness.sessions.places import Sessions
from theworker_harness.types import Engine, ToolSpec

pytest_plugins = ("core_fixtures",)

BECAUSE = "I chose port 4117, because 4000 is taken by the printer."


@pytest.fixture
def there(tmp_path: Path) -> Sessions:
    return Sessions(tmp_path / "claude", tmp_path / "codex")


def talk(there: Sessions, cwd: Path, *calls: str, session: str = CLAUDE_ID) -> Path:
    made = Claude(cwd, session)
    made.person("Move the server.")
    for name in calls:
        made.calls(name, {})
    made.says(BECAUSE)
    return made.write(there.claude)


def sub(there: Sessions, cwd: Path) -> Path:
    made = Claude(cwd, agent=AGENT_ID)
    made.person("Find the printer.")
    made.says(BECAUSE)
    made.meta(there.claude, "find the printer")
    return made.write(there.claude)


def codex(there: Sessions, cwd: Path) -> Path:
    made = Codex(cwd)
    made.person("Move the server.")
    made.says(BECAUSE)
    return made.write(there.codex)


def person(folder: Path) -> Asker:
    return Asker("local", "person", folder=folder)


def agent(folder: Path, provider: str = "anthropic", session: str | None = None) -> Asker:
    return Asker("local", "agent", provider=provider, outside=True, folder=folder, session=session)


def honest(_system: str, messages: Sequence[Message], _tools: Sequence[ToolSpec]) -> str:
    line = next(x for x in messages[0].text.splitlines() if "because" in x and x[0] == "[")
    head = re.match(r"\[step (\d+), \w+\] (.*)", line)
    assert head
    return json.dumps(
        {
            "status": "answered",
            "answer": "The printer.",
            "quotes": [{"step": int(head[1]), "text": head[2]}],
        }
    )


def reader(home: Home, *steps: Any) -> tuple[Scripted, answering.Engines]:
    model = Scripted(steps or [honest] * 9, name="small", price=Price(0.1, 0.01, 0.4))
    engines: dict[str, Engine] = {"native": NativeEngine(home, model)}
    return model, lambda: engines


async def ask(home: Home, asker: Asker, there: Sessions, wanted: str, engines: Any) -> str:
    other = outside.open_session(home, asker, there, wanted)
    pays = answering.purse_of(asker, other)
    return await answering.ask_now(home, asker, other, "Why that port?", engines, pays)


@pytest.mark.parametrize("kind", ["claude", "subagent", "codex"])
async def test_HF17_a_planted_fact_is_found_in_a_session_outside(
    home: Home, workspace: Path, there: Sessions, kind: str
) -> None:
    talk(there, workspace)
    paths = [sub(there, workspace), codex(there, workspace)]
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    key, provider = {
        "claude": (f"claude:{CLAUDE_ID}", "anthropic"),
        "subagent": (f"claude:{CLAUDE_ID}/{AGENT_ID}", "anthropic"),
        "codex": (f"codex:{CODEX_ID}", "openai"),
    }[kind]
    model, engines = reader(home)
    for who in (person(workspace), agent(workspace, provider)):
        # Nothing is spent before the person has set an amount.
        asks.set_outside(home, "local", 0)
        said = await ask(home, who, there, key, engines)
        assert "No money is set" in said
        assert BECAUSE in said  # how it stands is free
        asks.set_outside(home, "local", 1_000_000)
        asks.allow(home, "local", provider, "native small", False)
        assert "not allowed that" in await ask(home, who, there, key, engines)
        asks.allow(home, "local", provider, "native small", True)
        said = await ask(home, who, there, key, engines)
        assert "The printer." in said
        assert f'it said: "{BECAUSE}"' in said
    assert len(model.requests) == 2
    rows = home.db.read().execute("SELECT DISTINCT about, about_task, outside FROM asks").fetchall()
    assert [tuple(r) for r in rows] == [(key, None, 1)]
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    assert asks.outside_left(home.db.read()) < 1_000_000


async def test_an_agent_gets_the_state_only_of_one_that_used_a_service(
    home: Home, workspace: Path, there: Sessions
) -> None:
    talk(there, workspace, "mcp__mail__read")
    sub(there, workspace)  # what the main one saw, it may have been told
    asks.set_outside(home, "local", 1_000_000)
    asks.allow(home, "local", "anthropic", "native small", True)
    model, engines = reader(home)
    for key in (f"claude:{CLAUDE_ID}", f"claude:{CLAUDE_ID}/{AGENT_ID}"):
        said = await ask(home, agent(workspace), there, key, engines)
        assert "stays there" in said
        assert "4117" not in said
        assert "Move the server" not in said
        assert "find the printer" not in said.lower()
    assert "find the printer" not in outside.listing(home, agent(workspace), there)
    assert model.requests == []
    assert "The printer." in await ask(
        home, person(workspace), there, f"claude:{CLAUDE_ID}", engines
    )


def test_the_name_of_what_is_withheld_is_not_told_by_finding_it(
    home: Home, workspace: Path, there: Sessions
) -> None:
    talk(there, workspace, "mcp__mail__read")
    sub(there, workspace)
    made = Claude(workspace)
    made.live(there.claude, "tell the bank")
    main = f"claude:{CLAUDE_ID}"
    assert outside.open_session(home, person(workspace), there, "tell the bank").about == main
    said = []
    for wanted in ("tell the bank", "tell the bench", f"{main}/find the printer", f"{main}/x"):
        with pytest.raises(NotFound) as error:
            outside.open_session(home, agent(workspace), there, wanted)
        said.append(str(error.value))
    assert len({*said}) == 1
    assert outside.open_session(home, agent(workspace), there, main[:15]).withheld


def test_a_key_in_a_name_is_hidden(home: Home, workspace: Path, there: Sessions) -> None:
    key = "sk-ant-" + "a1B2" * 12
    talk(there, workspace)
    Claude(workspace).live(there.claude, f"use {key}")
    for asker in (person(workspace), agent(workspace)):
        said = outside.listing(home, asker, there)
        assert CLAUDE_ID in said
        assert "use " in said
        other = outside.open_session(home, asker, there, CLAUDE_ID)
        assert key not in said + other.stands(True) + other.title


def test_an_agent_knows_only_its_own_place_and_its_own_agents(
    home: Home, tmp_path: Path, there: Sessions
) -> None:
    mine, other = repository(tmp_path / "mine"), repository(tmp_path / "other")
    talk(there, other)
    sub(there, other)
    main, below = f"claude:{CLAUDE_ID}", f"claude:{CLAUDE_ID}/{AGENT_ID}"
    said = []
    for wanted in (main, below, "claude:99999999-2222-4333-8444-555555555555", "x"):
        with pytest.raises(NotFound) as error:
            outside.open_session(home, agent(mine), there, wanted)
        said.append(str(error.value))
    assert len({*said}) == 1  # it cannot tell what is there from what is not
    assert "no session" in outside.listing(home, agent(mine), there)
    # The person may name any by its whole id. An agent may ask those that it started.
    assert outside.open_session(home, person(mine), there, main).record.lines
    own = agent(mine, session=CLAUDE_ID)
    assert below in outside.listing(home, own, there)
    for wanted in (below, "find the printer"):
        assert outside.open_session(home, own, there, wanted).about == below
    with pytest.raises(NotFound):
        outside.open_session(home, own, there, main)


def test_a_session_of_our_own_runs_is_asked_as_a_task(
    home: Home, workspace: Path, there: Sessions
) -> None:
    talk(there, workspace)
    task_id = make(home, workspace)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, fence, engine, status, engine_session, started_at)"
            " VALUES ('r', ?, 1, 'claude', 'ok', ?, '2027-01-01T00:00:00Z')",
            (task_id, CLAUDE_ID),
        )
    assert CLAUDE_ID not in outside.listing(home, person(workspace), there)
    with pytest.raises(NotFound):
        outside.open_session(home, person(workspace), there, CLAUDE_ID)


def test_a_form_that_is_not_known_is_said(home: Home, workspace: Path, there: Sessions) -> None:
    path = codex(there, workspace)
    old = {"timestamp": "x", "type": "event_msg", "payload": {"type": "user_message"}}
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(old) + "\n")
    with pytest.raises(Refused, match="cannot read this version of Codex"):
        outside.open_session(home, person(workspace), there, CODEX_ID)
    with pytest.raises(NotFound):
        outside.open_session(home, agent(workspace, "openai"), there, CODEX_ID)


# --- The server -----------------------------------------------------------------------------------


async def test_the_server_has_one_tool_and_asks_as_an_agent(
    home: Home, workspace: Path, there: Sessions, tmp_path: Path
) -> None:
    talk(there, workspace)
    near, far = make(home, workspace), make(home, repository(tmp_path / "other"))
    asks.set_outside(home, "local", 1_000_000)
    asks.allow(home, "local", "anthropic", "native small", True)
    model, engines = reader(home)
    before = [x for x in home.db.read().iterdump() if 'INTO "asks"' not in x]
    server = ask_server.build(home, agent(workspace), there, engines)

    async with Client(server) as client:

        async def call(name: str = "ask", **given: Any) -> tuple[str, bool]:
            result = await client.call_tool(name, given)
            return str(result.content[0].text), bool(result.is_error)  # type: ignore[union-attr]

        (tool,) = (await client.list_tools()).tools
        assert tool.name == "ask"
        said, failed = await call()
        assert not failed
        assert near in said
        assert far not in said
        assert f"claude:{CLAUDE_ID}" in said
        assert "Do the thing" in (await call(agent=near))[0]
        assert await call(agent=far) == await call(agent="nobody")
        assert BECAUSE in (await call(agent=CLAUDE_ID))[0]
        said, _ = await call(agent=CLAUDE_ID, question="Why that port?")
        assert "The printer." in said
        for wrong in ({"question": "Why?"}, {"agent": near, "tell": "x"}, {"agent": 3}):
            assert (await call(**wrong))[1]
        assert (await call("run_command", command="x"))[1]
    assert len(model.requests) == 1
    assert [x for x in home.db.read().iterdump() if 'INTO "asks"' not in x] == before
    asked = home.db.read().execute("SELECT asked_by, outside FROM asks").fetchall()
    assert {tuple(r) for r in asked} == {("agent", 1)}


async def test_the_server_believes_the_name_of_the_program(
    home: Home, workspace: Path, there: Sessions
) -> None:
    from mcp_types import Implementation

    talk(there, workspace)
    server = ask_server.build(home, replace(agent(workspace), provider="x"), there)
    for name, seen in (("claude-code", True), ("codex-mcp-client", False), ("other", False)):
        info = Implementation(name=name, version="1")
        async with Client(server, client_info=info) as client:
            result = await client.call_tool("ask", {"agent": CLAUDE_ID})
            assert (BECAUSE in str(result.content[0])) == seen
