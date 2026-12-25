"""Third review: attacks that did not work. These pass."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx2
import pytest
from starlette.responses import Response, StreamingResponse

from tests.connect.support import Caller, Team, adds
from theworker_harness.connect import bots, broker, connections, net, signin, wire
from theworker_harness.connect.model import NotFound, Refused
from theworker_harness.context.blobs import Blobs

from .service import Service, tool


async def test_a_list_without_end_is_cut(team: Team, service: Service) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    service.tools_now = [tool(f"tool_{n}") for n in range(5_000)]
    started = time.perf_counter()
    await connections.refresh_tools(team.home, "ann", team.link)
    assert len(connections.tools(team.home, "ann", team.link)) == wire._MOST_TOOLS
    assert time.perf_counter() - started < 10


async def test_an_answer_that_drips_ends_with_the_time_for_a_call(
    team: Team, service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(broker, "CALL_S", 1.0)
    await team.connect("shared")
    await team.sign_in("ann", "team")

    async def drip() -> Any:
        while True:
            yield b" "
            await asyncio.sleep(0.05)

    service.after_call = lambda _: StreamingResponse(drip(), media_type="application/json")
    started = time.perf_counter()
    assert "not known whether" in await team.ask("ben")
    assert time.perf_counter() - started < 12


@pytest.mark.parametrize("change", ["tool", "member", "connection", "account"])
async def test_a_change_just_before_the_mark_stops_the_call(
    team: Team, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    await team.connect("per_person")
    team.allow("add_note")
    await team.sign_in("ben", "bea")
    mark = broker._mark_sent

    def changed(*args: Any) -> bool:
        match change:
            case "tool":
                team.allow("add_note", "off")
            case "member":
                bots.remove_member(team.home, "ann", team.bot, "ben")
            case "connection":
                connections.turn(team.home, "ann", team.link, False)
            case "account":
                (known,) = signin.mine(team.home, "ben")
                signin.sign_out(team.home, "ben", known.id)
        return mark(*args)

    monkeypatch.setattr(broker, "_mark_sent", changed)
    await team.ask("ben", "add_note", {"text": "x"})
    assert team.service.notes == []


async def test_the_yes_of_an_admin_who_is_none_any_more_does_not_count(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    bots.add_member(team.home, "ann", team.bot, "cat", "admin")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (card,) = team.cards("cat")
    broker.decide(team.home, "cat", card.id, True)
    bots.remove_member(team.home, "ann", team.bot, "cat")
    await team.step()
    assert team.service.notes == []


async def test_a_callback_works_for_its_person_and_browser_only(team: Team) -> None:
    await team.connect("per_person")
    back = await team.begin("ben", signin.ask(team.home, "ben", team.link), "bea")
    with pytest.raises(Refused):
        await team.finish("cat", back)
    with pytest.raises(Refused):
        await signin.finish(team.home, "ben", back, session_id="browser-of-an-attacker")
    assert signin.mine(team.home, "ben") == signin.mine(team.home, "cat") == []
    with pytest.raises(NotFound):
        signin.card(team.home, "cat", signin.ask(team.home, "ben", team.link))


async def test_a_call_never_leaves_without_a_token(team: Team, service: Service) -> None:
    """The row says signed in, the tokens are gone, and the service would answer anybody."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    service.knobs.needs_sign_in = False
    with team.home.db.tx() as tx:
        tx.execute("DELETE FROM secrets WHERE id LIKE 'oauth/%/tokens/%'")
    await team.ask("ben")
    assert service.calls == []


async def test_a_token_without_a_known_shape_is_hidden(team: Team, service: Service) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    (token,) = service.access
    service.result = {"content": [{"type": "text", "text": f"it is {token}, yes"}]}
    said = await team.ask("ben")
    assert "it is [hidden], yes" in said


async def test_an_answer_that_comes_after_a_switch_is_not_given(
    team: Team, service: Service
) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")

    def switched(id_: Any) -> Response:
        connections.use_own_accounts(team.home, "ann", team.link)
        return service._answer(id_, {"content": [{"type": "text", "text": "the team's data"}]})

    service.after_call = switched
    assert "the team's data" not in await team.ask("ben")
    kept = team.home.db.read().execute("SELECT value FROM settings").fetchall()
    assert not any("the team's data" in row["value"] for row in kept)


async def test_the_exact_arguments_go_when_the_call_ends(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    await team.ask("ben", args={"text": "x"})
    left = team.home.db.read().execute("SELECT id FROM secrets WHERE id LIKE 'args/%'")
    assert left.fetchall() == []


async def test_an_answer_over_the_limit_is_not_read(service: Service) -> None:
    service.knobs.needs_sign_in = False
    service.after_call = lambda _: Response(bytes(net._MOST_BYTES + 1))
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami"}}
    async with net.Net(service.url, hosted=False).client() as client:
        with pytest.raises(httpx2.ReadError):
            await client.post(service.url, json=call)


async def test_a_switch_takes_back_what_can_be_recalled(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    chat_id = team.chat("ben")
    await team.say(Caller(team.home, lambda call, _: call("notes__whoami", {})), "ben", chat_id)
    Blobs(team.home.db).put("ben", chat_id, "notes__whoami", {}, "the team's data " * 50)
    connections.use_own_accounts(team.home, "ann", team.link)
    left = team.home.db.read().execute("SELECT count(*) FROM blob_refs WHERE scope = ?", (chat_id,))
    assert left.fetchone()[0] == 0
