"""Third review: calls that are made twice, or for another account than the one shown (R13, R15)."""

from __future__ import annotations

import contextlib
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from starlette.responses import Response

from tests.connect.support import Caller, Clock, Team, adds
from theworker_harness.connect import broker, connections, rows, signin
from theworker_harness.connect.model import ConnectError, Refused
from theworker_harness.core import clock

from .service import Service, tool

CRASH = Path(__file__).with_name("crash_chat.py")


async def test_a_write_cut_off_by_a_crash_is_made_once(team: Team) -> None:
    """The harness itself says "Send your message again", and then makes both calls."""
    await team.connect("per_person")
    team.allow("add_note")
    await team.sign_in("ben", "bea")
    chat_id = team.chat("ben")
    child = subprocess.Popen(
        [sys.executable, str(CRASH), str(team.home.path), chat_id],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout is not None
    try:
        assert child.stdout.readline().strip() == "reached"
    finally:
        child.kill()
        child.wait(10)
        child.stdout.close()
    assert [c["status"] for c in team.calls()] == ["ready"]

    later = Clock()
    later.move(minutes=10)
    with clock.use(later):
        await team.say(Caller(team.home, adds("once")), "ben", chat_id)
        assert len(team.service.notes) == 1
        await team.step()
    assert len(team.service.notes) == 1


async def test_a_write_that_was_done_is_not_called_refused(team: Team, service: Service) -> None:
    """A page of a proxy with status 200 in place of the answer says nothing about the write."""
    await team.connect("per_person")
    team.allow("add_note")
    await team.sign_in("ben", "bea")
    service.after_call = lambda _: Response("<p>ok</p>", 200, media_type="text/html")
    said = await team.ask("ben", "add_note", {"text": "x"})
    assert len(service.notes) == 1
    assert "not known whether the service did this" in said
    assert team.calls()[0]["status"] == "unknown"


async def two_connections(team: Team) -> tuple[str, str]:
    """Of one bot at one address, both with the bot's account, signed in as `team`."""
    first = await team.connect("shared")
    await team.sign_in("ann", "team")
    second = await team.connect("shared", name="more")
    signin.allow(team.home, "ann", signin.ask(team.home, "ann", second))
    return first, second


async def test_a_refused_sign_in_leaves_the_account_as_it_was(team: Team, service: Service) -> None:
    """The person is told that it was refused, and calls go out for the new account all the same."""
    _, second = await two_connections(team)
    assert "\nteam\n" in await team.ask("ben")
    back = await team.begin("ann", signin.ask(team.home, "ann", second), "ada")
    service.at_token = lambda: connections.change(team.home, "ann", second, scopes=["read"])
    with pytest.raises(Refused, match="was changed while you signed in"):
        await team.finish("ann", back)
    assert "\nteam\n" in await team.ask("ben")


async def test_a_sign_in_that_died_half_way_does_not_change_the_account(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")

    def dies(*_: Any, **__: Any) -> str:
        raise RuntimeError("the process ends here")

    back = await team.begin("ben", signin.ask(team.home, "ben", team.link), "ada")
    with monkeypatch.context() as patch:
        patch.setattr(rows, "record_sign_in", dies)
        with pytest.raises(RuntimeError):
            await team.finish("ben", back)
    (known,) = signin.mine(team.home, "ben")
    assert known.account == "bea@service.example"
    assert "\nada\n" not in await team.ask("ben")


async def test_a_yes_on_an_old_page_is_not_for_the_new_account(team: Team) -> None:
    """Ann reads "team" on her page. Another admin signs in as "ada". Then Ann says yes."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (seen,) = team.cards("ann")
    assert seen.account == "team@service.example"
    await team.sign_in(team.home.owner, "ada")
    await team.step()
    with pytest.raises(ConnectError):
        broker.decide(team.home, "ann", seen.id, True)


async def test_a_tool_that_was_switched_off_stays_off(team: Team, service: Service) -> None:
    """The service shows an empty list once, for example during a deployment."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    team.allow("whoami", "off")
    service.tools_now = []
    await connections.refresh_tools(team.home, "ann", team.link)
    service.tools_now = [tool("whoami"), tool("wipe")]
    await connections.refresh_tools(team.home, "ann", team.link)
    found = {t.tool: t.policy for t in connections.tools(team.home, "ann", team.link)}
    assert found == {"whoami": "off", "wipe": "off"}


async def test_a_session_does_not_outlive_the_setting_it_read_under(team: Team) -> None:
    """HB08, one reply later: the reply during which the setting changes makes no call itself."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    chat_id = team.chat("ben")
    await team.say(Caller(team.home, lambda call, _: call("notes__whoami", {})), "ben", chat_id)

    def act(*_: Any) -> None:
        connections.use_own_accounts(team.home, "ann", team.link)

    second = Caller(team.home, act)
    await team.say(second, "ben", chat_id)
    assert second.requests[0].session_id == "session-1"
    third = Caller(team.home, lambda *_: None)
    await team.say(third, "ben", chat_id)
    assert third.requests[0].session_id is None


async def test_a_key_does_not_replace_the_sign_in_of_another_connection(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    keyed = connections.add(team.home, "ann", team.bot, "keyed", team.service.url, auth="key")
    (before,) = signin.mine(team.home, "ann")
    signin.give_key(team.home, "ann", signin.ask(team.home, "ann", keyed), "a-key-of-ann-1234567")
    assert before.id in [known.id for known in signin.mine(team.home, "ann")]


async def test_a_key_connection_does_not_ask_to_use_a_browser_sign_in(team: Team) -> None:
    """Allowing it ends the sign-in that the first connection needs."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    keyed = connections.add(team.home, "ann", team.bot, "keyed", team.service.url, auth="key")
    team.service.knobs.open_list = True
    await connections.refresh_tools(team.home, "ann", keyed)
    with contextlib.suppress(Refused):
        signin.allow(team.home, "ann", signin.ask(team.home, "ann", keyed))
    ask = Caller(team.home, lambda call, _: call("keyed__whoami", {}))
    await team.say(ask, "ben", team.chat("ben"))
    assert "\nteam\n" in await team.ask("ben")


async def test_a_yes_is_not_kept_after_its_time(team: Team) -> None:
    """Holds: a call that nobody answered in time is not made, also with a late yes."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (card,) = team.cards("ann")
    broker.decide(team.home, "ann", card.id, True)
    late = Clock()
    late.now += timedelta(hours=73)
    with clock.use(late):
        await team.step()
    assert team.service.notes == []
