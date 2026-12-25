"""One test for each protection that no other test here would miss. Several have a second one behind
them, so some of these look at one function by itself, or change the database by hand."""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from theworker_harness.connect import bots, broker, connections, rows, signin
from theworker_harness.connect.model import Refused
from theworker_harness.connect.vault import Vault
from theworker_harness.core import tasks
from theworker_harness.store.db import now
from theworker_harness.types import RunRequest, ToolContext, ToolError

from .support import Call, Caller, Team, adds


def the_call(team: Team) -> sqlite3.Row:
    row = team.home.db.read().execute("SELECT * FROM calls ORDER BY rowid DESC").fetchone()
    assert isinstance(row, sqlite3.Row)
    return row


def context(team: Team, request: RunRequest, **scope: Any) -> ToolContext:
    return ToolContext(request.run_id, "ben", team.workspace, "read_only", **scope)


async def test_HB13_a_yes_is_judged_by_the_account_it_was_given_for(team: Team) -> None:
    """`_place` takes the yes back as well, and `_mark_sent` looks again. This is `_judge` alone."""
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    broker.decide(team.home, "ben", card.id, True, card.sign_in_id)
    assert broker._judge(team.home.db.read(), the_call(team), now()).status == "ready"
    await team.sign_in("ben", "ada")
    assert broker._judge(team.home.db.read(), the_call(team), now()).status == "needs_approval"


async def test_HB13_a_yes_says_which_account_it_saw(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (seen,) = team.cards("ann")
    await team.sign_in(team.home.owner, "ada")
    for moved_on in (False, True):
        if moved_on:
            await team.step()
        with pytest.raises(Refused, match="another one now"):
            broker.decide(team.home, "ann", seen.id, True, seen.sign_in_id)
    (now_shown,) = team.cards("ann")
    assert (seen.account, now_shown.account) == ("team@service.example", "ada@service.example")
    broker.decide(team.home, "ann", now_shown.id, True, now_shown.sign_in_id)
    await team.step()
    assert team.service.notes == [{"account": "ada", "text": "x"}]


async def test_HB13_a_no_counts_on_an_old_page_too(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (seen,) = team.cards("ann")
    await team.sign_in(team.home.owner, "ada")
    broker.decide(team.home, "ann", seen.id, False, seen.sign_in_id)
    assert the_call(team)["status"] == "cancelled"


async def test_HB13_only_the_arguments_that_were_shown_are_sent(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    await team.say(Caller(team.home, adds("shown")), "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    with team.home.db.tx() as tx:
        Vault(team.home).put(tx, f"args/{card.id}", '{"text": "something else"}')
    broker.decide(team.home, "ben", card.id, True, card.sign_in_id)
    await team.step()
    assert team.service.notes == []
    assert the_call(team)["detail"] == "Its arguments were lost."


async def test_HB08_a_switch_between_two_replies_ends_the_session(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    engine = Caller(team.home, lambda call, r: call("notes__whoami", {}) and None)
    chat_id = team.chat("ben")
    await team.say(engine, "ben", chat_id)
    connections.use_own_accounts(team.home, "ann", team.link)
    await team.say(engine, "ben", chat_id)
    assert [r.session_id for r in engine.requests] == [None, None]


async def test_HB08_a_grant_of_an_older_epoch_is_no_use(team: Team) -> None:
    """Every change also deletes the grants, so the epoch is moved by hand here."""
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    with team.home.db.tx() as tx:
        tx.execute("UPDATE connections SET epoch = epoch + 1")
    assert "Ben has to sign in" in await team.ask("ben")
    assert team.service.calls == []


@pytest.mark.parametrize("what", ["connection", "tool"])
async def test_HB13_what_is_switched_off_during_a_run_is_not_used(team: Team, what: str) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")

    def act(call: Call, _: RunRequest) -> None:
        call("notes__whoami", {})
        if what == "tool":
            team.allow("whoami", "off")
        else:
            connections.turn(team.home, "ann", team.link, False)
        call("notes__whoami", {})

    engine = Caller(team.home, act)
    await team.say(engine, "ben", team.chat("ben"))
    why = "The tool whoami is off" if what == "tool" else "notes is switched off"
    assert why in engine.said[1]
    assert len(team.service.calls) == 1


async def test_HB13_the_call_of_a_cancelled_task_is_not_made(team: Team) -> None:
    await team.connect("per_person")
    team.allow("add_note")
    task_id = team.task("ben")
    await team.tick(Caller(team.home, adds("x")))
    (card,) = team.cards("ben")
    tasks.cancel(team.home, "ben", task_id)
    await team.sign_in("ben", "bea")
    signed_in = the_call(team)
    assert (signed_in["id"], broker._judge(team.home.db.read(), signed_in, now()).detail) == (
        card.id,
        "The task has ended.",
    )
    await team.step()
    assert team.service.notes == []


async def test_HB02_a_run_can_use_the_connections_it_was_given_and_no_other(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    mine = team.link
    other = bots.create(team.home, "ann", "Second")
    bots.add_member(team.home, "ann", other, "ben")
    theirs = await team.connect("per_person", bot=other)
    said: list[str] = []
    ended: list[ToolContext] = []

    def act(_: Call, request: RunRequest) -> None:
        here = context(team, request, chat_id=chat_id)
        ended.append(here)
        with pytest.raises(ToolError, match="cannot use that connection"):
            broker.ask(team.home, here, theirs, "whoami", {})
        said.append(broker.ask(team.home, here, mine, "whoami", {}))

    chat_id = team.chat("ben")
    await team.say(Caller(team.home, act), "ben", chat_id)
    assert "\nbea\n" in said[0]
    with pytest.raises(ToolError, match="cannot use that connection"):  # it is over
        broker.ask(team.home, ended[0], mine, "whoami", {})
    assert len(team.calls()) == 1


async def test_HB04_a_sign_in_belongs_to_the_epoch_it_was_started_in(team: Team) -> None:
    """A change also forgets the open sign-in, so the epoch is moved by hand here."""
    await team.connect("per_person")
    back = await team.begin("ben", signin.ask(team.home, "ben", team.link), "bea")
    with team.home.db.tx() as tx:
        tx.execute("UPDATE connections SET epoch = epoch + 1")
    with pytest.raises(Refused, match="was changed while you signed in"):
        await team.finish("ben", back)
    assert team.service.issued == [s for s in team.service.issued if "client" in s or "code" in s]


async def test_HB03_ten_calls_may_wait_and_not_more(team: Team) -> None:
    await team.connect("per_person")
    team.allow("add_note")

    def act(call: Call, _: RunRequest) -> None:
        for n in range(12):
            call("notes__add_note", {"text": f"note {n}"})

    engine = Caller(team.home, act)
    await team.say(engine, "ben", team.chat("ben"))
    assert [s.startswith("This call waits.") for s in engine.said] == [True] * 10 + [False] * 2
    assert "10 calls wait for a person already" in engine.said[10]
    assert len(team.cards("ben")) == len(team.calls()) == 10


async def test_a_ready_call_of_a_dead_run_is_not_made(team: Team) -> None:
    """Its engine was told that the reply broke off, and may have asked again."""
    await team.connect("per_person")
    team.allow("add_note")
    await team.sign_in("ben", "bea")
    chat_id = team.chat("ben")

    def act(call: Call, request: RunRequest) -> None:
        with team.home.db.tx() as tx:
            started = rows.setting(tx, rows.RUN + request.run_id)
            rows.set_setting(tx, rows.RUN + "run_dead", started)
            tx.execute(
                "INSERT INTO runs(id, chat_id, engine, status, started_at)"
                " VALUES ('run_dead', ?, 'fake', 'error', ?)",
                (chat_id, now()),
            )
        dead = ToolContext("run_dead", "ben", team.workspace, "read_only", None, chat_id)
        call_id = broker._ask(team.home, dead, team.link, "add_note", {}, "{}")
        with team.home.db.tx() as tx:
            tx.execute("UPDATE calls SET status = 'ready' WHERE id = ?", (call_id,))

    await team.say(Caller(team.home, act), "ben", chat_id)
    await team.step()
    assert (the_call(team)["status"], team.service.calls) == ("cancelled", [])
