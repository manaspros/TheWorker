"""One request, one call (R15): lost answers, killed processes, and everything at random."""

from __future__ import annotations

import asyncio
import json
import random
import subprocess
import sys
import threading
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from theworker_harness.connect import bots, broker, connections, signin
from theworker_harness.connect.model import ConnectError
from theworker_harness.connect.signin import ask_shared, mine, revoke_ended
from theworker_harness.core import chat
from theworker_harness.core.errors import CoreError
from theworker_harness.store.db import parse_time

from .support import Caller, Team, adds

WORKER = Path(__file__).with_name("crash_worker.py")
LATER = timedelta(minutes=10)


async def cleared(team: Team) -> tuple[Caller, str]:
    """A write that waited for Ben's sign-in and may now be made."""
    await team.connect("per_person")
    team.allow("add_note")
    engine = Caller(team.home, adds("once"))
    await team.say(engine, "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    await team.sign_in("ben", "bea", card.id)
    return engine, card.id


def start(team: Team, place: str, *more: str) -> subprocess.Popen[str]:
    child = subprocess.Popen(
        [sys.executable, str(WORKER), str(team.home.path), place, *more],
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout is not None
    assert child.stdout.readline().strip() == "reached"
    return child


def kill(child: subprocess.Popen[str]) -> None:
    child.kill()
    child.wait(10)
    assert child.stdout is not None
    child.stdout.close()


@pytest.mark.parametrize(
    ("place", "notes", "status"),
    [
        ("before the mark", 1, "ok"),  # nothing had been sent, so it is made now
        ("after the mark", 0, "unknown"),  # nobody can know that it had not left yet
        ("after the answer", 1, "unknown"),
    ],
)
async def test_HB14_killed_around_the_send(team: Team, place: str, notes: int, status: str) -> None:
    engine, call_id = await cleared(team)
    child = await asyncio.to_thread(start, team, place)
    kill(child)
    for _ in range(2):
        await broker.step(team.home, datetime.now(UTC) + LATER)
    await team.step(engine)
    assert len(team.service.notes) == notes
    (call,) = team.calls()
    assert (call["id"], call["status"]) == (call_id, status)
    said = engine.requests[-1].prompt
    assert ("not known whether the service did this" in said) == (status == "unknown")


async def test_HB14_killed_while_the_service_works(team: Team) -> None:
    engine, _ = await cleared(team)
    team.service.knobs.lose = "hang"
    child = await asyncio.to_thread(start, team, "nowhere")
    deadline = time.monotonic() + 10
    while not team.service.notes:
        assert time.monotonic() < deadline
        await asyncio.sleep(0.05)
    kill(child)
    team.service.knobs.lose = None
    await broker.step(team.home)  # another worker may still have it: too early to say
    assert team.calls()[0]["status"] == "sent"
    await broker.step(team.home, datetime.now(UTC) + LATER)
    await team.step(engine)
    assert team.calls()[0]["status"] == "unknown"
    assert len(team.service.notes) == 1


async def test_HB03_killed_between_the_service_and_the_note(team: Team) -> None:
    """The service has given the tokens, and the process dies before it notes the sign-in. The
    browser loads the same address again."""
    await team.connect("per_person")
    team.allow("add_note")
    engine = Caller(team.home, adds("once"))
    await team.say(engine, "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    back = await team.begin("ben", card.id, "bea")
    kill(await asyncio.to_thread(start, team, "before the sign-in is noted", back))
    assert mine(team.home, "ben") == []
    await team.step(engine)
    assert team.service.notes == []

    await team.finish("ben", back)
    child = await asyncio.to_thread(start, team, "nowhere")
    assert child.wait(20) == 0
    kill(child)
    await team.step(engine)
    assert len(team.service.notes) == 1
    assert (await team.finish("ben", back)).repeated


@pytest.mark.parametrize("how", ["stream", "500"])
@pytest.mark.parametrize("waited", [True, False])
async def test_HB14_a_lost_answer_is_not_sent_again(team: Team, how: str, waited: bool) -> None:
    team.service.knobs.lose = how
    if waited:
        engine, _ = await cleared(team)
        await team.step(engine)
        said = engine.requests[-1].prompt
    else:
        await team.connect("per_person")
        team.allow("add_note")
        await team.sign_in("ben", "bea")
        said = await team.ask("ben", "add_note", {"text": "once"})
    assert "Do not repeat it" in said.replace("\n", " ")
    for _ in range(2):
        await broker.step(team.home, datetime.now(UTC) + LATER)
    assert len(team.service.notes) == 1
    assert [c["status"] for c in team.calls()] == ["unknown"]


async def test_HB14_a_service_that_is_down_was_not_called(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    team.service.stop()
    said = await team.ask("ben")
    assert "This call was not made" in said
    assert [c["status"] for c in team.calls()] == ["error"]


async def test_HB14_a_reply_that_is_stopped_leaves_no_open_call(team: Team) -> None:
    await team.connect("shared")
    team.allow("add_note")
    await team.sign_in("ann", "team")
    team.service.knobs.slow_s = 5
    engine = Caller(team.home, adds("once"))
    chat_id = team.chat("ben")
    reply = asyncio.create_task(team.say(engine, "ben", chat_id))
    while not team.service.notes:
        await asyncio.sleep(0.05)
    reply.cancel()
    await asyncio.gather(reply, return_exceptions=True)
    assert [c["status"] for c in team.calls()] == ["unknown"]
    await team.step(engine)
    assert len(engine.requests) == 1  # stopped by the person, so it does not go on by itself
    assert chat.messages(team.home, "ben", chat_id)[-1].role == "harness"


async def test_HB03_many_workers_make_a_waiting_call_once(team: Team) -> None:
    await cleared(team)
    team.service.knobs.slow_s = 0.2

    def work() -> None:
        asyncio.run(broker.step(team.home))

    workers = [threading.Thread(target=work) for _ in range(6)]
    for worker in workers:
        worker.start()
    while any(worker.is_alive() for worker in workers):
        await asyncio.sleep(0.05)
    assert len(team.service.notes) == 1
    assert [c["status"] for c in team.calls()] == ["ok"]


# --- At random ------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(4))
async def test_random_walk_keeps_R13_R14_R15(team: Team, seed: int) -> None:
    """Sign in, switch, remove, revoke, approve and call in any order. After each step, what the
    service saw must fit what the setting said."""
    chance = random.Random(seed)
    await team.connect("per_person")
    team.allow("add_note")
    people = ("ann", "ben", "cat")

    def member() -> str:
        found = {m.person for m in bots.members(team.home, "ann", team.bot)}
        return chance.choice([person for person in people if person in found])

    engine = Caller(
        team.home,
        lambda call, r: call("notes__add_note", {"text": r.prompt}) if " " not in r.prompt else "",
    )
    chats = {person: team.chat(person) for person in people}
    number = 0

    async def signs_in() -> None:
        person = member()
        found = [c for c in team.cards(person) if c.kind == "sign_in"]
        shared = connections.get(team.home, "ann", team.link).mode == "shared"
        account = "team" if shared else f"{person}{chance.randrange(2)}"
        await team.sign_in(person, account, found[0].id if found else None)

    async def switches() -> None:
        if connections.get(team.home, "ann", team.link).mode == "shared":
            connections.use_own_accounts(team.home, "ann", team.link)
        else:
            back = await team.begin("ann", ask_shared(team.home, "ann", team.link), "team")
            if chance.random() < 0.7:
                await team.finish("ann", back)

    async def comes_or_goes() -> None:
        person = chance.choice(("ben", "cat"))
        if person in {m.person for m in bots.members(team.home, "ann", team.bot)}:
            bots.remove_member(team.home, "ann", team.bot, person)
        else:
            bots.add_member(team.home, "ann", team.bot, person)

    async def asks() -> None:
        nonlocal number
        number += 1
        person = member() if chance.random() < 0.9 else chance.choice(people)
        await team.say(engine, person, chats[person], f"note-{number}")

    async def answers() -> None:
        for person in people:
            for card in team.cards(person):
                if card.kind == "approve":
                    yes = chance.random() < 0.8
                    broker.decide(team.home, person, card.id, yes, card.sign_in_id)
                elif card.kind == "allow":
                    signin.allow(team.home, person, card.id)

    async def ends() -> None:
        found = mine(team.home, chance.choice(people))
        if found and chance.random() < 0.5:
            signin.sign_out(team.home, found[0].made_by, found[0].id)
        else:
            team.service.end()

    async def sets_a_policy() -> None:
        tools = connections.tools(team.home, "ann", team.link)
        off = next(t.policy for t in tools if t.tool == "add_note") == "off"
        team.allow("add_note", "allow" if off else chance.choice(("allow", "ask", "off")))

    often = [signs_in, signs_in, asks, asks, answers, answers]
    moves = [*often, *often, switches, comes_or_goes, ends, sets_a_policy]
    for _ in range(35):
        with suppress(ConnectError, CoreError):  # refused, which is an answer
            await chance.choice(moves)()
        await team.step(engine)
        check(team)
    assert team.service.calls, "the walk never got as far as a call"
    await revoke_ended(team.home)
    live = team.home.db.read().execute("SELECT count(*) FROM sign_ins WHERE ended_at IS NULL")
    held = team.home.db.read().execute("SELECT count(*) FROM secrets WHERE id LIKE '%/tokens/%'")
    assert live.fetchone()[0] == held.fetchone()[0]


def check(team: Team) -> None:
    conn = team.home.db.read()
    texts = [note["text"] for note in team.service.notes]
    assert len(set(texts)) == len(texts), "a write was made twice"
    sign_ins = {r["id"]: r for r in conn.execute("SELECT * FROM sign_ins").fetchall()}
    by_text = {json.loads(c["args_shown"])["text"]: c for c in team.calls()}
    for note in team.service.notes:
        call = by_text[note["text"]]
        used = sign_ins[call["sign_in_id"]]
        owner = f"bot:{team.bot}" if call["mode"] == "shared" else f"person:{call['actor']}"
        assert used["principal"] == owner
        assert used["account"] == f"{note['account']}@service.example"
        assert parse_time(used["made_at"]) <= parse_time(call["sent_at"])
        assert used["ended_at"] is None or call["sent_at"] <= used["ended_at"]
        assert call["status"] == "ok"
    for text, call in by_text.items():
        if call["status"] == "ok":
            assert text in texts
        if call["sent_at"] is None:
            assert text not in texts
