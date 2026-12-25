"""Claude Code and a bot with many connection tools: definitions are loaded when needed."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from engine_support import MCP_LAUNCH
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from tests.connect.standin import Standin
from tests.connect.support import Call, Caller, Team
from theworker_harness import mcp_server
from theworker_harness.core import chat
from theworker_harness.engines import claude
from theworker_harness.home import Home
from theworker_harness.types import Finished, RunRequest, ToolStarted

_STANDIN_TOOLS = 5  # what the stand-in has besides the extra ones


@pytest.fixture
def service() -> Iterator[Standin]:
    server = Standin().start()
    yield server
    server.stop(wait=False)


@pytest.fixture
def team(home: Home, workspace: Path, service: Standin) -> Team:
    return Team(home, workspace, service)


async def during_a_run(team: Team, act: Any) -> None:
    """Calls `act(request)` while a run of the bot is stored as running."""

    def inside(_: Call, request: RunRequest) -> None:
        act(request)

    engine = Caller(team.home, inside)
    await team.say(engine, "ann", team.chat("ann"))
    assert engine.requests, "no run started"


def argv(home: Home, request: RunRequest, folder: Path, access: str, **env: str) -> list[str]:
    changed = RunRequest(
        run_id=request.run_id,
        prompt="p",
        cwd=request.cwd,
        access=access,  # type: ignore[arg-type]
        tool_env=env,
    )
    return claude.ClaudeEngine(home)._argv(changed, folder)


def value(found: list[str], flag: str) -> str:
    return found[found.index(flag) + 1]


@pytest.mark.parametrize("access", ["read_only", "workspace_write"])
async def test_few_connection_tools_give_the_same_command_as_none(
    team: Team, service: Standin, tmp_path: Path, access: str
) -> None:
    service.knobs.extra_tools = claude._MANY_TOOLS - _STANDIN_TOOLS - 1
    await team.connect()
    found: list[list[str]] = []
    await during_a_run(
        team, lambda r: found.append(argv(team.home, r, tmp_path, access, TOKEN="t"))
    )
    (line,) = found
    tools = "Read,Grep,Glob" + (",Edit,Write" if access == "workspace_write" else "")
    assert value(line, "--tools") == tools
    assert "ToolSearch" not in " ".join(line)


@pytest.mark.parametrize("access", ["read_only", "workspace_write"])
async def test_many_connection_tools_add_tool_search_and_nothing_else(
    team: Team, service: Standin, tmp_path: Path, access: str
) -> None:
    service.knobs.extra_tools = 30
    await team.connect()
    found: list[list[str]] = []
    await during_a_run(
        team, lambda r: found.append(argv(team.home, r, tmp_path, access, TOKEN="t"))
    )
    (line,) = found
    before = ["Read", "Grep", "Glob"] + (["Edit", "Write"] if access == "workspace_write" else [])
    assert value(line, "--tools").split(",") == [*before, "ToolSearch"]
    allowed = line[line.index("--allowedTools") + 1 : line.index("--mcp-config")]
    assert allowed == ["mcp__worker", *before[3:], "ToolSearch"]
    for kept in ("--strict-mcp-config", "--restricted"):
        assert kept in line
    assert value(line, "--permission-mode") == "dontAsk"


async def test_tools_that_are_off_do_not_count(
    team: Team, service: Standin, tmp_path: Path
) -> None:
    service.knobs.extra_tools = claude._MANY_TOOLS - _STANDIN_TOOLS
    await team.connect()
    team.allow("more_0", "off")
    found: list[list[str]] = []
    await during_a_run(
        team, lambda r: found.append(argv(team.home, r, tmp_path, "read_only", TOKEN="t"))
    )
    assert value(found[0], "--tools") == "Read,Grep,Glob"


async def test_HE05_offline_own_tools_are_marked_to_load_at_the_start_and_off_stays_off(
    team: Team, service: Standin
) -> None:
    service.knobs.extra_tools = 12
    await team.connect()
    team.allow("more_3", "off")
    listed: dict[str, Any] = {}

    def look(request: RunRequest) -> None:
        env = mcp_server.tool_env(
            team.home, request.run_id, workspace=request.cwd, access="read_only"
        )
        server = StdioServerParameters(command=MCP_LAUNCH[0], args=list(MCP_LAUNCH[1:]), env=env)

        async def ask() -> None:
            async with (
                stdio_client(server) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                listed.update({t.name: t.meta for t in (await session.list_tools()).tools})

        asyncio.run(ask())

    await during_a_run(team, look)
    connected = {n for n in listed if n.startswith("notes__")}
    assert len(connected) == 12 + _STANDIN_TOOLS - 1
    assert "notes__more_3" not in listed
    assert all(listed[n] is None for n in connected)
    own = set(listed) - connected
    assert "find" in own
    assert all(listed[n] == {"anthropic/alwaysLoad": True} for n in own)


@pytest.mark.live
async def test_live_claude_finds_a_hidden_tool_and_the_first_request_is_smaller(
    team: Team, service: Standin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three short Claude Code runs on the smallest model. It uses the owner's quota."""
    service.knobs.extra_tools = 30
    await team.connect()
    await team.sign_in("ann", "ada")
    team.allow("more_17")
    engine = claude.ClaudeEngine(team.home, model="haiku")

    async def say(text: str) -> list[Any]:
        talk = chat.create_chat(team.home, "ann", team.workspace, engine="claude", bot_id=team.bot)
        return [e async for e in chat.send(team.home, {"claude": engine}, "ann", talk, text)]

    def input_tokens(events: list[Any]) -> int:
        (end,) = [e for e in events if isinstance(e, Finished)]
        assert end.status == "ok", end.error
        return end.usage.input_tokens

    deferred = input_tokens(await say("Reply with the word OK and use no tool."))
    monkeypatch.setattr(claude, "_MANY_TOOLS", 10_000)
    all_at_once = input_tokens(await say("Reply with the word OK and use no tool."))
    monkeypatch.undo()
    assert deferred < all_at_once

    events = await say("Call the tool notes__more_17 of the service notes once, then say done.")
    names = [e.name for e in events if isinstance(e, ToolStarted)]
    assert "ToolSearch" in names
    assert names.count("mcp__worker__notes__more_17") == 1
    calls = team.home.db.read().execute("SELECT tool, status FROM calls").fetchall()
    assert [(c["tool"], c["status"]) for c in calls] == [("more_17", "ok")]
