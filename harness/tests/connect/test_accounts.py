"""Signing in again: when the new account counts, and what happens to the old one's tokens."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from theworker_harness.connect import bots, broker, connections, rows, signin, vault, wire
from theworker_harness.connect.model import ClientApp, Done, NotFound, Refused
from theworker_harness.connect.signin import ask, ask_shared, confirm, mine, revoke_ended
from theworker_harness.connect.vault import Vault

from .support import BASE, Caller, Team, adds


def secret_ids(team: Team, like: str) -> list[str]:
    found = team.home.db.read().execute("SELECT id FROM secrets WHERE id LIKE ?", (like,))
    return [r["id"] for r in found]


def accounts(team: Team) -> list[str]:
    """Whose tokens still work at the service."""
    return sorted({t.account for t in team.service.access.values()})


async def signs_in_as(team: Team, person: str, account: str) -> Done:
    """Up to the question about the other account, if there is one."""
    return await team.finish(person, await team.begin(person, ask_(team, person), account))


def ask_(team: Team, person: str) -> str:
    return ask(team.home, person, team.link)


# --- Another account ------------------------------------------------------------------------------


async def test_HB13_another_account_waits_for_a_yes_with_both_names(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    back = await team.begin("ann", ask_(team, "ann"), "ada")
    done = await team.finish("ann", back)
    assert done.other is not None
    names = ("team@service.example", "ada@service.example")
    assert (done.other.before, done.other.now) == names
    assert "\nteam\n" in await team.ask("ben")
    assert (await team.finish("ann", back)).other == done.other  # the page was loaded again
    for person in ("ben", team.home.owner):
        with pytest.raises(NotFound):
            confirm(team.home, person, done.other.id, True)

    after = confirm(team.home, "ann", done.other.id, True)
    assert (after.other, after.repeated) == (None, False)
    assert [s.account for s in mine(team.home, "ann")] == ["ada@service.example"]
    assert "\nada\n" in await team.ask("ben")
    with pytest.raises(NotFound):
        confirm(team.home, "ann", done.other.id, True)
    assert (await team.finish("ann", back)).repeated
    await revoke_ended(team.home)
    assert accounts(team) == ["ada"]


async def test_HB13_a_no_to_another_account_changes_nothing(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    before = mine(team.home, "ben")
    done = await signs_in_as(team, "ben", "ada")
    assert done.other is not None
    confirm(team.home, "ben", done.other.id, False)
    assert mine(team.home, "ben") == before
    await revoke_ended(team.home)
    assert accounts(team) == ["bea"]
    assert "\nbea\n" in await team.ask("ben")
    with pytest.raises(NotFound):
        confirm(team.home, "ben", done.other.id, True)


async def test_HB09_the_switch_asks_too_if_the_bot_had_another_account(team: Team) -> None:
    """Another connection of the bot uses it, and would get the new one with it."""
    await team.connect("shared")
    await team.sign_in("ann", "team")
    first = team.link
    await team.connect("per_person", name="more")
    before = connections.get(team.home, "ann", team.link)
    back = await team.begin("ann", ask_shared(team.home, "ann", team.link), "ada")
    done = await team.finish("ann", back)
    assert done.other is not None
    assert connections.get(team.home, "ann", team.link) == before
    confirm(team.home, "ann", done.other.id, True)
    for link in (first, team.link):
        found = connections.get(team.home, "ann", link)
        assert (found.mode, found.account) == ("shared", "ada@service.example")


async def test_a_confirmation_that_nobody_gives_ends(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    done = await signs_in_as(team, "ben", "ada")
    assert done.other is not None
    await revoke_ended(team.home)
    assert accounts(team) == ["ada", "bea"]
    monkeypatch.setattr(signin, "_FLOW_LASTS", timedelta(0))
    await revoke_ended(team.home)
    assert accounts(team) == ["bea"]
    with pytest.raises(NotFound):
        confirm(team.home, "ben", done.other.id, True)
    assert "\nbea\n" in await team.ask("ben")


async def test_a_second_bot_shows_the_account_and_allows_only_that(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    first = team.link
    other = bots.create(team.home, "ann", "Second")
    bots.add_member(team.home, "ann", other, "ben")
    await team.connect("per_person", bot=other)
    card = signin.card(team.home, "ben", ask_(team, "ben"))
    assert (card.kind, card.account) == ("allow", "bea@service.example")
    team.link = first
    await team.sign_in("ben", "ada")
    with pytest.raises(Refused, match="another one now"):
        signin.allow(team.home, "ben", card.id, card.sign_in_id)
    card = signin.card(team.home, "ben", card.id)
    assert card.account == "ada@service.example"
    signin.allow(team.home, "ben", card.id, card.sign_in_id)


# --- Tokens that nobody uses any more -------------------------------------------------------------


async def test_HB08_the_old_tokens_of_the_same_account_are_ended(team: Team) -> None:
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    old = set(team.service.access)
    await team.sign_in("ben", "bea")
    await revoke_ended(team.home)
    assert team.service.access
    assert not old & set(team.service.access)
    assert "\nbea\n" in await team.ask("ben")


async def test_HB08_with_one_app_the_old_tokens_are_left_to_the_service(team: Team) -> None:
    """Some services end everything that an app has from a person when one token is revoked."""
    found = await connections.look(team.home, "ann", team.bot, team.service.url, base_url=BASE)
    app = ClientApp(*team.service.add_client([found.redirect_uri or ""]))
    await team.connect("shared", client=app)
    await team.sign_in("ann", "team")
    await team.sign_in("ann", "team")
    await revoke_ended(team.home)
    assert team.service.revoked == []
    assert len(secret_ids(team, "%/tokens/%")) == 1
    last = list(team.service.access)[-1]
    await team.sign_in("ann", "ada")
    await revoke_ended(team.home)
    assert team.service.revoked  # another account: nothing of its own can be lost
    assert last not in team.service.access


async def test_HB08_a_change_while_the_tokens_are_there_ends_them(team: Team) -> None:
    """The process died before it could record the sign-in, and then the connection was changed, so
    that nothing remembers it."""
    await team.connect("per_person")
    back = await team.begin("ben", ask_(team, "ben"), "bea")
    await wire.app(team.home, rows.link(team.home.db.read(), team.link)).finish_authorization(
        back, user_id="person:ben", session_id="browser-ben"
    )
    assert len(secret_ids(team, "%/tokens/%")) == 1
    await revoke_ended(team.home)
    assert accounts(team) == ["bea"]  # it may still be recorded
    connections.change(team.home, "ann", team.link, scopes=["read"])
    await revoke_ended(team.home)
    assert accounts(team) == []
    assert secret_ids(team, "%/tokens/%") == secret_ids(team, "revoke/%") == []


async def needs_a_refresh(team: Team) -> str:
    """Ben is signed in with a token that has run out. Returns the sign-in."""
    await team.connect("per_person")
    team.service.knobs.token_s = 0.1
    await team.sign_in("ben", "bea")
    team.service.knobs.token_s = 3600
    await asyncio.sleep(0.2)
    return mine(team.home, "ben")[0].id


async def test_HB08_a_sign_out_during_a_refresh_ends_the_new_token(team: Team) -> None:
    """The service has given a new token, and it comes back after the person signed out. A service
    that only forgets the token that it is told shows whether that was the new one."""
    known = await needs_a_refresh(team)
    team.service.during_refresh = lambda: signin.sign_out(team.home, "ben", known)
    await team.ask("ben")
    assert team.service.refreshes == 1
    await revoke_ended(team.home)
    assert accounts(team) == []
    assert set(team.service.refresh) == set()
    assert any(team.service.issued.index(t) >= len(team.service.issued) - 2 for t in ended(team))
    assert secret_ids(team, "%/tokens/%") == []


async def test_HB08_a_sign_out_before_the_new_token_is_stored(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As above, a moment later: the harness has the new token, and the SDK has not stored it."""
    known = await needs_a_refresh(team)
    note = rows.keep_renewed

    def noted(*args: object) -> None:
        note(*args)  # type: ignore[arg-type]
        tx, store = args[0], args[1]
        assert isinstance(store, Vault)
        held = rows.link(tx, team.link)  # type: ignore[arg-type]
        rows.end_sign_in(tx, store, held, known, "Ben signed out.")  # type: ignore[arg-type]

    monkeypatch.setattr(rows, "keep_renewed", noted)
    await team.ask("ben")
    await revoke_ended(team.home)
    assert team.service.issued[-1] in ended(team)
    assert secret_ids(team, "%/tokens/%") == []


def ended(team: Team) -> list[str]:
    return team.service.revoked


async def test_a_refresh_leaves_nothing_behind(team: Team) -> None:
    await needs_a_refresh(team)
    assert "\nbea\n" in await team.ask("ben")
    assert team.service.refreshes == 1
    assert secret_ids(team, f"{vault.RENEWED}%") == []


async def test_a_key_and_a_browser_sign_in_end_apart(team: Team) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    keyed = connections.add(team.home, "ann", team.bot, "keyed", team.service.url, auth="key")
    signin.give_key(team.home, "ann", ask(team.home, "ann", keyed), "a-key-of-ann-1234567")
    assert len(mine(team.home, "ann")) == 2
    connections.remove(team.home, "ann", keyed)
    await revoke_ended(team.home)
    assert accounts(team) == ["team"]
    assert "\nteam\n" in await team.ask("ben")


# --- Telling the service --------------------------------------------------------------------------


async def test_what_could_not_be_revoked_is_tried_again_later(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    await team.connect("shared")
    await team.sign_in("ann", "team")
    signin.sign_out(team.home, "ann", mine(team.home, "ann")[0].id)
    tried: list[object] = []
    real = signin._revoke

    async def fails(*args: object) -> None:
        tried.append(args)
        await asyncio.sleep(60)

    monkeypatch.setattr(signin, "_revoke", fails)
    monkeypatch.setattr(signin, "_REVOKE_S", 0.1)
    for _ in range(3):
        await revoke_ended(team.home)
    assert len(tried) == 1  # the next try is minutes away
    (left,) = secret_ids(team, "revoke/%")
    kept = json.loads(Vault(team.home).get(team.home.db.read(), left) or "")
    assert kept["tries"] == 1
    monkeypatch.setattr(signin, "_revoke", real)
    monkeypatch.setattr(signin, "_REVOKE_S", 20)
    monkeypatch.setattr(signin, "now", lambda: "9999")
    await revoke_ended(team.home)
    assert accounts(team) == []


async def test_requests_to_sign_in_go_when_they_have_run_out(
    team: Team, monkeypatch: pytest.MonkeyPatch
) -> None:
    await team.connect("shared")
    monkeypatch.setattr(signin, "ASK_LASTS", timedelta(seconds=-1))
    old = ask_(team, "ann")
    monkeypatch.undo()
    fresh = ask_(team, "ann")
    await revoke_ended(team.home)
    conn = team.home.db.read()
    assert rows.setting(conn, rows.ASK + old) is None
    assert rows.setting(conn, rows.ASK + fresh) is not None


async def test_a_call_waits_on_while_another_account_is_not_confirmed(team: Team) -> None:
    """A yes for the account that is still in use counts for that one."""
    await team.connect("per_person")
    await team.sign_in("ben", "bea")
    await team.say(Caller(team.home, adds("x")), "ben", team.chat("ben"))
    (card,) = team.cards("ben")
    assert (await signs_in_as(team, "ben", "ada")).other is not None
    broker.decide(team.home, "ben", card.id, True, card.sign_in_id)
    await broker.step(team.home, datetime.now(UTC))
    assert team.service.notes == [{"account": "bea", "text": "x"}]
