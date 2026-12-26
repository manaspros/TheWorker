"""The two tools as Claude Code and Codex get them (`worker mcp`), and the switch."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from theworker_harness.cli.main import main
from theworker_harness.codemode import switch, worker
from theworker_harness.connect import bots, connections
from theworker_harness.connect.model import Refused
from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.types import RunRequest

from ..connect.support import Call, Caller, Team
from ..web.conftest import CHANGE, PORT, make_local
from .support import ready, texts


async def test_HM03_worker_mcp_lists_two_tools_and_runs_a_program_without_the_key(
    team: Team,
) -> None:
    """Over `worker mcp`, a process of its own, which can seal a saved state and not open it."""
    home, service = team.home, team.service
    link = connections.add(home, "ann", team.bot, "notes", service.url, issuer=service.issuer)
    team.link = link
    service.knobs.open_list = True
    await connections.refresh_tools(home, "ann", link)
    service.knobs.open_list = False
    await team.sign_in("ann", "team")
    switch.set_enabled(home, "ann", team.bot, True)
    told: list[Any] = []

    async def through_mcp(request: RunRequest) -> None:
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "theworker_harness.cli.main", "mcp"],
            env={**request.tool_env, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
        )
        async with Client(stdio_client(server)) as client:
            listed = (await client.list_tools()).tools
            told.append({t.name: t.meta for t in listed if "__" in t.name or "code" in t.name
                         or t.name == "find_tools"})  # fmt: skip
            for code in ("print(notes__whoami())", "notes__add_note(text='from mcp')"):
                told.append(await client.call_tool("run_code", {"code": code}))

    def act(call: Call, request: RunRequest) -> str:
        asyncio.run(through_mcp(request))
        return "done"

    tasks.create(home, home.owner, "Look", team.workspace, bot_id=team.bot)
    await team.tick(Caller(home, act))

    listed, first, second = told
    assert set(listed) == {"find_tools", "run_code"}
    assert all(meta == {"anthropic/alwaysLoad": True} for meta in listed.values())
    assert "team" in first.content[0].text
    assert "paused at notes__add_note" in second.content[0].text
    assert texts(team) == []
    sealed = home.db.read().execute("SELECT key_id FROM secrets WHERE id LIKE 'program/%'")
    assert sealed.fetchone()["key_id"].startswith("sealed:")


async def test_switch_from_the_command_line(
    team: Team, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WORKER_HOME", str(team.home.path))
    monkeypatch.setenv("NO_COLOR", "1")

    def worker(*args: str) -> str:
        assert main(list(args)) == 0
        return capsys.readouterr().out

    assert "code mode     off" in worker("bots", "show", "Helper")
    assert "Code mode is on" in worker("bots", "code-mode", "Helper", "on")
    assert switch.enabled(team.home, "ann", team.bot)
    assert "code mode     on" in worker("bots", "show", "Helper")
    worker("bots", "code-mode", "Helper", "off")
    assert not switch.enabled(team.home, "ann", team.bot)


def test_switch_over_the_web_runs_the_self_test(
    home: Home, workspace: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    bot = bots.create(home, home.owner, "Helper")
    app = make_local(home, {}, workspace)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        path = f"/api/bots/{bot}/code-mode"
        assert client.get(path).status_code == 401
        client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        off = {"on": False, "possible": True, "why": None}
        assert client.get(path).json() == off
        assert client.post(path, json={"on": True}).status_code != 200  # not without the header
        assert client.post(path, json={"on": True}, headers=CHANGE).json() == {**off, "on": True}
        assert client.get(path).json() == {**off, "on": True}
        client.post(path, json={"on": False}, headers=CHANGE)

        def broken(*_: object, **__: object) -> None:
            raise OSError("no interpreter")

        monkeypatch.setattr(switch, "Sandbox", broken)
        answer = client.post(path, json={"on": True}, headers=CHANGE)
        assert answer.status_code == 409
        assert "cannot run here" in answer.json()["detail"]
        assert client.get(path).json() == off
        assert client.get("/api/bots/bot_none/code-mode").status_code == 404


@pytest.mark.parametrize(
    ("broken", "why"),
    [("no monty", "`monty` is not installed"), ("not python", "needs a Python interpreter")],
)
def test_the_route_says_that_it_is_not_possible_here_and_why_without_starting_anything(
    home: Home, workspace: Any, monkeypatch: pytest.MonkeyPatch, broken: str, why: str
) -> None:
    bot = bots.create(home, home.owner, "Helper")
    app = make_local(home, {}, workspace)

    def never(*_: object, **__: object) -> None:
        pytest.fail("reading the switch started the interpreter")

    if broken == "no monty":
        monkeypatch.setattr(worker, "binary", lambda: Path(workspace) / "monty")
    else:
        monkeypatch.setattr(sys, "executable", str(worker.binary()))
    monkeypatch.setattr(switch, "Sandbox", never)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        said = client.get(f"/api/bots/{bot}/code-mode").json()
    assert (said["on"], said["possible"]) == (False, False)
    assert why in said["why"]


async def test_a_member_who_is_no_admin_cannot_switch(team: Team) -> None:
    await ready(team)
    with pytest.raises(Refused):
        switch.set_enabled(team.home, "ben", team.bot, False)
    assert switch.enabled(team.home, "ben", team.bot)
