"""The run token of `worker mcp`, and trials that end with their run (HD01)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from core_support import Fake, make, python, writes
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from theworker_harness import mcp_server
from theworker_harness.context.messages import ToolCall
from theworker_harness.core import tasks, tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.engines.stream import MCP_COMMAND
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Scripted
from theworker_harness.toolbox import task_tools
from theworker_harness.types import (
    Capabilities,
    Contract,
    Engine,
    EngineEvent,
    Finished,
    Limits,
    RunRequest,
    Started,
    ToolError,
)

pytest_plugins = ("core_fixtures",)

Try = Callable[[], Awaitable[str]]


@dataclass
class OverMcp:
    """Calls the tool as Claude Code and Codex do, through a real `worker mcp` process."""

    home: Home
    until: Callable[[], bool] | None = None  # then it gives up, as an engine at its time limit
    said: str = ""
    env: dict[str, str] = field(default_factory=dict)
    name: str = "fake"

    def probe(self) -> Capabilities:
        return Capabilities(self.name, True, tools=True)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.env = dict(request.tool_env)
        yield Started("s")
        call = asyncio.create_task(self._call(request))
        try:
            while not call.done():
                await asyncio.sleep(0.05)
                if self.until and self.until():
                    yield Finished("timeout", "", error="too long")
                    return
            self.said = call.result()
            yield Finished("ok", "done", cost_microusd=1)
        finally:
            call.cancel()
            await asyncio.gather(call, return_exceptions=True)

    async def _call(self, request: RunRequest) -> str:
        # The token names the run, so that this process needs nothing else to know it.
        held = mcp_server.context_for(self.home, request.tool_env[mcp_server.TOKEN_VAR])
        assert (held.run_id, held.workspace, held.access) == (
            request.run_id,
            request.cwd,
            request.access,
        )
        command = StdioServerParameters(
            command=MCP_COMMAND[0], args=list(MCP_COMMAND[1:]), env=dict(request.tool_env)
        )
        async with stdio_client(command) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            answer = await session.call_tool("try_checks", {})
            return str(answer.content[0].text)  # type: ignore[union-attr]


async def test_HD01_over_mcp_the_run_token_opens_the_tools_until_the_run_ends(
    home: Home, workspace: Path
) -> None:
    engine = OverMcp(home)
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": engine})
    assert "Trial 1 of" in engine.said
    assert "[file: fail] done.txt does not exist." in engine.said
    assert engine.env["WORKER_HOME"] == str(home.path)
    assert tasks.get(home, "local", task_id).status == "waiting_wake"
    with pytest.raises(ToolError, match="ended"):
        mcp_server.context_for(home, engine.env[mcp_server.TOKEN_VAR])


async def test_an_engine_without_tools_gets_no_run_token(home: Home, workspace: Path) -> None:
    engine = Fake(writes("done.txt"))
    make(home, workspace)
    await tick.tick(home, {"fake": engine})
    assert engine.requests[0].tool_env == {}
    assert "try_checks" not in engine.requests[0].system


@pytest.mark.parametrize("how", ["cancel", "timeout"])
@pytest.mark.parametrize("kind", ["native", "mcp"])
async def test_HD01_the_end_of_a_run_kills_its_trial(
    home: Home, workspace: Path, kind: str, how: str
) -> None:
    ran, beat = workspace / "ran", workspace / "beat"
    # The look before the run is quick, and so is the proof after a time limit.
    code = (
        "import pathlib,sys,time\n"
        "ran, looked = pathlib.Path('ran'), pathlib.Path('looked')\n"
        "if ran.exists() or not looked.exists(): looked.touch(); sys.exit(1)\n"
        "ran.touch()\n"
        "while True: pathlib.Path('beat').touch(); time.sleep(.05)"
    )
    engine: Engine
    if kind == "native":
        model = Scripted([ToolCall("1", "try_checks", {}), "never said"])
        tools = task_tools(home, EngineControls(home))
        engine = NativeEngine(home, model, extra_tools=tools)
    else:
        engine = OverMcp(home, until=ran.exists if how == "timeout" else None)
    limits = Limits(run_timeout_s=3 if (kind, how) == ("native", "timeout") else 60)
    contract = Contract(checks=[python(code)])
    task_id = make(home, workspace, contract=contract, limits=limits)
    job = asyncio.create_task(tick.tick(home, {engine.name: engine}))
    deadline = time.monotonic() + 30
    while not ran.exists():
        assert time.monotonic() < deadline
        assert not job.done()
        await asyncio.sleep(0.02)
    if how == "cancel":
        tasks.cancel(home, "local", task_id)
    await asyncio.wait_for(job, 20)
    beat.unlink(missing_ok=True)
    await asyncio.sleep(0.4)  # long enough for a survivor to beat again
    assert not beat.exists()
    status = "cancelled" if how == "cancel" else "timeout"
    assert [r.status for r in tasks.runs(home, "local", task_id)] == [status]
    assert len(tasks.proofs(home, "local", task_id)) == (0 if how == "cancel" else 1)
