"""Whose account a call uses, and what it waits for."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from theworker_harness.connect import bots, broker, connections, signin
from theworker_harness.connect.model import ClientApp, NeedsApp, NotFound, Refused
from theworker_harness.connect.signin import allow, ask_shared, mine, revoke_ended
from theworker_harness.context.messages import ToolCall
from theworker_harness.core import chat, clock, tasks
from theworker_harness.core.errors import NotFound as CoreNotFound
from theworker_harness.core.orchestrate import Part, split
from theworker_harness.engines import registry
from theworker_harness.native.engine import RESULT_CHARS
from theworker_harness.native.models import Scripted
from theworker_harness.types import RunRequest

from .support import BASE, DONE, Call, Caller, Clock, Team, adds, check_rules


async def test_HB01_shared_one_sign_in_serves_two_members_and_names_each(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")

    assert "\nteam\n" in await team.ask("ben")
    assert "\nteam\n" in await team.ask("cat")

    assert [(c["actor"], c["status"]) for c in team.calls()] == [("ben", "ok"), ("cat", "ok")]
    assert len({c["sign_in_id"] for c in team.calls()}) == 1


async def test_HB02_per_person_each_uses_only_their_own(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    await team.sign_in("cat", "ada")

    assert "\nbea\n" in await team.ask("ben", args={"account": "ada", "user_id": "person:cat"})
    assert "\nada\n" in await team.ask("cat")
    assert [c["account"] for c in team.service.calls] == ["bea", "ada"]


async def test_HB03_a_card_then_the_stored_call_once(team: Team) -> None:
    await team.connect("per_person")
    team.allow("add_note")
    engine = Caller(team.home, adds("for the team"))
    chat_id = team.chat("ben")
    await team.say(engine, "ben", chat_id)

    assert "This call waits. Ben has to sign in to notes first." in engine.said[0]
    (card,) = team.cards("ben")
    assert (card.kind, card.tool, card.chat_id) == ("sign_in", "add_note", chat_id)
    assert '"for the team"' in (card.arguments or "")
    assert team.cards("ann") == team.cards("cat") == []

    back = await team.begin("ben", card.id, "bea")
    assert not (await team.finish("ben", back)).repeated
    assert (await team.finish("ben", back)).repeated
    await team.step(engine)
    await team.step(engine)

    assert team.service.notes == [{"account": "bea", "text": "for the team"}]
    assert len(engine.requests) == 2  # the chat went on by itself, once
    assert "notes__add_note: From notes." in engine.requests[1].prompt


async def test_HB07_results_stay_with_the_person_and_the_chat(team: Team) -> None:
    await team.connect("per_person")
    team.allow("add_note")
    await team.sign_in("ben", "wynn")  # not only letters of a random id
    engine = Caller(team.home, adds("private to ben"))
    task_id = team.task("ben")
    await team.tick(engine)
    await team.ask("ben")
    other = Caller(team.home, lambda call, _: None)
    await team.say(other, "cat", team.chat("cat"))
    await team.say(other, "ben", team.chat("ben"))

    conn = team.home.db.read()
    assert conn.execute("SELECT count(*) FROM blobs").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM findings").fetchone()[0] == 0
    assert conn.execute("SELECT 1 FROM settings WHERE key LIKE 'connect.result.%'").fetchall() == []
    seen = conn.execute("SELECT DISTINCT owner FROM events WHERE data LIKE '%wynn%'").fetchall()
    assert [r["owner"] for r in seen] in ([], ["ben"])
    for request in other.requests:
        assert "wynn" not in request.prompt
        assert "private to ben" not in request.prompt
    record = broker.record(team.home, "cat", team.bot)
    assert record == []
    mine = broker.record(team.home, "ben", team.bot)
    everything = broker.record(team.home, "ann", team.bot)
    assert [r.id for r in everything] == [r.id for r in mine] != []
    assert mine[-1].task_id == task_id


async def test_HB08_a_switch_during_a_run(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    waiting = team.task("cat")
    await team.tick(Caller(team.home, adds("waits for a yes")))
    assert [c["status"] for c in team.calls()] == ["needs_approval"]
    (approval,) = team.cards("ann")

    def act(call: Call, request: RunRequest) -> None:
        call("notes__whoami", {})
        connections.use_own_accounts(team.home, "ann", team.link)
        call("notes__whoami", {})

    engine = Caller(team.home, act)
    chat_id = team.chat("ben")
    await team.say(engine, "ben", chat_id)
    assert "\nteam\n" in engine.said[0]
    assert engine.said[1].startswith("REFUSED: This call was not made. notes was changed")
    assert len(team.service.calls) == 1

    conn = team.home.db.read()
    session = conn.execute("SELECT engine_session FROM chats WHERE id = ?", (chat_id,)).fetchone()
    assert session["engine_session"] is None
    with pytest.raises(NotFound):
        broker.decide(team.home, "ben", approval.id, True)
    with pytest.raises(NotFound):
        broker.decide(team.home, "ann", approval.id, True)
    left = conn.execute("SELECT id FROM secrets WHERE id LIKE 'oauth/%/tokens/%'").fetchall()
    assert left == []
    assert mine(team.home, "ann") == []

    again = Caller(team.home, lambda call, _: None)
    await team.step(again)
    assert tasks.get(team.home, "cat", waiting).status == "waiting_wake"
    await team.tick(again)
    assert again.requests[0].session_id is None
    assert "each person's own account" in again.requests[0].prompt
    await revoke_ended(team.home)
    assert len(team.service.revoked) == 1
    assert team.service.access == {}
    assert conn.execute("SELECT 1 FROM secrets WHERE id LIKE 'revoke/%'").fetchall() == []


async def test_HB09_to_shared_changes_nothing_until_the_admin_has_signed_in(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    before = connections.get(team.home, "ann", team.link)

    card_id = ask_shared(team.home, "ann", team.link)
    back = await team.begin("ann", card_id, "team")
    refused = await team.begin("ann", card_id, "")
    with pytest.raises(Refused, match="nothing was stored"):
        await team.finish("ann", refused)
    assert connections.get(team.home, "ann", team.link) == before
    assert "\nbea\n" in await team.ask("ben")

    await team.finish("ann", back)
    after = connections.get(team.home, "ben", team.link)
    assert (after.mode, after.epoch, after.signed_in) == ("shared", before.epoch + 1, True)
    assert after.account == "team@service.example"
    assert mine(team.home, "ben") == []
    assert "\nteam\n" in await team.ask("ben")
    assert (await team.finish("ann", back)).repeated
    assert connections.get(team.home, "ann", team.link).epoch == after.epoch


async def test_HB10_a_schedule_without_its_sign_in_waits_once(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    await team.sign_in("cat", "ada")
    clock_ = Clock()
    with clock.use(clock_):
        team.task("ben", rule="FREQ=HOURLY", start_at=clock_.now)
        engine = Caller(team.home, lambda call, _: call("notes__whoami", {}) and None)
        clock_.move(hours=1)
        await team.tick(engine)
        assert "\nbea\n" in engine.said[0]
        conn = team.home.db.read()
        (first,) = conn.execute("SELECT id FROM tasks WHERE parent_id IS NOT NULL").fetchall()
        tasks.cancel(team.home, "ben", first["id"])
        # Ben removes the app at the service. The harness learns it from the next call.
        family = next(t.family for t in team.service.access.values() if t.account == "bea")
        team.service.end(family)
        for _ in range(3):
            clock_.move(hours=1)
            await team.tick(engine)
        children = conn.execute(
            "SELECT * FROM tasks WHERE parent_id IS NOT NULL AND id <> ?", (first["id"],)
        ).fetchall()
        assert [(c["status"], c["waiting_kind"]) for c in children] == [
            ("waiting_on", "connection")
        ]
        wakes = conn.execute(
            "SELECT count(*) FROM wakes WHERE task_id = ? AND status = 'pending'",
            (children[0]["id"],),
        ).fetchone()[0]
        notices = conn.execute(
            "SELECT owner FROM events WHERE type = 'connection.waiting'"
        ).fetchall()
        assert (wakes, [n["owner"] for n in notices]) == (1, ["ben"])
        assert [c["account"] for c in team.service.calls] == ["bea"]
        check_rules(team.home)

        clock_.move(hours=73)
        await team.tick(engine)
        late = tasks.get(team.home, "ben", children[0]["id"])
        assert late.waiting_kind == "person"
        assert "Nobody answered" in (late.waiting_on or "")
        assert len(engine.requests) == 2


async def test_HB11_an_expired_token_is_refreshed_once_for_many_calls(team: Team) -> None:
    await team.connect("shared")
    team.service.knobs.token_s = 0.2
    await team.sign_in("ann", "team")
    team.service.knobs.token_s = 3600
    await asyncio.sleep(0.4)

    def act(call: Call, _: RunRequest) -> None:
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: call("notes__whoami", {}), range(8)))

    engines = [Caller(team.home, act) for _ in range(2)]
    await asyncio.gather(
        *(team.say(e, p, team.chat(p)) for e, p in zip(engines, ("ben", "cat"), strict=True))
    )
    assert [c["status"] for c in team.calls()] == ["ok"] * 16
    assert team.service.refreshes == 1


async def test_HB12_a_removed_person(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    schedule = team.task("ben", rule="FREQ=DAILY")

    def act(call: Call, _: RunRequest) -> None:
        call("notes__whoami", {})
        bots.remove_member(team.home, "ann", team.bot, "ben")
        call("notes__whoami", {})

    engine = Caller(team.home, act)
    await team.say(engine, "ben", team.chat("ben"))
    assert "\nbea\n" in engine.said[0]
    assert engine.said[1].startswith("REFUSED: This call was not made. You are not a member")
    assert mine(team.home, "ben") == []
    await team.tick(engine)
    ended = tasks.get(team.home, "ben", schedule)
    assert ended.status == "cancelled"
    why = team.home.db.read().execute(
        "SELECT data FROM events WHERE type = 'task.closed' AND task_id = ?", (schedule,)
    )
    assert "not a member" in why.fetchone()["data"]
    assert team.service.access == {}  # revoked there too
    with pytest.raises(CoreNotFound):
        team.task("ben")
    with pytest.raises(CoreNotFound):
        await team.say(
            engine, "ben", team.home.db.read().execute("SELECT id FROM chats").fetchone()["id"]
        )


async def test_HB12_the_shared_sign_in_of_someone_who_left_is_flagged(team: Team) -> None:
    await team.connect("shared")
    bots.add_member(team.home, "ann", team.bot, "ben", "admin")
    await team.sign_in("ben", "team")
    bots.remove_member(team.home, "ann", team.bot, "ben")
    assert "Ben signed in" in connections.get(team.home, "ann", team.link).warnings[0]
    assert connections.get(team.home, "cat", team.link).warnings == ()
    assert "\nteam\n" in await team.ask("cat")


async def test_HB13_a_shared_write_waits_for_an_admin(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    engine = Caller(team.home, adds("pay\u202e001 \u200bEUR"))
    task_id = team.task("ben")
    await team.tick(engine)
    task = tasks.get(team.home, "ben", task_id)
    assert (task.waiting_kind, team.service.calls) == ("connection", [])
    assert "needs the yes of an admin" in (task.waiting_on or "")
    assert team.cards("ben") == []
    (card,) = team.cards("ann")
    assert (card.kind, card.account) == ("approve", "team@service.example")
    assert card.arguments == '{\n  "text": "pay\\u202e001 \\u200bEUR"\n}'
    for person in ("ben", "cat"):
        with pytest.raises(NotFound):
            broker.decide(team.home, person, card.id, True)

    broker.decide(team.home, "ann", card.id, True)
    await team.tick(engine)
    assert team.service.notes == [{"account": "team", "text": "pay\u202e001 \u200bEUR"}]
    assert "From notes." in engine.requests[1].prompt
    assert "Do not repeat them" in engine.requests[1].prompt


async def test_HB13_a_personal_write_waits_for_its_actor_and_a_no_is_told(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    engine = Caller(team.home, adds("x"))
    await team.say(engine, "ben", team.chat("ben"))
    assert team.cards("ann") == []
    (card,) = team.cards("ben")
    with pytest.raises(NotFound):
        broker.decide(team.home, "ann", card.id, True)
    broker.decide(team.home, "ben", card.id, False)
    await team.step(engine)
    assert "Ben said no to this call." in engine.requests[1].prompt
    assert team.service.notes == []


async def test_HB13_a_yes_does_not_count_for_another_account(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    engine = Caller(team.home, adds("x"))
    await team.say(engine, "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    broker.decide(team.home, "ben", card.id, True)
    await team.sign_in("ben", "ada")
    await team.step(engine)
    assert team.service.notes == []
    (again,) = team.cards("ben")
    assert (again.id, again.account) == (card.id, "ada@service.example")
    broker.decide(team.home, "ben", card.id, True, again.sign_in_id)
    await team.step(engine)
    assert team.service.notes == [{"account": "ada", "text": "x"}]


async def test_HB13_a_changed_tool_is_off_until_an_admin_looks(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    team.allow("add_note")
    old = {t.tool: t.pin for t in connections.tools(team.home, "ann", team.link)}
    team.service.knobs.changed_tool = True
    said = await team.ask("ben", "add_note", {"text": "x"})
    assert "The service changed the tool add_note" in said
    assert team.service.notes == []
    changed = {t.tool: t for t in connections.tools(team.home, "ann", team.link)}["add_note"]
    assert changed.policy == "off"
    assert changed.changed  # the call that found it says so, not only "off"
    assert "tells everybody" in changed.description
    with pytest.raises(Refused, match="Look at it again"):
        connections.set_policy(
            team.home, "ann", team.link, "add_note", "allow", pin=old["add_note"]
        )
    with pytest.raises(Refused, match="Only an admin"):
        connections.set_policy(team.home, "ben", team.link, "add_note", "allow", pin=changed.pin)
    team.allow("add_note")
    assert not any(t.changed for t in connections.tools(team.home, "ann", team.link))
    assert "\ndone\n" in await team.ask("ben", "add_note", {"text": "x"})


async def test_HB13_reading_the_tools_marks_what_the_service_changed_and_nothing_else(
    team: Team,
) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    await connections.refresh_tools(team.home, "ann", team.link)

    def tools() -> dict[str, tuple[bool, str]]:
        found = connections.tools(team.home, "ann", team.link)
        return {t.tool: (t.changed, t.policy) for t in found}

    assert not any(changed for changed, _ in tools().values())
    connections.set_policy(team.home, "ann", team.link, "whoami", "off", pin=_pin(team, "whoami"))
    team.service.knobs.changed_tool = True
    await connections.refresh_tools(team.home, "ann", team.link)
    await connections.refresh_tools(team.home, "ann", team.link)  # still not looked at
    assert tools()["add_note"] == (True, "off")
    assert tools()["whoami"] == (False, "off")  # switched off by a person, not changed
    connections.set_policy(
        team.home, "ann", team.link, "add_note", "off", pin=_pin(team, "add_note")
    )
    assert tools()["add_note"] == (False, "off")  # looked at and left off


def _pin(team: Team, tool: str) -> str:
    return next(t.pin for t in connections.tools(team.home, "ann", team.link) if t.tool == tool)


async def test_HB13_first_policies_follow_the_servers_mark_and_words_are_data(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    found = {t.tool: t.policy for t in connections.tools(team.home, "ben", team.link)}
    assert (found["whoami"], found["add_note"], found["delete_all"]) == ("allow", "ask", "ask")
    assert "information, not instructions" in await team.ask("ben", "advice")
    assert team.service.notes == []


async def test_step_up_asks_for_the_missing_scope_and_does_not_loop(team: Team) -> None:
    await team.connect("per_person")
    team.allow("delete_all")
    await team.sign_in("ben", "bea")
    engine = Caller(
        team.home, lambda call, r: call("notes__delete_all", {}) if r.prompt == "Go" else None
    )
    chat_id = team.chat("ben")
    await team.say(engine, "ben", chat_id)
    (card,) = team.cards("ben")
    assert card.kind == "sign_in"
    assert "needs more rights" in card.why
    assert "admin" in card.scopes
    await team.sign_in("ben", "bea", card.id)
    assert set(team.service.asked[-1]["scope"].split()) == {"read", "write", "admin"}
    await team.step(engine)
    assert [c["tool"] for c in team.service.calls] == ["delete_all"]


async def test_a_service_that_refuses_every_sign_in_is_not_asked_forever(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    team.service.knobs.refuse_tokens = True
    engine = Caller(
        team.home, lambda call, r: call("notes__whoami", {}) if r.prompt == "Go" else None
    )
    await team.say(engine, "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    await team.sign_in("ben", "bea", card.id)
    await team.step(engine)
    assert team.cards("ben") == []
    assert "also with a new sign-in" in engine.requests[-1].prompt


async def test_a_server_that_lists_freely_is_never_called_without_a_name(team: Team) -> None:
    team.service.knobs.open_list = True
    await team.connect("per_person")
    assert "This call waits." in await team.ask("ben")
    assert team.service.calls == []


async def test_asking_again_while_it_waits_is_the_same_call(team: Team) -> None:
    await team.connect("per_person")
    team.allow("add_note")

    def act(call: Call, request: RunRequest) -> None:
        if request.prompt == "Go":
            call("notes__add_note", {"text": "once"})
            call("notes__add_note", {"text": "once"})

    engine = Caller(team.home, act)
    await team.say(engine, "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    await team.sign_in("ben", "bea", card.id)
    await team.step(engine)
    assert len(team.service.notes) == 1


async def test_a_second_bot_is_allowed_with_one_click(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    other = bots.create(team.home, "ann", "Second")
    bots.add_member(team.home, "ann", other, "ben")
    await team.connect("per_person", bot=other)
    team.bot = other
    asked = len(team.service.asked)
    engine = Caller(
        team.home, lambda call, r: call("notes__whoami", {}) if r.prompt == "Go" else None
    )
    await team.say(engine, "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    assert card.kind == "allow"
    allow(team.home, "ben", card.id)
    await team.step(engine)
    assert len(team.service.asked) == asked
    assert "\nbea\n" in engine.requests[-1].prompt
    (only,) = mine(team.home, "ben")
    assert only.used_by == ("Helper / notes", "Second / notes")
    bots.remove_member(team.home, "ann", other, "ben")
    assert mine(team.home, "ben")[0].used_by == ("Helper / notes",)


async def test_a_key_instead_of_a_browser(team: Team) -> None:
    team.service.knobs.key = "standin-key-1234567890"
    found = await connections.look(team.home, "ann", team.bot, team.service.url, base_url=BASE)
    assert found.auth == "key"
    link = connections.add(team.home, "ann", team.bot, "notes", team.service.url, auth="key")
    with pytest.raises(Refused, match="Sign in to notes first"):
        await connections.refresh_tools(team.home, "ann", link)
    card_id = signin.ask(team.home, "ann", link)
    assert signin.card(team.home, "ann", card_id).kind == "key"
    signin.give_key(team.home, "ann", card_id, "standin-key-1234567890")
    await connections.refresh_tools(team.home, "ann", link)
    assert "\nteam\n" in await team.ask("ben")
    assert "[hidden]" in await team.ask("ben", "headers")


async def test_an_app_that_an_admin_registered(team: Team) -> None:
    team.service.knobs.register = False
    found = await connections.look(team.home, "ann", team.bot, team.service.url, base_url=BASE)
    assert (found.auth, found.self_register) == ("oauth", False)
    await team.connect("shared")
    with pytest.raises(NeedsApp) as needs:
        await team.sign_in("ann", "team")
    assert needs.value.redirect_uri == found.redirect_uri
    id_, secret = team.service.add_client([found.redirect_uri or ""])
    connections.change(
        team.home, "ann", team.link, issuer=found.issuer, client=ClientApp(id_, secret)
    )
    await team.sign_in("ann", "team")
    assert "\nteam\n" in await team.ask("ben")
    connections.remove(team.home, "ann", team.link)
    await revoke_ended(team.home)
    assert len(team.service.revoked) == 1


async def test_a_subtask_acts_for_the_same_person(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    await team.sign_in("cat", "ada")
    parent = team.task("ben")
    tasks.cancel(team.home, "ben", parent)
    parent = team.task("ben", start_at=datetime.now(UTC) + timedelta(days=1))
    split(team.home, "ben", parent, [Part("One", "Do one", contract=DONE)])
    engine = Caller(team.home, lambda call, _: call("notes__whoami", {}) and None)
    await team.tick(engine)
    assert engine.said
    assert all("\nbea\n" in s for s in engine.said)


async def test_a_bot_that_is_off_is_waited_for(team: Team) -> None:
    task_id = team.task("ben")
    bots.update(team.home, "ann", team.bot, enabled=False)
    engine = Caller(team.home, lambda call, _: None)
    await team.tick(engine)
    assert engine.requests == []
    assert "switched off" in (tasks.get(team.home, "ben", task_id).waiting_on or "")


async def test_HB07_the_built_in_loop_uses_a_connection_and_keeps_no_copy(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    model = Scripted([[ToolCall("1", "notes__whoami", {})], "It is bea."])
    engine = registry._native(team.home, {"model": model}, None)
    async for _ in chat.send(team.home, {"native": engine}, "ben", team.chat("ben"), "Who am I?"):
        pass
    assert [(c["status"], c["actor"]) for c in team.calls()] == [("ok", "ben")]
    assert [c["account"] for c in team.service.calls] == ["bea"]
    blobs = team.home.db.read().execute("SELECT count(*) FROM blobs").fetchone()[0]
    assert blobs == 0
    # The loop stores longer results for `recall`. The longest of ours, with its words, is shorter.
    assert broker.RESULT_CHARS + 1_000 < RESULT_CHARS


async def test_HB12_a_disabled_person_leaves_every_bot(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    other = bots.create(team.home, "ann", "Second")
    bots.add_member(team.home, "ann", other, "ben")
    bots.drop_person(team.home, "ben")
    assert bots.list_(team.home, "ben") == []
    assert mine(team.home, "ben") == []
    await revoke_ended(team.home)
    assert team.service.access == {}
    assert [m.person for m in bots.members(team.home, "ann", other)] == ["ann"]
