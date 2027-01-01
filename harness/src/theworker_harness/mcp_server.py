"""`worker mcp`: the harness tools over MCP on stdio, for one run.

The core calls `tool_env` after it has stored the run, and puts the result in
`RunRequest.tool_env`. The token works while that run is running, and stops when it ends.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .codemode.tools import NAMES as CODE_TOOLS
from .connect.tools import for_run
from .core.asking import anyone
from .core.saved import tools_for as saving_tools
from .core.schedules import in_schedule
from .engines.stream import MCP_NAME, REFUSAL
from .home import Home
from .native.config import key_names
from .native.http import ModelError
from .store.db import canonical
from .toolbox import Controls, control_tools, toolbox, without_ask, without_change
from .types import Access, ToolContext, ToolError, ToolSpec

TOKEN_VAR = "WORKER_RUN_TOKEN"  # noqa: S105 - a variable name
COPY_VAR = "WORKER_COPY_OF"  # a run whose agent is copied. Its tools are named, and none works
_PREFIX = "mcp.token."
_ALWAYS_LOAD = "anthropic/alwaysLoad"  # https://code.claude.com/docs/en/mcp#per-tool-alwaysload
_INSTRUCTIONS = (
    "Tools of the harness that runs you. To look for anything in the workspace, call `find`"
    " before using your own search tools. To continue later, call `propose_next`; to ask the"
    " person, call `ask_person`. Saying you are done does not finish a task: checks do."
)


def tool_env(home: Home, run_id: str, *, workspace: Path, access: Access) -> dict[str, str]:
    """A fresh token for a run that is already stored as running.

    Also holds the key variable of the search model, if one is set: `find` runs in the MCP
    server, which otherwise gets the engine's clean environment.
    """
    token = secrets.token_urlsafe(32)
    record = canonical({"run_id": run_id, "workspace": str(workspace), "access": access})
    with home.db.tx() as tx:
        tx.execute(
            "DELETE FROM settings WHERE key LIKE ? AND json_extract(value, '$.run_id') IN"
            " (SELECT id FROM runs WHERE status <> 'running')",
            (_PREFIX + "%",),
        )
        tx.execute("INSERT INTO settings(key, value) VALUES (?,?)", (_key(token), record))
    keys = {name: os.environ[name] for name in _search_keys(home) if name in os.environ}
    return {**keys, "WORKER_HOME": str(home.path), TOKEN_VAR: token}


def _search_keys(home: Home) -> list[str]:
    try:
        return key_names(home)
    except ModelError:
        return []  # a broken model table: `find` says so when it searches


def context_for(home: Home, token: str) -> ToolContext:
    """Who is calling. Refused once the run has ended or another worker has taken the task."""
    record = home.setting(_key(token)) if token else None
    if record is None:
        raise ToolError("this run token is not valid")
    held: dict[str, Any] = json.loads(record)
    row = (
        home.db.read()
        .execute(
            "SELECT r.id, r.task_id, r.chat_id, coalesce(t.owner, c.owner) AS owner"
            " FROM runs r LEFT JOIN tasks t ON t.id = r.task_id"
            " LEFT JOIN chats c ON c.id = r.chat_id"
            " WHERE r.id = ? AND r.status = 'running'"
            " AND (r.task_id IS NULL OR (t.status = 'running' AND t.fence = r.fence))",
            (held["run_id"],),
        )
        .fetchone()
    )
    if row is None:
        raise ToolError("this run has ended, so its tools no longer work")
    return ToolContext(
        run_id=row["id"],
        owner=row["owner"],
        workspace=Path(held["workspace"]),
        access=held["access"],
        task_id=row["task_id"],
        chat_id=row["chat_id"],
    )


def _key(token: str) -> str:
    # Only the hash is stored: reading the database gives no usable token.
    return _PREFIX + hashlib.sha256(token.encode()).hexdigest()


def build_server(
    home: Home,
    token: str,
    specs: list[ToolSpec],
    *,
    on_demand: frozenset[str] = frozenset(),
    copy: bool = False,
) -> Server[Any]:
    """Claude Code may load the definitions named in `on_demand` when it needs them, and is asked
    to load all others at the start. A copy gets the same no to every call, whatever it calls."""
    by_name = {spec.name: spec for spec in specs}

    async def list_tools(_context: Any, _params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=s.name,
                    description=s.description,
                    input_schema=dict(s.schema),
                    _meta=None if s.name in on_demand else {_ALWAYS_LOAD: True},
                )
                for s in specs
            ]
        )

    async def call_tool(_context: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        def call() -> str:
            if copy:
                raise ToolError(REFUSAL)
            spec = by_name.get(params.name)
            if spec is None:
                raise ToolError(f"there is no tool named {params.name}")
            return spec.handler(context_for(home, token), params.arguments or {})

        try:
            text, failed = await anyio.to_thread.run_sync(call), False
        except ToolError as error:
            text, failed = str(error), True
        except Exception as error:  # a broken tool must not take the server down
            print(f"{params.name} failed: {error!r}", file=sys.stderr)
            text, failed = f"{params.name} failed: {type(error).__name__}: {error}", True
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)], is_error=failed
        )

    return Server(
        MCP_NAME, instructions=_INSTRUCTIONS, on_list_tools=list_tools, on_call_tool=call_tool
    )


def for_copy(home: Home, controls: Controls | None, run_id: str) -> list[ToolSpec]:
    """The tools that this run of a task was given, by name. Every call is refused."""
    query = (
        "SELECT r.id, r.task_id, t.owner, t.workspace, t.access FROM runs r"
        " JOIN tasks t ON t.id = r.task_id WHERE r.id = ?"
    )
    row = home.db.read().execute(query, (run_id,)).fetchone()
    if row is None:
        raise ToolError("there is no such run")
    context = ToolContext(
        run_id=row["id"],
        owner=row["owner"],
        workspace=Path(row["workspace"]),
        access=row["access"],
        task_id=row["task_id"],
    )

    def no(_context: ToolContext, _given: Mapping[str, Any]) -> str:
        raise ToolError(REFUSAL)

    return [replace(tool, handler=no) for tool in offered(home, controls, context)]


def offered(home: Home, controls: Controls | None, context: ToolContext) -> list[ToolSpec]:
    """The harness's own tools that this run has a use for."""
    tools = toolbox(home, controls)
    if context.task_id is None and controls is not None:
        # A chat has no checks, next time or subtasks.
        hidden = {tool.name for tool in control_tools(controls)}
        return [tool for tool in tools if tool.name not in hidden]
    if not in_schedule(home, context):
        tools = without_change(tools)
    tools = tools if anyone(home, context) else without_ask(tools)
    return [*tools, *saving_tools(home, context)]


def serve(
    home: Home, controls: Controls | None = None, environ: Mapping[str, str] | None = None
) -> int:
    """Run until the client closes stdin. The return value is the command's exit code."""
    given = os.environ if environ is None else environ
    # A copy has no use for a token: none of its calls gets as far as that.
    token, copy_of = given.get(TOKEN_VAR, ""), given.get(COPY_VAR)
    connected: list[ToolSpec] = []
    try:
        if copy_of:
            token, tools = "", for_copy(home, controls, copy_of)
        else:
            context = context_for(home, token)
            tools, connected = offered(home, controls, context), for_run(home, context.run_id)
    except ToolError as error:
        print(
            f"worker mcp: {error}. It is started by the harness for one run, not by hand.",
            file=sys.stderr,
        )
        return 1
    # The two tools of code mode are needed from the start; direct ones can be looked up.
    on_demand = frozenset(spec.name for spec in connected) - frozenset(CODE_TOOLS)
    server = build_server(home, token, tools + connected, on_demand=on_demand, copy=bool(copy_of))

    async def run() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(run)
    return 0
