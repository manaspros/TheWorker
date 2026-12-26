"""Review 4, third round: each rule of the second round at the places beside the shown case."""

from __future__ import annotations

import asyncio
import itertools
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from theworker_harness.codemode import run, signatures, store
from theworker_harness.connect import broker, connections
from theworker_harness.connect.model import Refused
from theworker_harness.core import links, work
from theworker_harness.home import Home

from ..codemode.support import WRITE_TWICE, go_on, programs, ready, runs, texts, yes
from ..codemode.test_crash import kill, start
from ..codemode.test_rules import UNSAVED
from ..connect.support import Call, Caller, Team

WORKER = Path(__file__).with_name("worker.py")


async def _due(team: Team, code: str = WRITE_TWICE) -> Caller:
    engine = Caller(team.home, runs(code))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    await broker.step(team.home)
    return engine


# "after the dump" is not one of them: a program that goes on passes that place earlier too.
@pytest.mark.parametrize("place", [p for p in UNSAVED if p != "after the dump"])
async def test_a_card_of_a_program_that_goes_on_counts_only_when_it_is_saved(
    team: Team, place: str
) -> None:
    """As in `test_rules`, at the second write: the run has ended, and the harness carries it."""
    await ready(team)
    engine = await _due(team)
    kill(await asyncio.to_thread(start, team, place))
    (card,) = team.cards("ann")
    with pytest.raises(Refused):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    team.allow("add_note")  # now it would need nobody
    await broker.step(team.home)
    await broker.step(team.home, datetime.now(UTC) + timedelta(minutes=10))
    assert texts(team) == ["first of team"]
    with team.home.db.tx() as tx:
        tx.execute("UPDATE programs SET alive_at = '2000' WHERE ended_at IS NULL")
    await go_on(team, engine)
    await go_on(team, engine)
    assert team.cards("ann") == []
    assert texts(team) == ["first of team"]
    assert "not made" in engine.requests[-1].prompt


async def test_a_sign_in_does_not_send_the_call_of_a_program_that_was_not_saved(team: Team) -> None:
    """The case of `test_rules` looks at the notes. But its program stops at `whoami`, its first
    call, so there is no note either way. This one looks at the calls."""
    await ready(team, "per_person", "whoami", "add_note")
    with team.home.db.tx() as tx:
        tx.execute("UPDATE sign_ins SET ended_at = '2000', ended_why = 'signed out'")
    place = "before the state is stored"
    kill(await asyncio.to_thread(start, team, place, team.chat("ben")))
    (card,) = team.cards("ben")
    assert card.tool == "whoami"
    await team.sign_in("ben", "bea", card.id)
    await broker.step(team.home, datetime.now(UTC) + timedelta(seconds=1))
    assert team.service.calls == []


@pytest.mark.parametrize("policy", ["allow", "ask"])
async def test_who_was_given_up_makes_no_call_and_leaves_no_card(
    team: Team, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    """The computer sleeps for longer than a program may be silent. Another process has ended it by
    the time its holder wakes, between two of its calls."""
    await ready(team)
    await _due(team)
    if policy == "allow":
        team.allow("add_note")
    ask = broker.program_ask

    def slept(*args: object, **more: object) -> str:
        program_id = programs(team)[0]["id"]
        with team.home.db.tx() as tx:
            tx.execute("UPDATE programs SET alive_at = '2000' WHERE id = ?", (program_id,))
        run._abandon(team.home, program_id)
        assert programs(team)[0]["status"] == "over"
        return ask(*args, **more)  # type: ignore[arg-type]

    monkeypatch.setattr(broker, "program_ask", slept)
    await links.programs_go_on(team.home)
    await broker.step(team.home)
    assert team.cards("ann") == []
    assert texts(team) == ["first of team"]


@pytest.mark.parametrize("policy", ["allow", "ask"])
async def test_a_run_that_was_taken_away_makes_no_call_and_leaves_no_card(
    team: Team, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    """The same in its run: the lease ran out in the sleep, and the program was closed."""
    await ready(team)
    if policy == "allow":
        team.allow("add_note")
    ask = broker.program_ask

    def slept(*args: object, **more: object) -> str:
        with team.home.db.tx() as tx:
            tx.execute("UPDATE runs SET status = 'lost', ended_at = '2000'")
            store.close(tx, programs(team)[0]["id"])
        return ask(*args, **more)  # type: ignore[arg-type]

    monkeypatch.setattr(broker, "program_ask", slept)
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", team.chat("ben"))
    await broker.step(team.home)
    assert team.cards("ann") == []
    assert texts(team) == []


async def test_the_task_of_a_worker_that_died_is_taken_over_without_its_program(
    team: Team,
) -> None:
    """`core/holder.py`: the next worker has the task at once. The first one died with a card that
    nothing stands behind, and the second starts the same program again."""
    await ready(team)
    team.task("ben")
    child = subprocess.Popen(
        [sys.executable, str(WORKER), str(team.home.path), "before the state is stored"],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout is not None
    assert (await asyncio.to_thread(child.stdout.readline)).strip() == "reached"
    kill(child)
    (old,) = team.cards("ann")
    engine = Caller(team.home, runs(WRITE_TWICE))
    for _ in range(40):  # what the process had started ends a moment after it
        await team.tick(engine)
        if engine.requests:
            break
        await asyncio.sleep(0.25)
    assert engine.requests, "nobody took the task over"
    (card,) = team.cards("ann")
    assert card.id != old.id
    with pytest.raises(Refused):
        broker.decide(team.home, "ann", old.id, True, old.sign_in_id)
    yes(team)
    await broker.step(team.home)
    assert texts(team) == ["first of team"]


async def test_work_that_is_stopped_ends_a_program_in_its_reply(team: Team) -> None:
    await ready(team, "shared", "whoami")
    team.service.knobs.slow_s = 0.5
    engine = Caller(team.home, runs("for i in range(12):\n    notes__whoami()"))
    saying = asyncio.create_task(team.say(engine, "ben", team.chat("ben")))
    while len(team.service.calls) < 2:
        await asyncio.sleep(0.05)
    work.stop(team.home, team.home.owner)
    at_stop = len(team.service.calls)
    await asyncio.wait([saying], timeout=30)
    assert saying.done()
    await asyncio.sleep(2)
    assert len(team.service.calls) <= at_stop + 2


async def test_programs_have_ended_when_whoever_was_told_to_stop_returns(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`go_on` says that it returns once they have ended. On `worker stop`, `worker up` cancels it
    twice: `until_stopped` looks every 0.5 s, and the clockwork sees the same up to 1 s later."""
    await ready(team, "shared", "whoami")
    await _due(team, "notes__add_note(text='go')\nfor i in range(8):\n    notes__whoami()")
    team.service.knobs.slow_s = 0.5
    beat = run._beat

    def slowly(home: Home, program_id: str, ended: threading.Event) -> None:
        beat(home, program_id, ended)
        time.sleep(3)  # its last beat finds the database busy, and the program waits for it

    monkeypatch.setattr(run, "_beat", slowly)
    going = asyncio.create_task(links.programs_go_on(team.home))
    while len(team.service.calls) < 2:
        await asyncio.sleep(0.05)
    work.stop(team.home, team.home.owner)
    await asyncio.sleep(1)
    going.cancel()
    await asyncio.wait([going])
    left = [t.name for t in threading.enumerate() if t.name.endswith("(slowly)")]
    await asyncio.sleep(3)
    assert left == []


def test_no_two_tools_have_one_name() -> None:
    """A name is made from its tool alone, so this is all there is to a name that never changes
    its meaning: no other connection and tool may give the same."""
    parts = ["".join(p) for n in range(1, 5) for p in itertools.product("a-", repeat=n)]
    tools = ["".join(p) for n in range(1, 6) for p in itertools.product("a_-", repeat=n)]
    marked = signatures.python_name("a", "a-a")
    tools += [marked.removeprefix("a__"), marked, "A", "a.a", "ä", "a a", "1", "class", ""]
    names: dict[str, tuple[str, str]] = {}
    for one in itertools.product([p for p in parts if p[0] != "-"], tools):
        name = signatures.python_name(*one)
        assert name.isidentifier()
        assert names.setdefault(name, one) == one


@pytest.mark.parametrize("off", ["add_note", "add-note"])
async def test_a_saved_program_keeps_its_tools_when_others_come_and_go(
    team: Team, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    """It waits at its first call. Meanwhile a tool with a name like that of its own comes, or its
    own is switched off and the other one is there."""
    tools = team.service._tools

    def both() -> list[dict[str, object]]:
        note = next(t for t in tools() if t["name"] == "add_note")
        return [*tools(), {**note, "name": "add-note"}]

    await ready(team)
    engine = Caller(team.home, runs(WRITE_TWICE))
    await team.say(engine, "ben", team.chat("ben"))
    yes(team)
    monkeypatch.setattr(team.service, "_tools", both)
    await broker.step(team.home)
    await connections.refresh_tools(team.home, "ann", team.link)
    team.allow("add-note")
    team.allow("add_note")
    if off == "add_note":
        team.allow("add_note", "off")
    else:
        team.allow("add-note", "off")
    await go_on(team, engine)
    made = [c["tool"] for c in team.calls() if c["tool"] != "whoami" and c["status"] == "ok"]
    assert made == ["add_note"] * (1 if off == "add_note" else 2)


async def test_a_model_that_means_the_other_tool_is_told_apart_on_the_card(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both tools are on. Whatever name a program uses, the card says the service's own name, and
    `find_tools` says next to each marked name which tool it is."""
    tools = team.service._tools

    def both() -> list[dict[str, object]]:
        note = next(t for t in tools() if t["name"] == "add_note")
        return [*tools(), {**note, "name": "add-note", "description": "Add a note."}]

    monkeypatch.setattr(team.service, "_tools", both)
    await ready(team)
    shown: list[str] = []

    def act(call: Call, _: object) -> None:
        shown.append(call("find_tools", {"words": "note"}))
        call("run_code", {"code": "notes__add_note(text='x')"})

    connections.set_policy(
        team.home,
        "ann",
        team.link,
        "add-note",
        "ask",
        pin=next(
            t.pin for t in connections.tools(team.home, "ann", team.link) if t.tool == "add-note"
        ),
    )
    await team.say(Caller(team.home, act), "ben", team.chat("ben"))
    (card,) = team.cards("ann")
    assert card.tool == "add_note"
    marked = signatures.python_name("notes", "add-note")
    lines = shown[0].splitlines()
    at = next(n for n, line in enumerate(lines) if line.startswith(marked + "("))
    assert "add-note" in lines[at + 1], lines[at + 1]
