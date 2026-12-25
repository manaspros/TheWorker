"""`worker mcp` as an engine sees it: a real client, a real server process, a real database."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from engine_support import MCP_LAUNCH, end_run, start_task_run
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from theworker_harness import mcp_server
from theworker_harness.engines.stream import MCP_COMMAND
from theworker_harness.home import Home
from theworker_harness.types import ToolError

CONTROLS = {"propose_next", "ask_person", "request_done", "add_subtask", "cannot_do"}


def _server(env: Mapping[str, str]) -> StdioServerParameters:
    return StdioServerParameters(command=MCP_LAUNCH[0], args=list(MCP_LAUNCH[1:]), env=dict(env))


def _text(result: Any) -> str:
    return str(result.content[0].text)


async def test_HE05_offline_find_and_propose_next_work_over_mcp_until_the_run_ends(
    home: Home, workspace: Path
) -> None:
    (workspace / "notes.txt").write_text("The launch code is BLUEBIRD-7.\n", "utf-8")
    run = start_task_run(home, workspace)
    env = mcp_server.tool_env(home, run, workspace=workspace, access="read_only")
    async with stdio_client(_server(env)) as (read, write), ClientSession(read, write) as session:
        started = await session.initialize()
        assert "find" in (started.instructions or "")
        names = {tool.name for tool in (await session.list_tools()).tools}
        assert {"find", "propose_next", *CONTROLS} <= names

        found = await session.call_tool("find", {"question": "What is the launch code?"})
        assert not found.is_error, _text(found)
        assert "BLUEBIRD-7" in _text(found)

        answer = await session.call_tool("propose_next", {"in_minutes": 30, "reason": "later"})
        assert not answer.is_error, _text(answer)

        end_run(home, run)
        refused = await session.call_tool("propose_next", {"in_minutes": 30, "reason": "again"})
        assert refused.is_error
        assert "ended" in _text(refused)
    calls = (home.path / "calls.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(line)["tool"] for line in calls] == ["find", "propose_next"]


def test_HE05_offline_server_refuses_to_start_without_a_valid_token(home: Home) -> None:
    done = subprocess.run(
        list(MCP_LAUNCH),
        env={"WORKER_HOME": str(home.path), "SYSTEMROOT": "C:\\Windows", "PATH": ""},
        input="",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 1
    assert "not valid" in done.stderr


def test_a_token_is_stored_as_a_hash_and_dies_with_the_run(home: Home, workspace: Path) -> None:
    run = start_task_run(home, workspace)
    env = mcp_server.tool_env(home, run, workspace=workspace, access="workspace_write")
    token = env[mcp_server.TOKEN_VAR]
    rows = home.db.read().execute("SELECT key, value FROM settings").fetchall()
    assert not any(token in row["key"] or token in row["value"] for row in rows)

    context = mcp_server.context_for(home, token)
    assert (context.run_id, context.access, context.workspace) == (
        run,
        "workspace_write",
        workspace,
    )
    assert context.task_id is not None

    with pytest.raises(ToolError, match="not valid"):
        mcp_server.context_for(home, token + "x")
    end_run(home, run)
    with pytest.raises(ToolError, match="ended"):
        mcp_server.context_for(home, token)


def test_a_token_stops_when_another_worker_takes_the_task(home: Home, workspace: Path) -> None:
    run = start_task_run(home, workspace)
    env = mcp_server.tool_env(home, run, workspace=workspace, access="read_only")
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET fence = fence + 1")
    with pytest.raises(ToolError, match="ended"):
        mcp_server.context_for(home, env[mcp_server.TOKEN_VAR])


def test_HE07_only_the_search_models_key_is_added_for_the_tool_server(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCOUT_KEY", "k-scout")
    monkeypatch.setenv("OTHER_API_KEY", "k-other")
    home.config_file.write_text(
        '[context]\nscout = "s"\n[models.s]\napi = "openai"\nmodel = "m"\nkey_env = "SCOUT_KEY"\n',
        "utf-8",
    )
    run = start_task_run(home, workspace)
    env = mcp_server.tool_env(home, run, workspace=workspace, access="read_only")
    assert set(env) == {"SCOUT_KEY", "WORKER_HOME", mcp_server.TOKEN_VAR}


async def test_the_command_engines_are_given_starts_the_server_with_the_cores_controls(
    home: Home, workspace: Path
) -> None:
    run = start_task_run(home, workspace)
    env = mcp_server.tool_env(home, run, workspace=workspace, access="read_only")
    server = StdioServerParameters(command=MCP_COMMAND[0], args=list(MCP_COMMAND[1:]), env=env)
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        answer = await session.call_tool("propose_next", {"in_minutes": 30, "reason": "later"})
        assert not answer.is_error, _text(answer)
        assert "continues at" in _text(answer)
