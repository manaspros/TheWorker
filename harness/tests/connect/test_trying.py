"""Tests of a service that a person asks for: what is said, what is kept, and that such a call has
the checks and the record of all others (HU06)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from theworker_harness.connect import bots, broker, commands, connections, signin, trying
from theworker_harness.connect.model import NotFound, Refused

from .standin import Standin
from .support import Team
from .test_programs import KEY, item, say_yes, script

__all__ = ["script"]  # a fixture


async def test_HU06_a_website_that_is_no_service(team: Team, service: Standin) -> None:
    link = connections.add(
        team.home, "ann", team.bot, "shop", f"{service.base}/website", auth="none"
    )
    failed = await trying.check(team.home, "ann", link)
    assert (failed.passed, failed.reason) == (False, "no_service")
    assert failed.said == "There is something at this address, but no service for bots."
    assert failed.next is not None
    assert "/mcp" in failed.next


async def test_HU06_a_repaired_one_passes(team: Team, service: Standin) -> None:
    service.knobs.needs_sign_in = False
    link = connections.add(
        team.home, "ann", team.bot, "notes", f"{service.base}/website", auth="none"
    )
    failed = await trying.check(team.home, "ann", link)
    connections.change(team.home, "ann", link, url=service.url)
    passed = await trying.check(team.home, "ann", link)
    assert passed.passed
    assert passed.tools == len(connections.tools(team.home, "ann", link))
    assert passed.said.startswith(f"It answers, and offers {passed.tools} tools")
    assert passed.took_ms >= 0
    kept = trying.list_(team.home, "ann", link)
    assert [t.id for t in kept] == [passed.id, failed.id]
    assert [t.current for t in kept] == [True, False]


async def test_HU06_nobody_there(team: Team) -> None:
    link = connections.add(
        team.home, "ann", team.bot, "gone", "http://127.0.0.1:9/mcp", auth="none"
    )
    failed = await trying.check(team.home, "ann", link)
    assert failed.reason == "unreachable"
    assert "no connection to 127.0.0.1:9" in failed.said


async def test_HU06_nobody_signed_in(team: Team) -> None:
    await team.connect()
    failed = await trying.check(team.home, "ann", team.link)
    assert (failed.passed, failed.reason) == (False, "sign_in")
    assert failed.next == "Sign in, then try again."
    await team.sign_in("ann", "team")
    assert (await trying.check(team.home, "ann", team.link)).passed


async def test_HU06_tools_for_anybody_do_not_hide_that_nobody_signed_in(
    team: Team, service: Standin
) -> None:
    await team.connect()
    service.knobs.open_list = True
    failed = await trying.check(team.home, "ann", team.link)
    assert (failed.passed, failed.reason) == (False, "sign_in")
    assert failed.tools


async def test_HU06_a_wrong_key(team: Team, service: Standin) -> None:
    service.knobs.key = KEY
    link = connections.add(team.home, "ann", team.bot, "notes", service.url, auth="key")
    signin.give_key(team.home, "ann", signin.ask(team.home, "ann", link), "wrong-key-entirely")
    failed = await trying.check(team.home, "ann", link)
    assert (failed.reason, failed.next) == ("sign_in", "Give it a new key.")


async def test_HU06_a_program_that_breaks_shows_what_it_wrote_without_its_key(
    team: Team, script: Path
) -> None:
    text = script.read_text("utf-8")
    text = text.replace("cannot find module 'left-pad'", f"key {KEY} is not good")
    script.write_text(text, "utf-8")
    found = item(script, "--broken", NOTES_KEY=KEY)
    link = await commands.add(team.home, "ann", team.bot, found, keep=["NOTES_KEY"])
    refused = await trying.check(team.home, "ann", link)
    assert refused.reason == "not_approved"
    say_yes(team.home, link)
    failed = await trying.check(team.home, "ann", link)
    assert failed.reason == "stopped"
    assert failed.result is not None
    assert "is not good" in failed.result
    assert KEY not in failed.result


async def test_HU06_one_tool_is_tried_and_kept(team: Team) -> None:
    await team.connect()
    await team.sign_in("ann", "team")
    done = await trying.use(team.home, "ann", team.link, "whoami", {})
    assert (done.passed, done.reason, done.tool) == (True, "ok", "whoami")
    assert done.result is not None
    assert "team" in done.result
    assert trying.list_(team.home, "ann", team.link)[0].result == done.result
    assert trying.list_(team.home, "ben", team.link)[0].result is None
    (call,) = team.calls()
    assert (call["test"], call["status"], call["actor"]) == (1, "ok", "ann")
    (record,) = broker.record(team.home, "ann", team.bot)
    assert (record.test, record.tool, record.account) == (True, "whoami", "team@service.example")
    left = team.home.db.read().execute("SELECT key FROM settings WHERE key LIKE 'connect.result.%'")
    assert left.fetchall() == []


async def test_HU06_nothing_that_changes_something(team: Team, service: Standin) -> None:
    await team.connect()
    await team.sign_in("ann", "team")
    team.allow("add_note")
    with pytest.raises(Refused, match="can change something"):
        await trying.use(team.home, "ann", team.link, "add_note", {"text": "x"})
    with pytest.raises(NotFound):
        await trying.use(team.home, "ann", team.link, "no_such_tool", {})
    team.allow("whoami", "off")
    with pytest.raises(Refused, match="is off"):
        await trying.use(team.home, "ann", team.link, "whoami", {})
    with pytest.raises(Refused, match="must be an object"):
        await trying.use(team.home, "ann", team.link, "whoami", ["x"])
    assert team.calls() == []
    assert service.calls == []


async def test_HU06_ask_first_stays_with_those_who_may_say_yes(team: Team) -> None:
    await team.connect()
    await team.sign_in("ann", "team")
    team.allow("whoami", "ask")
    refused = await trying.use(team.home, "ben", team.link, "whoami", {})
    assert not refused.passed
    assert "needs the yes of an admin" in refused.said
    assert team.cards("ann") == []  # it asks nobody
    assert (await trying.use(team.home, "ann", team.link, "whoami", {})).passed


async def test_HU06_each_person_uses_their_own_account(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ann", "ann@x")
    failed = await trying.use(team.home, "ben", team.link, "whoami", {})
    assert (failed.reason, failed.passed) == ("sign_in", False)
    await team.sign_in("ben", "ben@x")
    done = await trying.use(team.home, "ben", team.link, "whoami", {})
    assert "ben@x" in (done.result or "")


async def test_HU06_only_members_and_only_an_admin_checks(team: Team) -> None:
    await team.connect()
    with pytest.raises(Refused, match="Only an admin"):
        await trying.check(team.home, "ben", team.link)
    bots.remove_member(team.home, "ann", team.bot, "cat")
    with pytest.raises(NotFound):
        trying.list_(team.home, "cat", team.link)
    with pytest.raises(NotFound):
        await trying.use(team.home, "cat", team.link, "whoami", {})


async def test_HU06_the_harness_does_not_carry_a_test_twice(team: Team, service: Standin) -> None:
    """The scheduler looks at open calls all the time. A test under way is not its business, and
    one that was left behind ends."""
    await team.connect()
    await team.sign_in("ann", "team")
    service.knobs.slow_s = 0.5
    trial = asyncio.create_task(trying.use(team.home, "ann", team.link, "whoami", {}))
    while not trial.done():
        await broker.step(team.home)
        await asyncio.sleep(0.02)
    assert (await trial).passed
    assert len(service.calls) == 1
    with team.home.db.tx() as tx:
        tx.execute(
            "INSERT INTO calls(id, connection_id, epoch, mode, actor, tool, args_hash, args_shown,"
            " status, created_at, expires_at, test) SELECT 'call_left', connection_id, epoch, mode,"
            " actor, tool, args_hash, args_shown, 'asked', created_at, expires_at, 1 FROM calls"
        )
    await broker.step(team.home, datetime.now(UTC) + timedelta(hours=1))
    assert team.calls()[-1]["status"] == "cancelled"
    assert len(service.calls) == 1


async def test_HU06_only_so_many_are_kept(team: Team, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trying, "_KEPT", 2)
    await team.connect()
    await team.sign_in("ann", "team")
    made = [(await trying.check(team.home, "ann", team.link)).id for _ in range(3)]
    assert [t.id for t in trying.list_(team.home, "ann", team.link)] == made[:0:-1]
