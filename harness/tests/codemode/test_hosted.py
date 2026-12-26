"""HM09: code mode does not run on a hosted server, by any way in. And where the interpreter
cannot be started, the switch stays off and says why."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from theworker_harness.cli.main import main
from theworker_harness.codemode import run, sandbox, switch, where, worker
from theworker_harness.connect import botfile, bots, connections, site
from theworker_harness.connect.model import Refused
from theworker_harness.connect.tools import for_run
from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.core import chat, tasks
from theworker_harness.engines import registry
from theworker_harness.home import Home
from theworker_harness.native.models import Scripted
from theworker_harness.types import RunRequest, ToolContext, ToolError, ToolSpec

from ..connect.support import Call, Caller, Team
from ..web.conftest import CHANGE, hosted_app, person  # noqa: F401 - fixtures
from .support import WRITE_TWICE, go_on, log, programs, ready, runs, saved, texts, yes


def move_to_a_server(home: Home) -> None:
    """The same database, now under `worker web --hosted`."""
    home.set_setting(site.SITE, '{"hosted": true, "public_url": "https://bots.example"}')


def stored(team: Team) -> int:
    row = team.home.db.read().execute("SELECT code_mode FROM bots WHERE id = ?", (team.bot,))
    return int(row.fetchone()[0])


def never(*_: object, **__: object) -> None:
    pytest.fail("an interpreter was started")


async def test_HM09_the_switch_and_the_self_test_refuse(
    team: Team, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    await ready(team)
    move_to_a_server(team.home)
    monkeypatch.setattr(switch, "Sandbox", never)

    with pytest.raises(switch.NotHere, match="hosted server"):
        switch.self_test(team.home)
    with pytest.raises(switch.NotHere):
        switch.set_enabled(team.home, "ann", team.bot, True)
    assert not switch.enabled(team.home, "ann", team.bot)

    monkeypatch.setenv("WORKER_HOME", str(team.home.path))
    monkeypatch.setenv("NO_COLOR", "1")
    assert main(["bots", "code-mode", "Helper", "on"]) != 0
    assert "hosted server" in "".join(capsys.readouterr())
    assert main(["bots", "show", "Helper"]) == 0
    assert "code mode     off" in capsys.readouterr().out
    switch.set_enabled(team.home, "ann", team.bot, False)  # switching it off is no way in
    assert stored(team) == 0


def test_HM09_the_route_answers_403_with_a_sentence(
    person: Callable[[str], TestClient],  # noqa: F811
    home: Home,
    hosted_app: FastAPI,  # noqa: F811
) -> None:
    member, stranger = person("member"), person("stranger")
    owner = home.db.read().execute("SELECT id FROM people WHERE name = 'member'").fetchone()
    bot = bots.create(home, home.owner, "Helper")
    bots.add_member(home, home.owner, bot, owner["id"], "admin")
    path = f"/api/bots/{bot}/code-mode"
    for answer in (
        member.get(path),
        member.post(path, json={"on": True}, headers=CHANGE),
        member.post(path, json={"on": False}, headers=CHANGE),
    ):
        assert answer.status_code == 403
        assert "does not run on a hosted server" in answer.json()["detail"]
    assert stranger.get(path).status_code == 404
    assert stranger.post(path, json={"on": True}, headers=CHANGE).status_code == 404


def test_HM09_a_home_where_people_have_passwords_is_hosted_however_it_was_started(
    person: Callable[[str], TestClient],  # noqa: F811
    home: Home,
) -> None:
    person("someone")
    home.set_setting(site.SITE, '{"hosted": false}')
    assert where.why_not(home) == where.HOSTED


async def test_HM09_a_stored_switch_gives_the_built_in_engine_the_direct_tools(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    await ready(team)
    move_to_a_server(team.home)
    monkeypatch.setattr(run, "Sandbox", never)
    offered: list[str] = []

    def first(system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]) -> ToolCall:
        offered.extend(tool.name for tool in tools)
        return ToolCall("1", "run_code", {"code": "print(1)"})

    model = Scripted([first, "done"])
    engine = registry._native(team.home, {"model": model}, None)
    async for _ in chat.send(team.home, {"native": engine}, "ben", team.chat("ben"), "go"):
        pass

    assert stored(team) == 1
    assert "notes__add_note" in offered
    assert not {"find_tools", "run_code"} & set(offered)
    assert programs(team) == []


@pytest.mark.parametrize("moved", ["before the run", "during the run"])
async def test_HM09_run_code_itself_refuses(
    team: Team, monkeypatch: pytest.MonkeyPatch, moved: str
) -> None:
    await ready(team)
    chat_id = team.chat("ben")
    said: list[str] = []

    def act(call: Call, request: RunRequest) -> None:
        context = ToolContext(request.run_id, "ben", team.home.path, "read_only", None, chat_id)
        if moved == "before the run":
            move_to_a_server(team.home)
            assert next(t.name for t in for_run(team.home, request.run_id)).startswith("notes__")
        else:
            assert [t.name for t in for_run(team.home, request.run_id)] == [
                "find_tools",
                "run_code",
            ]
            move_to_a_server(team.home)
            assert "run_code" not in [t.name for t in for_run(team.home, request.run_id)]
        with pytest.raises(ToolError) as refused:
            run.run_code(team.home, context, "print(1)")
        said.append(str(refused.value))

    monkeypatch.setattr(run, "Sandbox", never)
    await team.say(Caller(team.home, act), "ben", chat_id)

    assert said == [where.HOSTED]
    assert programs(team) == []


async def test_HM09_worker_mcp_lists_the_direct_tools(team: Team) -> None:
    home, service = team.home, team.service
    link = connections.add(home, "ann", team.bot, "notes", service.url, issuer=service.issuer)
    team.link = link
    service.knobs.open_list = True
    await connections.refresh_tools(home, "ann", link)
    service.knobs.open_list = False
    switch.set_enabled(home, "ann", team.bot, True)
    move_to_a_server(home)
    listed: list[str] = []

    async def through_mcp(request: RunRequest) -> None:
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "theworker_harness.cli.main", "mcp"],
            env={**request.tool_env, "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")},
        )
        async with Client(stdio_client(server)) as client:
            listed.extend(t.name for t in (await client.list_tools()).tools)
            refused = await client.call_tool("run_code", {"code": "print(1)"})
            assert refused.is_error

    tasks.create(home, home.owner, "Look", team.workspace, bot_id=team.bot)
    await team.tick(Caller(home, lambda _, request: asyncio.run(through_mcp(request))))

    assert "notes__add_note" in listed
    assert not {"find_tools", "run_code"} & set(listed)


@pytest.mark.parametrize("answered", ["not yet", "yes before", "yes after"])
async def test_HM09_a_waiting_program_is_ended_and_its_state_deleted(
    team: Team, monkeypatch: pytest.MonkeyPatch, answered: str
) -> None:
    await ready(team)
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", team.chat("ben"))
    assert saved(team)
    if answered == "yes before":
        yes(team)
    move_to_a_server(team.home)
    if answered == "yes after":
        yes(team)
    monkeypatch.setattr(run, "Sandbox", never)
    for _ in range(2):
        await go_on(team, engine)

    assert programs(team)[0]["status"] == "over"
    assert saved(team) == []
    assert texts(team) == []
    assert [c["tool"] for c in team.service.calls] == ["whoami"]
    assert team.cards("ann") == []
    assert log(team)[-1] == ("notes__add_note", "not made")
    assert "does not run on a hosted server" in engine.requests[-1].prompt


async def test_HM09_a_bot_file_with_the_switch_on_opens_with_it_off(team: Team) -> None:
    switch.set_enabled(team.home, "ann", team.bot, True)
    text = botfile.save(team.home, "ann", team.bot).text
    move_to_a_server(team.home)
    opened = botfile.open_(team.home, "ann", text, engines={})

    assert not switch.enabled(team.home, "ann", opened.bot_id)
    assert not [step for step in opened.next if "Code mode" in step]
    assert bots.get(team.home, "ann", opened.bot_id).name == opened.name


def no_python(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no-python"))
    return "needs a Python interpreter"


def a_built_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    return "needs a Python interpreter"


def no_monty(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    monkeypatch.setattr(worker, "binary", lambda: tmp_path / "monty")
    return "`monty` is not installed"


def not_python_at_all(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """The files are there and the executable is some other program, as in a packed app that
    does not say so."""
    monkeypatch.setattr(sys, "executable", str(worker.binary()))
    monkeypatch.setattr(sandbox, "_ANSWER_S", 5.0)
    return "cannot run here"


@pytest.mark.parametrize("broken", [no_python, a_built_app, no_monty, not_python_at_all])
async def test_HM02_where_the_interpreter_cannot_start_the_switch_stays_off_and_says_why(
    team: Team,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    broken: Callable[[pytest.MonkeyPatch, Path], str],
) -> None:
    why = broken(monkeypatch, tmp_path)
    with pytest.raises(Refused, match=why):
        switch.set_enabled(team.home, "ann", team.bot, True)
    assert stored(team) == 0


async def test_a_switch_stored_elsewhere_gives_direct_tools_where_monty_is_missing(
    team: Team, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await ready(team)
    no_monty(monkeypatch, tmp_path)
    engine = Caller(team.home, lambda call, _: None)
    await team.say(engine, "ben", team.chat("ben"))
    assert "notes__add_note" in engine.offered[0]
    assert "run_code" not in engine.offered[0]
