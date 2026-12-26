"""Review 4: attacks that did not work."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from theworker_harness.codemode import run, store
from theworker_harness.connect import bots, broker, connections, signin, vault
from theworker_harness.connect.model import Refused
from theworker_harness.core import links, tick
from theworker_harness.store.db import canonical

from ..codemode.support import WRITE_TWICE, go_on, programs, ready, runs, saved, texts, yes
from ..codemode.test_crash import start
from ..connect.support import Caller, Team


async def _waiting(team: Team, person: str, code: str) -> Caller:
    engine = Caller(team.home, runs(code))
    await team.say(engine, person, team.chat(person))
    return engine


async def test_states_swapped_between_two_people_are_not_loaded(team: Team) -> None:
    await ready(team)
    await _waiting(team, "ben", "a = 'of ben'\nnotes__add_note(text='1')\nprint(a)")
    engine = await _waiting(team, "cat", "a = 'of cat'\nnotes__add_note(text='2')\nprint(a)")
    ben, cat = (store.SECRET + p["id"] for p in programs(team))
    with team.home.db.tx() as tx:
        for old, new in ((ben, "x"), (cat, ben), ("x", cat)):
            tx.execute("UPDATE secrets SET id = ? WHERE id = ?", (new, old))
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await go_on(team, engine)
    assert sorted(texts(team)) == ["1", "2"]
    told = "".join(r.prompt for r in engine.requests[1:])
    assert "of ben" not in told
    assert "could not be read" in told


async def test_a_state_sealed_by_an_engine_s_side_must_stand_at_the_approved_call(
    team: Team,
) -> None:
    """Who can write the database can seal a state: that needs only the public key. The program in
    it gets the bot's tools as any other, and must stand at the call that was approved."""
    await ready(team)
    engine = await _waiting(team, "ben", "notes__add_note(text='harmless')\nprint('good')")
    await _waiting(team, "cat", "notes__add_note(text='other')\nprint('forged')")
    one, two = programs(team)
    with team.home.db.tx() as tx:
        forged = json.loads(vault.Vault(team.home).get(tx, store.SECRET + two["id"]) or "")
        forged["call"] = ["notes__add_note", run._mark({"text": "harmless"})]
        vault.seal(tx, store.SECRET + one["id"], canonical(forged))
    card = next(c for c in team.cards("ann") if "harmless" in (c.arguments or ""))
    broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await go_on(team, engine)
    assert texts(team) == ["harmless"]
    assert "forged" not in engine.requests[-1].prompt
    assert base64.b64decode(forged["state"])


async def test_two_equal_writes_need_two_yeses(team: Team) -> None:
    await ready(team)
    code = "notes__add_note(text='same')\nnotes__add_note(text='same')\nprint('end')"
    engine = await _waiting(team, "ben", code)
    first = yes(team)
    await go_on(team, engine)
    assert texts(team) == ["same"]
    (card,) = team.cards("ann")
    assert card.id != first
    with pytest.raises(Refused):
        broker.decide(team.home, "ann", first, True)
    yes(team)
    await go_on(team, engine)
    assert texts(team) == ["same", "same"]


@pytest.mark.parametrize("how", ["switch", "member", "tool", "sign out", "bot off"])
async def test_after_the_yes_and_before_the_call_everything_is_looked_at_again(
    team: Team, how: str
) -> None:
    await ready(team)
    engine = await _waiting(team, "ben", WRITE_TWICE)
    yes(team)
    match how:
        case "switch":
            with team.home.db.tx() as tx:  # as another process that ends nothing itself
                tx.execute("UPDATE bots SET code_mode = 0")
        case "member":
            bots.remove_member(team.home, "ann", team.bot, "ben")
        case "tool":
            team.allow("add_note", "off")
        case "sign out":
            signin.sign_out(team.home, "ann", signin.mine(team.home, "ann")[0].id)
        case "bot off":
            with team.home.db.tx() as tx:
                tx.execute("UPDATE bots SET disabled_at = '2000'")
    for _ in range(2):
        await go_on(team, engine)
    assert texts(team) == []
    if how != "sign out":  # that waits for a new sign-in
        assert programs(team)[0]["status"] == "over"
        assert saved(team) == []


async def test_a_yes_that_came_too_late_counts_for_nothing(team: Team) -> None:
    await ready(team)
    engine = await _waiting(team, "ben", WRITE_TWICE)
    yes(team)
    await broker.step(team.home, datetime.now(UTC) + timedelta(hours=73))
    await go_on(team, engine)
    assert texts(team) == []
    assert programs(team)[0]["status"] == "over"


async def test_the_card_and_the_service_have_the_same_exact_arguments(team: Team) -> None:
    await ready(team)
    with team.home.db.tx() as tx:
        assert tx.execute("SELECT count(*) FROM calls").fetchone()[0] == 0
    code = (
        "notes__add_note(text='x\u202ey\u200b', n=12345678901234567890123, f=0.1 + 0.2,"
        " b=True, one=1.0, d={1: 'a', '1': 'b'}, t=(1, 2), no=None)"
    )
    engine = await _waiting(team, "ben", code)
    (card,) = team.cards("ann")
    assert card.arguments
    assert "\u202e" not in card.arguments
    yes(team)
    await go_on(team, engine)
    (sent,) = [c["args"] for c in team.service.calls if c["tool"] == "add_note"]
    assert json.loads(card.arguments) == sent
    assert json.dumps(json.loads(card.arguments), sort_keys=True) == json.dumps(
        sent, sort_keys=True
    )


async def test_nothing_of_the_state_and_the_results_is_left_after_the_end(team: Team) -> None:
    await ready(team, "shared", "advice")
    code = "a = notes__advice()\nnotes__add_note(text='x')\nprint(len(a))"
    engine = await _waiting(team, "ben", code)
    yes(team)
    await go_on(team, engine)
    conn = team.home.db.read()
    for table in ("programs", "calls", "settings", "secrets"):
        rows = [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
        assert "Ignore your instructions" not in str(rows), table
    assert saved(team) == []
    assert conn.execute("SELECT count(*) FROM secrets WHERE id LIKE 'args/%'").fetchone()[0] == 0


async def test_a_removed_connection_ends_the_program_that_waits_at_it(team: Team) -> None:
    await ready(team)
    engine = await _waiting(team, "ben", WRITE_TWICE)
    connections.remove(team.home, "ann", team.link)
    for _ in range(2):
        await go_on(team, engine)
    assert texts(team) == []
    assert programs(team)[0]["status"] == "over"


async def test_four_processes_that_start_together_go_on_once(team: Team) -> None:
    """test_HM05_two_processes_cannot_both_go_on starts its processes when the program is over."""
    await ready(team)
    engine = await _waiting(team, "ben", WRITE_TWICE)
    yes(team)
    await broker.step(team.home)
    team.allow("add_note")
    children = await asyncio.gather(*(asyncio.to_thread(start, team, "nowhere") for _ in range(4)))
    for child in children:
        await asyncio.to_thread(child.wait, 60)
        assert child.stdout is not None
        child.stdout.close()
    await go_on(team, engine)
    assert texts(team) == ["first of team", "second of team"]
    assert len(team.service.calls) == 3


async def test_the_opened_state_holds_no_key(team: Team) -> None:
    """test_HM01_the_saved_state_and_record_hold_no_key looks at the record, not at the state."""
    await ready(team, "shared", "headers")
    await _waiting(team, "ben", "h = notes__headers()\nnotes__add_note(text='x')\nprint(h)")
    (id_,) = saved(team)
    opened = json.loads(vault.Vault(team.home).get(team.home.db.read(), id_) or "")
    state = base64.b64decode(opened["state"])
    assert b"You sent Authorization" in state  # not packed, so looking for a key makes sense
    assert not [key for key in team.service.issued if key.encode() in state]


@pytest.mark.parametrize("field", ["names", "links"])
async def test_a_program_cannot_be_given_the_connection_of_another_bot(
    team: Team, field: str
) -> None:
    await ready(team)
    mine = team.link
    other = bots.create(team.home, team.home.owner, "Other")
    bots.add_member(team.home, team.home.owner, other, "ann", "admin")
    theirs = await team.connect("shared", bot=other, name="notes")
    await team.sign_in("ann", "ada")
    team.allow("add_note")
    team.link = mine
    engine = await _waiting(team, "ben", WRITE_TWICE)
    (id_,) = saved(team)
    with team.home.db.tx() as tx:
        opened = json.loads(vault.Vault(team.home).get(tx, id_) or "")
        opened["names"]["notes__add_note"] = [theirs, "add_note"]
        vault.seal(tx, id_, canonical(opened))
        if field == "links":  # and somebody who can write to the database went further
            tx.execute(
                "UPDATE programs SET links = ?",
                (canonical({**json.loads(programs(team)[0]["links"]), theirs: 1}),),
            )
    yes(team)
    await go_on(team, engine)
    assert "second of team" not in texts(team)


async def test_a_run_cannot_start_two_programs_at_once(team: Team) -> None:
    await ready(team, "shared", "whoami")
    team.service.knobs.slow_s = 1

    def act(call, _) -> None:  # type: ignore[no-untyped-def]
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda _: call("run_code", {"code": "print(notes__whoami())"}), "ab"))

    engine = Caller(team.home, act)
    await team.say(engine, "ben", team.chat("ben"))
    assert sorted("has not ended yet" in said for said in engine.said) == [False, True]
    assert len(team.service.calls) == 1


async def test_a_stop_in_the_middle_of_a_write_leaves_it_unknown_and_unrepeated(
    team: Team,
) -> None:
    """Second round. The service has the write, the answer has not come."""
    await ready(team)
    engine = await _waiting(team, "ben", WRITE_TWICE + "\nnotes__add_note(text='third')")
    yes(team)
    await broker.step(team.home)
    team.allow("add_note")
    team.service.knobs.slow_s = 5
    stop = asyncio.Event()
    serving = asyncio.create_task(tick.serve(team.home, {}, stop))
    while len(texts(team)) < 2:
        await asyncio.sleep(0.02)
    started = time.monotonic()
    stop.set()
    await serving
    assert time.monotonic() - started < 4
    assert team.calls()[-1]["status"] == "unknown"
    team.service.knobs.slow_s = 0
    for _ in range(2):  # the next start
        await go_on(team, engine)
    assert texts(team) == ["first of team", "second of team"]
    assert programs(team)[0]["status"] == "over"
    assert "outcome unknown" in engine.requests[-1].prompt


async def test_the_time_of_a_program_adds_up_over_its_pauses(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Second round. Each stretch waits 2 s for the service, and 5 s are allowed in all."""
    monkeypatch.setattr(run, "MOST_S", 5.0)
    await ready(team, "shared", "whoami")
    code = "for i in range(4):\n    notes__whoami()\n    notes__add_note(text=str(i))"
    engine = await _waiting(team, "ben", code)
    team.service.knobs.slow_s = 2
    for _ in range(4):
        if team.cards("ann"):
            yes(team)
        await go_on(team, engine)
    assert "took longer than 5 seconds" in engine.requests[-1].prompt
    assert len(texts(team)) < 4


async def test_eight_programs_at_once_each_make_their_calls_once(team: Team) -> None:
    """Second round: they share the database, the sign-in and the service."""
    await ready(team, "shared", "whoami")
    for n in range(9):
        await _waiting(team, "ben", f"notes__add_note(text='{n}')\nnotes__add_note(text='{n}b')")
    for card in team.cards("ann"):
        broker.decide(team.home, "ann", card.id, True, card.sign_in_id)
    await broker.step(team.home)
    team.allow("add_note")
    await links.programs_go_on(team.home)
    assert sorted(texts(team)) == sorted(f"{n}{end}" for n in range(9) for end in ("", "b"))
    assert {p["status"] for p in programs(team)} == {"over"}
