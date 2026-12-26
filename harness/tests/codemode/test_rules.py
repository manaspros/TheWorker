"""What holds after the second review, each rule by itself."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from theworker_harness.codemode import run
from theworker_harness.connect import broker, connections
from theworker_harness.connect.model import Refused
from theworker_harness.core import links

from ..connect.standin import Standin
from ..connect.support import Caller, Team
from .support import WRITE_TWICE, go_on, programs, ready, runs, saved, texts, yes
from .test_crash import kill, start

# Between the card and the place in the program that it belongs to being saved.
UNSAVED = [
    "after the card",
    "after the dump",
    "before the state is stored",
    "while the state is stored",
]


@pytest.fixture
def second() -> Iterator[Standin]:
    server = Standin().start()
    yield server
    server.stop(wait=False)


def lost(team: Team) -> None:
    """What the sweeper does with a reply whose process died."""
    with team.home.db.tx() as tx:
        tx.execute("UPDATE runs SET status = 'lost', ended_at = '2000' WHERE status = 'running'")
        tx.execute("DELETE FROM settings WHERE key LIKE 'chat.alive.%'")


@pytest.mark.parametrize("swept", [False, True])
@pytest.mark.parametrize("place", UNSAVED)
async def test_HM05_a_card_without_a_saved_program_is_never_approved_or_made(
    team: Team, place: str, swept: bool
) -> None:
    await ready(team)
    chat_id = team.chat("ben")
    kill(await asyncio.to_thread(start, team, place, chat_id))
    if swept:
        lost(team)
    (card,) = team.cards("ann")
    with pytest.raises(Refused):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await broker.step(team.home)
    assert texts(team) == []
    lost(team)
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", chat_id, "Go")
    assert card.id not in [c.id for c in team.cards("ann")]  # withdrawn
    yes(team)
    await go_on(team, engine)
    assert texts(team) == ["first of team"]


@pytest.mark.parametrize("place", UNSAVED)
async def test_HM05_a_sign_in_does_not_send_the_call_of_a_program_that_was_not_saved(
    team: Team, place: str
) -> None:
    """A tool that asks nobody would be made as soon as the sign-in is there."""
    await ready(team, "per_person", "whoami", "add_note")
    with team.home.db.tx() as tx:
        tx.execute("UPDATE sign_ins SET ended_at = '2000', ended_why = 'signed out'")
    kill(await asyncio.to_thread(start, team, place, team.chat("ben")))
    (card,) = team.cards("ben")
    assert card.kind == "sign_in"
    await team.sign_in("ben", "bea", card.id)
    await broker.step(team.home, datetime.now(UTC) + timedelta(seconds=1))
    # The program stands at `whoami`, its first call: not even that one is made.
    assert team.service.calls == []
    lost(team)
    await links.programs_go_on(team.home)
    await broker.step(team.home)
    assert team.service.calls == []
    assert programs(team)[0]["status"] == "over"


async def test_HM06_nothing_a_program_read_is_told_after_that_service_changed(
    team: Team, second: Standin
) -> None:
    await ready(team, "shared", "whoami")
    notes, first = team.link, team.service
    team.service = second
    await team.connect("shared", name="more")
    await team.sign_in("ann", "team")
    team.link, team.service = notes, first
    code = "me = notes__whoami()\nmore__add_note(text='by ' + me)\nprint('kept:', me)"
    engine = Caller(team.home, runs(code))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    await links.programs_go_on(team.home)
    connections.use_own_accounts(team.home, "ann", notes)
    await team.step(engine)
    told = engine.requests[-1].prompt
    assert "by team" not in told
    assert "kept: team" not in told
    assert "What the program printed" in told
    assert "more__add_note: done" in told


@pytest.mark.parametrize("failing", ["after", "_ready", "more"])
async def test_HM05_only_the_harness_stopping_ends_a_program_that_goes_well(
    team: Team, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    await ready(team, "shared", "whoami")
    code = "notes__add_note(text='go')\nfor i in range(4):\n    notes__whoami()\nprint(4)"
    engine = Caller(team.home, runs(code))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    quick = Caller(team.home, runs("notes__add_note(text='quick')"))
    await team.say(quick, "cat", team.chat("cat"))
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await broker.step(team.home)
    team.service.knobs.slow_s = 0.5
    looks = [0]

    def busy(*_: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    def more() -> bool:
        busy()
        return True

    async def after() -> None:
        busy()

    real = run._ready

    def ready_(*args: object) -> object:
        looks[0] += 1
        if looks[0] > 1:
            busy()
        return real(*args)  # type: ignore[arg-type]

    if failing == "_ready":
        monkeypatch.setattr(run, "_ready", ready_)
    await run.go_on(
        team.home,
        after if failing == "after" else None,
        more if failing == "more" else (lambda: True),
    )
    assert [c["status"] for c in team.calls() if c["tool"] == "whoami"] == ["ok"] * 4


async def test_HM05_programs_run_on_threads_of_their_own_four_at_a_time(team: Team) -> None:
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
    await ready(team, "shared", "whoami")
    for _ in range(6):
        engine = Caller(team.home, runs("notes__add_note(text='x')\nnotes__whoami()"))
        await team.say(engine, "ben", team.chat("ben"))
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await broker.step(team.home)
    team.service.knobs.slow_s = 1.0
    going = asyncio.create_task(run.go_on(team.home))
    most = 0
    while not going.done():
        most = max(most, sum(p["status"] == "going" for p in programs(team)))
        started = time.monotonic()
        await asyncio.to_thread(lambda: None)
        assert time.monotonic() - started < 0.5  # the one shared thread stays free
        await asyncio.sleep(0.05)
    await going
    assert most == 4
    assert [p["status"] for p in programs(team)] == ["over"] * 6


@pytest.mark.parametrize("failing", ["_ready", "_continue"])
async def test_HM05_a_program_that_could_not_be_taken_is_taken_the_next_time(
    team: Team, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, failing: str
) -> None:
    await ready(team)
    engine = Caller(team.home, runs("notes__add_note(text='once')"))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)

    def busy(*_: object) -> None:
        raise sqlite3.OperationalError("database is locked, says PRIVATE")

    with monkeypatch.context() as broken:
        broken.setattr(run, failing, busy)
        await links.programs_go_on(team.home)
    assert programs(team)[0]["status"] == "waiting"
    assert "OperationalError" in caplog.text  # the kind of what went wrong, and no more
    assert "PRIVATE" not in caplog.text

    await go_on(team, engine)
    assert programs(team)[0]["status"] == "over"
    assert texts(team) == ["once"]


async def test_HM05_only_who_holds_a_program_can_end_it(team: Team) -> None:
    await ready(team)
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    program_id = programs(team)[0]["id"]
    with team.home.db.tx() as tx:
        tx.execute(
            "UPDATE programs SET status = 'going', alive_at = '2999' WHERE id = ?", (program_id,)
        )
        run._claim(tx, program_id)
    run._abandon(team.home, program_id, "another claim")
    run._abandon(team.home, program_id)  # and not by one who only sees it: it is alive
    run._safely(team.home, program_id, threading.Event())
    assert programs(team)[0]["status"] == "going"
    with team.home.db.tx() as tx:
        tx.execute("UPDATE programs SET alive_at = '2000' WHERE id = ?", (program_id,))
    run._abandon(team.home, program_id)
    assert programs(team)[0]["status"] == "over"
    assert saved(team) == []
