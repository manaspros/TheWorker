"""Review 4, second round: what the fixes of the first round opened or left open."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from theworker_harness.codemode import run
from theworker_harness.connect import broker, connections
from theworker_harness.core import links, tick, work

from ..codemode.support import WRITE_TWICE, go_on, programs, ready, runs, texts
from ..codemode.test_crash import kill, start
from ..connect.standin import Standin
from ..connect.support import Caller, Team


@pytest.fixture
def second() -> Iterator[Standin]:
    server = Standin().start()
    yield server
    server.stop(wait=False)


async def _due(team: Team, code: str, person: str = "ben") -> Caller:
    """A program whose first write was approved and made, so that it may go on."""
    engine = Caller(team.home, runs(code))
    await team.say(engine, person, team.chat(person))
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await broker.step(team.home)
    return engine


async def test_a_write_of_a_program_that_died_is_not_made_twice(team: Team) -> None:
    """The process dies after the card is there and before the program is saved. The person sends
    the message again, and says yes to what waits. The card of the dead program is one of them."""
    await ready(team)
    chat_id = team.chat("ben")
    kill(await asyncio.to_thread(start, team, "before the state is stored", chat_id))
    with team.home.db.tx() as tx:  # what the sweeper does with a reply whose process died
        tx.execute("UPDATE runs SET status = 'lost', ended_at = '2000' WHERE status = 'running'")
        tx.execute("DELETE FROM settings WHERE key LIKE 'chat.alive.%'")
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", chat_id, "Go")
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await go_on(team, engine)
    assert texts(team) == ["first of team"]


async def test_a_report_is_not_told_after_the_service_it_quotes_was_changed(
    team: Team, second: Standin
) -> None:
    """The report is kept under the last call, at `more`. It quotes `notes`, whose setting is
    changed before a run is told, for example while all work is paused."""
    await ready(team, "shared", "whoami")
    notes, first = team.link, team.service
    team.service = second
    await team.connect("shared", name="more")
    await team.sign_in("ann", "team")
    team.link, team.service = notes, first
    engine = await _due(team, "me = notes__whoami()\nmore__add_note(text='x')\nprint('kept:', me)")
    await links.programs_go_on(team.home)
    assert programs(team)[0]["status"] == "over"
    connections.use_own_accounts(team.home, "ann", notes)
    await team.step(engine)
    assert "kept: team" not in engine.requests[-1].prompt


async def test_who_does_not_have_the_program_cannot_end_it(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Process A finds the program due, but its database is busy when it tries to take it. By then
    process B has it. A's `_safely` gives up on it, and must not end what B carries."""
    await ready(team)
    await _due(team, WRITE_TWICE)
    program_id = programs(team)[0]["id"]
    with team.home.db.tx() as tx:  # B has claimed it, this moment
        tx.execute(
            "UPDATE programs SET status = 'going', alive_at = '2999' WHERE id = ?", (program_id,)
        )
        mine = run._claim(tx, program_id)

    def busy(*_: object, **__: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(run, "_continue", busy)
    await asyncio.to_thread(run._safely, team.home, program_id, threading.Event())
    assert programs(team)[0]["status"] == "going"
    kept = (
        team.home.db.read()
        .execute("SELECT value FROM settings WHERE key = ?", (f"program.claim.{program_id}",))
        .fetchone()
    )
    assert kept is not None
    assert json.loads(kept["value"]) == mine


async def test_a_busy_database_after_a_pause_does_not_cancel_the_card(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The program is saved and waits for its second yes. Then `_tell`, which has nothing to say,
    finds the database busy."""
    await ready(team)
    await _due(team, WRITE_TWICE)

    def busy(*_: object, **__: object) -> None:
        monkeypatch.undo()  # busy once
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(run, "_tell", busy)
    await links.programs_go_on(team.home)
    assert programs(team)[0]["status"] == "waiting"
    (card,) = team.cards("ann")
    assert '"second of team"' in (card.arguments or "")


async def test_a_failure_beside_the_programs_does_not_end_them(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One program ends, and waking its task finds the database busy. The other was going well."""
    await ready(team, "shared", "whoami")
    slow = "notes__add_note(text='slow')\nfor i in range(4):\n    notes__whoami()\nprint(4)"
    await _due(team, slow)
    await _due(team, "notes__add_note(text='quick')\nprint('ok')", "cat")
    team.service.knobs.slow_s = 1.5
    before = [True]

    async def busy(home: object) -> None:
        if before:
            before.clear()
            raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(links, "_wake", busy)
    await links.programs_go_on(team.home)
    made = [c["status"] for c in team.calls() if c["tool"] == "whoami"]
    assert made == ["ok"] * 4, made


async def test_programs_leave_room_for_the_other_work_of_the_harness(team: Team) -> None:
    """A computer with 4 cores has 8 threads for all of `to_thread`, which the clockwork, the
    engines and the checks use too. 8 slow programs take them all."""
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(8))
    await ready(team, "shared", "whoami")
    for _ in range(8):
        await _due(team, "notes__add_note(text='x')\nfor i in range(3):\n    notes__whoami()")
    team.service.knobs.slow_s = 3
    going = asyncio.create_task(links.programs_go_on(team.home))
    while sum(p["status"] == "going" for p in programs(team)) < 8 and not going.done():
        await asyncio.sleep(0.05)
    started = time.monotonic()
    await asyncio.to_thread(lambda: None)
    waited = time.monotonic() - started
    await going
    assert waited < 3, f"a thread of the harness was free after {waited:.0f} s"


@pytest.mark.parametrize("place", ["worker up", "worker tick", "worker chat"])
async def test_work_that_is_stopped_stops_the_programs(team: Team, place: str) -> None:
    """`worker stop`, from another terminal. Only `serve` looks at it while programs go on."""
    await ready(team, "shared", "whoami")
    await _due(team, "notes__add_note(text='go')\nfor i in range(8):\n    notes__whoami()")
    team.service.knobs.slow_s = 0.5
    match place:
        case "worker up":
            going: asyncio.Task[Any] = asyncio.create_task(
                tick.serve(team.home, {}, asyncio.Event())
            )
        case "worker tick":
            going = asyncio.create_task(tick.tick(team.home, {}))
        case _:
            going = asyncio.create_task(links.programs_go_on(team.home))
    while len(team.service.calls) < 2:
        await asyncio.sleep(0.05)
    work.stop(team.home, team.home.owner)
    at_stop = len(team.service.calls)
    await going
    assert len(team.service.calls) <= at_stop + 2


async def test_no_program_goes_on_while_all_work_is_stopped(team: Team) -> None:
    """`worker chat` continues what is due, also of others, whatever the person said about work."""
    await ready(team)
    await _due(team, "notes__add_note(text='one')\nnotes__add_note(text='two')")
    team.allow("add_note")
    work.stop(team.home, team.home.owner)
    await links.programs_go_on(team.home)
    assert texts(team) == ["one"]


async def test_a_name_is_not_passed_on_to_the_next_tool(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service has `add-note`, which is `notes__add_note` in a program. Then it has `add_note`
    in its place, and an admin switches that on. What was learned earlier now calls that one. A
    direct call would not: there the names differ."""
    tools = team.service._tools
    offered = ["add-note"]

    def some() -> list[dict[str, object]]:
        note = next(t for t in tools() if t["name"] == "add_note")
        rest = [t for t in tools() if t["name"] != "add_note"]
        return [*rest, *({**note, "name": name} for name in offered)]

    monkeypatch.setattr(team.service, "_tools", some)
    await ready(team, "shared", "add-note")
    before, _ = await _names(team)
    offered[:] = ["add_note"]
    await connections.refresh_tools(team.home, "ann", team.link)
    team.allow("add_note")
    _, after = await _names(team)
    (learned,) = [name for name in before if "add_note" in name]
    assert after.get(learned) in (None, "add-note")


async def _names(team: Team) -> tuple[dict[str, str], dict[str, str]]:
    """What `find_tools` and what a program call a tool: name -> tool."""
    shown: list[str] = []
    called: list[dict[str, str]] = []

    def act(call, request) -> None:  # type: ignore[no-untyped-def]
        shown.append(call("find_tools", {"words": "note"}))
        conn = team.home.db.read()
        started = json.loads(
            conn.execute(
                "SELECT value FROM settings WHERE key = ?", (f"connect.run.{request.run_id}",)
            ).fetchone()["value"]
        )
        called.append({k: v[1] for k, v in run.table(conn, started["links"]).items()})

    await team.say(Caller(team.home, act), "ben", team.chat("ben"))
    lines = shown[0].splitlines()
    listed = {
        line.split("(")[0]: lines[n + 1]
        for n, line in enumerate(lines)
        if "__" in line.split("(")[0] and n + 1 < len(lines) and lines[n + 1].startswith("  #")
    }
    return listed, called[0]


async def test_every_name_that_is_shown_can_be_called(
    team: Team, second: Standin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`whoami` of `my--notes` and `notes__whoami` of `my` get one Python name. All tools of `my`
    are off, so `find_tools` does not count them, and the program does."""
    await ready(team, "shared")
    await team.connect("shared", name="my--notes")
    team.allow("add_note")
    tools = second._tools
    monkeypatch.setattr(
        second, "_tools", lambda: [{**t, "name": f"notes__{t['name']}"} for t in tools()]
    )
    team.service = second
    await team.connect("shared", name="my")
    with team.home.db.tx() as tx:
        tx.execute(
            "UPDATE connection_tools SET policy = 'off' WHERE connection_id = ?", (team.link,)
        )
    listed, called = await _names(team)
    assert "my__notes__add_note" in listed
    assert set(listed) <= set(called), set(listed) - set(called)
