"""HM05: the harness is killed at each point. No call is made twice, no program goes on twice."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from theworker_harness.codemode import run
from theworker_harness.connect import broker

from ..connect.support import Caller, Team
from .support import WRITE_TWICE, go_on, log, programs, ready, runs, saved, texts, yes

WORKER = Path(__file__).with_name("crash_worker.py")
FIRST, SECOND = "first of team", "second of team"


def start(team: Team, place: str, *more: str) -> subprocess.Popen[str]:
    child = subprocess.Popen(
        [sys.executable, str(WORKER), str(team.home.path), place, *more],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout is not None
    assert child.stdout.readline().strip() == "reached", place
    return child


def kill(child: subprocess.Popen[str]) -> None:
    child.kill()
    child.wait(10)
    assert child.stdout is not None
    child.stdout.close()


async def killed_at(team: Team, place: str, *more: str) -> None:
    child = await asyncio.to_thread(start, team, place, *more)
    kill(child)


async def settle(team: Team, engine: Caller) -> None:
    """Long after: what the dead process left is seen to be dead."""
    with team.home.db.tx() as tx:
        tx.execute("UPDATE programs SET alive_at = '2000' WHERE ended_at IS NULL")
    for _ in range(3):
        await broker.step(team.home, datetime.now(UTC) + timedelta(minutes=10))
        await go_on(team, engine)


async def approved(team: Team) -> Caller:
    """A program waits for its first write, the yes is given and the call made. The second write
    needs no yes, so that going on sends it at once."""
    await ready(team)
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    assert texts(team) == [FIRST]
    team.allow("add_note")
    return engine


@pytest.mark.parametrize(
    ("place", "notes", "last"),
    [
        ("before the claim", [FIRST, SECOND], None),  # nothing was taken, so it goes on
        ("after the claim", [FIRST], "done"),
        ("before the mark", [FIRST], "not made"),
        ("after the mark", [FIRST], "outcome unknown"),
        ("after the answer", [FIRST, SECOND], "outcome unknown"),
        ("after the result", [FIRST, SECOND], "done"),
        # The approved call is in the record, and the program has not gone on from it yet.
        ("after the record", [FIRST], "done"),
        ("before the report", [FIRST, SECOND], "done"),
        ("after the report", [FIRST, SECOND], None),
    ],
)
async def test_HM05_killed_while_a_program_goes_on(
    team: Team, place: str, notes: list[str], last: str | None
) -> None:
    engine = await approved(team)
    await killed_at(team, place)
    await settle(team, engine)

    assert texts(team) == notes
    assert programs(team)[0]["status"] == "over"
    assert saved(team) == []
    told = [r.prompt for r in engine.requests[1:]]
    assert len(told) == 1, told
    assert "run_code:" in told[0]
    if last is None:
        assert "between\nend" in told[0]
    else:
        assert "not started again" in told[0]
        assert log(team)[-1][1] == last


async def test_HM05_two_processes_cannot_both_go_on(team: Team) -> None:
    """Three processes and this one go for the same program at the same moment."""
    engine = await approved(team)
    others = [await asyncio.to_thread(start, team, "together") for _ in range(3)]
    Path(team.home.path, "go").touch()
    await run.go_on(team.home)
    for child in others:
        assert await asyncio.to_thread(child.wait, 60) == 0
    await settle(team, engine)

    assert texts(team) == [FIRST, SECOND]
    assert len(team.service.calls) == 3
    assert [tool for tool, _ in log(team)].count("notes__add_note") == 2
    assert len(engine.requests) == 2  # one report, from the one that went on


async def test_HM05_a_call_on_its_way_at_a_stop_is_unknown_and_not_sent_again(team: Team) -> None:
    engine = await approved(team)
    team.service.knobs.slow_s = 3
    job = asyncio.create_task(run.go_on(team.home))
    deadline = time.monotonic() + 30
    while len(team.service.notes) < 2:  # the service has it, and has not answered
        assert time.monotonic() < deadline
        await asyncio.sleep(0.05)
    started = time.monotonic()
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job

    assert time.monotonic() - started < 3
    assert programs(team)[0]["status"] == "over"
    assert log(team)[-1] == ("notes__add_note", "outcome unknown")
    assert team.calls()[-1]["status"] == "unknown"
    await settle(team, engine)
    assert texts(team) == [FIRST, SECOND]
    assert "Nobody knows whether the last call was done" in engine.requests[-1].prompt


@pytest.mark.parametrize(
    "place",
    [
        "before the mark",
        "after the mark",
        "before the state is stored",
        "after the state is stored",
    ],
)
async def test_HM05_killed_in_the_run_that_started_the_program(team: Team, place: str) -> None:
    await ready(team)
    chat_id = team.chat("ben")
    # The first call that is sent is the read, which needs no yes; the write after it pauses.
    await killed_at(team, place, chat_id)
    # What the sweeper does with a reply whose process died.
    with team.home.db.tx() as tx:
        tx.execute("UPDATE runs SET status = 'lost', ended_at = '2000' WHERE status = 'running'")
        tx.execute("DELETE FROM settings WHERE key LIKE 'chat.alive.%'")
    engine = Caller(team.home, lambda call, _: None)
    deadline = time.monotonic() + 20
    await settle(team, engine)
    assert time.monotonic() < deadline

    assert texts(team) == []
    assert len(team.service.calls) <= 1
    waiting = team.cards("ann")
    if place == "after the state is stored":
        assert programs(team)[0]["status"] == "waiting"
        yes(team)
        team.allow("add_note")
        await go_on(team, engine)
        assert texts(team) == [FIRST, SECOND]
        return
    assert programs(team)[0]["status"] == "over"
    if waiting:  # the call waits for a person, as any call of a run that died does
        yes(team)
        for _ in range(3):
            await go_on(team, engine)
        assert texts(team) == [FIRST]
    assert len([c for c in team.service.calls if c["tool"] == "whoami"]) <= 1
