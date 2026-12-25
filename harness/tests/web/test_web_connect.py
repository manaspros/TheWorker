"""Bots and connections over HTTP, against a stand-in service (HB03, HB04, HB06, HB12)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.connect.standin import Standin, sign_in
from theworker_harness.connect import bots, connections, signin
from theworker_harness.core import links, tasks, tick
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.types import Engine
from theworker_harness.web import auth
from theworker_harness.web.app import create_app

from .conftest import CHANGE, PORT, make_local, wait_for
from .connect_kit import Agent, forget_sign_in, make_bot, path_and_query, read_tools


@pytest.fixture
def service() -> Iterator[Standin]:
    started = Standin().start()
    yield started
    started.stop()


@pytest.fixture
def agent(home: Home) -> Agent:
    return Agent(home)


@pytest.fixture
def client(home: Home, agent: Agent, workspace: Path) -> Iterator[TestClient]:
    app = make_local(home, {"agent": agent}, workspace)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as found:
        assert found.post("/api/login", json={"token": "start-token"}, headers=CHANGE).is_success
        found.headers.update(CHANGE)
        yield found


def post(client: TestClient, path: str, body: Any = None) -> Any:
    answer = client.post(path, json={} if body is None else body)
    assert answer.is_success, (path, answer.status_code, answer.text)
    return answer.json()


def go_on(home: Home, engines: dict[str, Engine]) -> None:
    """What the server's own loop does: make cleared calls and let waiting work continue."""
    asyncio.run(links.step(home, engines))


def browser_signs_in(client: TestClient, card: str, account: str) -> str:
    """Press the button, choose an account at the service. Returns where the browser is sent."""
    return sign_in(post(client, f"/api/cards/{card}/start")["url"], account)


def test_HB03_a_person_signs_in_once_and_the_waiting_call_runs_once(
    client: TestClient, home: Home, agent: Agent, service: Standin
) -> None:
    bot, connection = make_bot(home, LOCAL_OWNER, service)
    read_tools(home, LOCAL_OWNER, connection, service)
    forget_sign_in(home, LOCAL_OWNER)
    chat = post(client, "/api/chats", {"bot": bot})["id"]
    assert client.get(f"/api/chats/{chat}").json()["bot"]["name"] == "Release bot"
    post(client, f"/api/chats/{chat}/messages", {"text": "Who am I there?"})
    wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"])

    [card] = client.get("/api/cards").json()
    assert (card["kind"], card["connection"], card["chat_id"]) == ("sign_in", "notes", chat)
    assert card["account_words"] == "Your own account"
    assert card["arguments"] == "{}"
    detail = client.get(f"/api/chats/{chat}").json()
    assert [w["yours"] for w in detail["waiting_calls"]] == [True]

    page = client.get(f"/connect/{card['id']}")
    assert page.status_code == 200
    assert page.headers["cross-origin-opener-policy"] == "same-origin-allow-popups"
    back = browser_signs_in(client, card["id"], "ada")
    landed = client.get(back)
    assert landed.status_code == 200
    assert "cross-origin-opener-policy" not in landed.headers
    assert landed.headers["referrer-policy"] == "no-referrer"
    assert "no-store" in landed.headers["cache-control"]

    done = post(client, "/api/signin/finish", path_and_query(back))
    assert (done["chat_id"], done["repeated"]) == (chat, False)
    assert done["account"] == "ada@service.example"
    assert post(client, "/api/signin/finish", path_and_query(back))["repeated"] is True

    go_on(home, {"agent": agent})
    go_on(home, {"agent": agent})
    said = [m["text"] for m in client.get(f"/api/chats/{chat}").json()["messages"]]
    assert said[-1].startswith("The call ended.")
    assert "ada" in said[-1]
    assert [c["account"] for c in service.calls] == ["ada"]
    assert client.get("/api/cards").json() == []
    [entry] = client.get(f"/api/bots/{bot}/calls").json()
    assert (entry["status"], entry["account"]) == ("ok", "ada@service.example")
    assert "result" not in entry


def test_HB04_a_sign_in_that_was_declined_or_came_elsewhere_stores_nothing(
    client: TestClient, home: Home, service: Standin
) -> None:
    _, connection = make_bot(home, LOCAL_OWNER, service)
    card = post(client, f"/api/connections/{connection}/signin")["card"]

    declined = browser_signs_in(client, card, "")
    answer = client.post("/api/signin/finish", json=path_and_query(declined))
    assert answer.status_code == 409
    assert "nothing was stored" in answer.json()["detail"]

    back = browser_signs_in(client, card, "ada")
    # The same callback in a session that did not start it.
    client.cookies.clear()
    post(client, "/api/login", {"token": "start-token"})
    other = client.post("/api/signin/finish", json=path_and_query(back))
    assert other.status_code == 409
    assert "another browser session" in other.json()["detail"]
    assert signin.mine(home, LOCAL_OWNER) == []
    assert client.get(f"/api/cards/{card}").status_code == 200  # it can be tried again


def signed_up(app: FastAPI, home: Home, name: str, code: str | None = None) -> TestClient:
    client = TestClient(app, base_url="https://testserver")
    client.__enter__()
    client.headers.update(CHANGE)
    body = {
        "invite": code or auth.create_invite(home),
        "name": name,
        "password": f"{name}-password",
    }
    post(client, "/api/signup", body)
    return client


def person_id(home: Home, name: str) -> str:
    found = auth.person_named(home, name)
    assert found
    return found


@pytest.fixture
def hosted(
    home: Home, service: Standin, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[FastAPI, TestClient, TestClient, str, str]]:
    """A server with an admin, a member and a bot that uses each person's own account."""
    monkeypatch.setenv("WORKER_CONNECT_ALLOW", "127.0.0.1/32")
    engines: dict[str, Engine] = {"agent": Agent(home)}
    app = create_app(
        home,
        engines,
        hosted=True,
        allowed_hosts=["testserver"],
        public_url="https://testserver",
    )
    admin = signed_up(app, home, "adele")
    bot, connection = make_bot(home, LOCAL_OWNER, service)
    bots.add_member(home, LOCAL_OWNER, bot, person_id(home, "adele"), "admin")
    code = post(admin, f"/api/bots/{bot}/invite", {"role": "member"})["code"]
    member = signed_up(app, home, "miro", code)
    yield app, admin, member, bot, connection
    for found in (admin, member):
        found.__exit__(None, None, None)


Hosted = tuple[FastAPI, TestClient, TestClient, str, str]


def test_an_invite_from_a_bot_makes_a_member_of_it_once(hosted: Hosted, home: Home) -> None:
    app, admin, member, bot, _ = hosted
    assert [b["name"] for b in member.get("/api/bots").json()["bots"]] == ["Release bot"]
    assert member.get(f"/api/bots/{bot}").json()["bot"]["role"] == "member"
    roles = {m["name"]: m["role"] for m in admin.get(f"/api/bots/{bot}").json()["members"]}
    assert (roles["adele"], roles["miro"]) == ("admin", "member")
    assert "web.invite-bot" not in "\n".join(home.db.read().iterdump())
    # A person of the server who is in no bot sees none and cannot make one.
    other = signed_up(app, home, "olaf")
    assert other.get("/api/bots").json() == {"can_create": False, "bots": []}
    assert other.post("/api/bots", json={"name": "Mine"}).status_code == 409
    other.__exit__(None, None, None)


def test_a_member_who_is_not_an_admin_changes_nothing(
    hosted: Hosted, home: Home, service: Standin
) -> None:
    _, admin, member, bot, connection = hosted
    shared = connections.add(
        home, LOCAL_OWNER, bot, "team", service.url, mode="shared", issuer=service.issuer
    )
    card = post(admin, f"/api/connections/{shared}/signin")["card"]
    before = admin.get(f"/api/bots/{bot}").json()
    conn = f"/api/connections/{connection}"
    refused = [
        (f"/api/bots/{bot}", {"instructions": "mine now"}),
        (f"/api/bots/{bot}", {"enabled": False}),
        (f"/api/bots/{bot}/members", {"name": "miro", "role": "admin"}),
        (f"/api/bots/{bot}/members/{person_id(home, 'adele')}/remove", {}),
        (f"/api/bots/{bot}/invite", {"role": "admin"}),
        (f"/api/bots/{bot}/look", {"url": "https://mcp.example.com/mcp"}),
        (f"/api/bots/{bot}/connections", {"name": "mine", "url": "https://mcp.example.com/"}),
        (f"{conn}/mode", {"mode": "shared"}),
        (f"{conn}/refresh", {}),
        (f"{conn}/tools", {"tool": "add_note", "policy": "allow", "pin": "p"}),
        (f"{conn}/turn", {"on": False}),
        (f"{conn}/remove", {}),
        (f"/api/connections/{shared}/signin", {}),
    ]
    for path, body in refused:
        answer = member.post(path, json=body)
        assert answer.status_code == 409, (path, answer.status_code, answer.text)
        assert "admin" in answer.json()["detail"], (path, answer.text)
    assert member.get(f"{conn}/effects").status_code == 409
    # The sign-in that an admin asked for is the admin's.
    assert member.get(f"/api/cards/{card}").status_code == 404
    assert member.post(f"/api/cards/{card}/start").status_code == 404
    assert admin.get(f"/api/bots/{bot}").json() == before


def test_HB04_another_persons_card_and_callback_are_refused(
    hosted: Hosted, home: Home, service: Standin
) -> None:
    _, admin, member, _, connection = hosted
    card = post(member, f"/api/connections/{connection}/signin")["card"]
    for path, body in ((f"/api/cards/{card}", None), (f"/api/cards/{card}/start", {})):
        answer = admin.get(path) if body is None else admin.post(path, json=body)
        assert answer.status_code == 404, (path, answer.text)
    assert admin.get(f"/api/cards?also={card}").json() == []
    assert [c["id"] for c in member.get(f"/api/cards?also={card}").json()] == [card]
    back = browser_signs_in(member, card, "bea")
    answer = admin.post("/api/signin/finish", json=path_and_query(back))
    assert answer.status_code == 409
    assert "not started by you" in answer.json()["detail"]
    assert signin.mine(home, person_id(home, "adele")) == []
    assert signin.mine(home, person_id(home, "miro")) == []
    assert post(member, "/api/signin/finish", path_and_query(back))["repeated"] is False


def test_HB12_removing_a_member_ends_their_sign_in_and_their_next_call(
    hosted: Hosted, home: Home, service: Standin
) -> None:
    _, admin, member, bot, connection = hosted
    card = post(member, f"/api/connections/{connection}/signin")["card"]
    post(member, "/api/signin/finish", path_and_query(browser_signs_in(member, card, "bea")))
    assert [s["account"] for s in member.get("/api/signins").json()] == ["bea@service.example"]
    assert admin.get("/api/signins").json() == []  # nobody else's personal sign-in

    post(admin, f"/api/bots/{bot}/members/{person_id(home, 'miro')}/remove")

    assert member.get("/api/signins").json() == []
    assert member.get(f"/api/bots/{bot}").status_code == 404
    assert member.get("/api/bots").json()["bots"] == []
    assert member.post("/api/chats", json={"engine": "agent", "bot": bot}).status_code == 404
    wait_for(lambda: service.revoked)


def test_HB06_no_token_or_secret_reaches_the_page_the_database_or_the_log(
    client: TestClient,
    home: Home,
    agent: Agent,
    service: Standin,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    seen: list[str] = []
    bot, connection = make_bot(home, LOCAL_OWNER, service)
    read_tools(home, LOCAL_OWNER, connection, service)
    forget_sign_in(home, LOCAL_OWNER)
    chat = post(client, "/api/chats", {"bot": bot})["id"]
    post(client, f"/api/chats/{chat}/messages", {"text": "Who am I there?"})
    wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"])
    [card] = client.get("/api/cards").json()
    started = post(client, f"/api/cards/{card['id']}/start")
    back = sign_in(started["url"], "ada")
    seen.append(json.dumps(post(client, "/api/signin/finish", path_and_query(back))))
    go_on(home, {"agent": agent})
    for path in (
        "/api/cards",
        "/api/signins",
        f"/api/bots/{bot}",
        f"/api/bots/{bot}/calls",
        f"/api/chats/{chat}",
        "/api/events?after=0",
    ):
        seen.append(client.get(path).text)
    seen.append("\n".join(str(line) for line in home.db.read().iterdump()))
    seen.append(caplog.text)

    assert service.issued, "the service gave out secrets, so finding none means something"
    everything = "\n".join(seen)
    assert not [s for s in service.issued if s in everything]
    assert "standin-" not in everything


def test_HB15_the_asker_sees_which_admin_has_to_act_and_only_the_admin_gets_the_card(
    hosted: Hosted, home: Home, service: Standin
) -> None:
    app, admin, member, bot, personal = hosted
    connections.remove(home, LOCAL_OWNER, personal)
    shared = connections.add(
        home,
        LOCAL_OWNER,
        bot,
        "notes",
        service.url,
        mode="shared",
        scopes=("read", "write"),
        issuer=service.issuer,
    )
    card = post(admin, f"/api/connections/{shared}/signin")["card"]
    post(admin, "/api/signin/finish", path_and_query(browser_signs_in(admin, card, "team")))
    assert post(admin, f"/api/connections/{shared}/refresh")["switched_off"] == []
    for held in admin.get("/api/signins").json():
        post(admin, f"/api/signins/{held['id']}/remove")

    task = post(member, "/api/tasks", {"goal": "Say who you are there", "bot": bot})["id"]
    engines = app.state.web.engines
    asyncio.run(tick.tick(home, engines))

    detail = member.get(f"/api/tasks/{task}").json()
    assert detail["bot"]["name"] == "Release bot"
    assert (detail["waiting_kind"], detail["group"]) == ("connection", "waiting")
    [waiting] = detail["waiting_calls"]
    assert (waiting["yours"], waiting["who"]) == (False, ["the server's operator", "adele"])
    assert member.get("/api/cards").json() == []
    [asked] = admin.get("/api/cards").json()
    assert (asked["kind"], asked["asked_by"], asked["mode"]) == ("sign_in", "miro", "shared")
    assert admin.get(f"/api/tasks/{task}").status_code == 404  # the card, not the task
    assert member.post(f"/api/cards/{asked['id']}/start").status_code == 404

    back = browser_signs_in(admin, asked["id"], "team")
    post(admin, "/api/signin/finish", path_and_query(back))
    asyncio.run(tick.tick(home, engines))
    detail = member.get(f"/api/tasks/{task}").json()
    said = [r["summary"] or "" for r in detail["runs"]]
    assert any(text.startswith("The call ended.") and "team" in text for text in said), detail
    assert [c["account"] for c in service.calls] == ["team"]


def test_HB12_a_removed_persons_schedule_on_the_bot_stops_with_a_reason(
    hosted: Hosted, home: Home
) -> None:
    _, admin, member, bot, _ = hosted
    form = {"goal": "Look every day", "bot": bot, "rule": "FREQ=DAILY"}
    task = post(member, "/api/tasks", form)["id"]
    post(admin, f"/api/bots/{bot}/members/{person_id(home, 'miro')}/remove")
    asyncio.run(links.sweep(home))
    detail = member.get(f"/api/tasks/{task}").json()
    assert detail["status"] == "cancelled"
    assert detail["bot"]["name"] == "Release bot"
    assert "not a member" in json.dumps(detail)


def test_HB12_the_servers_admin_disables_an_account_and_it_ends_everywhere(
    hosted: Hosted, home: Home, service: Standin
) -> None:
    _, admin, member, bot, connection = hosted
    miro = person_id(home, "miro")
    card = post(member, f"/api/connections/{connection}/signin")["card"]
    post(member, "/api/signin/finish", path_and_query(browser_signs_in(member, card, "bea")))
    form = {"goal": "Look every day", "rule": "FREQ=DAILY"}
    own = post(member, "/api/tasks", form)["id"]
    on_bot = post(member, "/api/tasks", {**form, "bot": bot})["id"]
    feed = member.get("/api/calendar").json()["path"]
    assert member.get(feed).status_code == 200
    assert signin.mine(home, miro)

    assert admin.get("/api/me").json()["server_admin"] is True
    assert member.get("/api/me").json()["server_admin"] is False
    assert member.get("/api/people").status_code == 404
    adele = person_id(home, "adele")
    assert member.post(f"/api/people/{adele}/disable").status_code == 404
    itself = admin.post(f"/api/people/{adele}/disable")
    assert itself.status_code == 409
    assert "Without your account" in itself.json()["detail"]

    post(admin, f"/api/people/{miro}/disable")
    assert member.get("/api/bots").status_code == 401
    again = member.post("/api/login", json={"name": "miro", "password": "miro-password"})
    assert again.status_code == 401
    assert signin.mine(home, miro) == []
    assert member.get(feed).status_code == 404
    assert [m.name for m in bots.members(home, LOCAL_OWNER, bot)] == ["You", "adele"]
    for task in (own, on_bot):
        found = tasks.get(home, miro, task)
        assert found.status == "cancelled"
    assert (
        "disabled this account"
        in home.db.read()
        .execute("SELECT group_concat(data) FROM events WHERE task_id = ?", (own,))
        .fetchone()[0]
    )
    listed = {p["name"]: p["disabled"] for p in admin.get("/api/people").json()}
    assert listed == {"adele": False, "miro": True}
    refused = admin.post(f"/api/bots/{bot}/members", json={"name": "miro", "role": "member"})
    assert refused.status_code == 409


def test_HB15_the_tools_are_read_when_an_admin_first_signs_in(
    client: TestClient, home: Home, service: Standin
) -> None:
    bot, connection = make_bot(home, LOCAL_OWNER, service, mode="shared")
    card = post(client, f"/api/connections/{connection}/signin")["card"]
    back = browser_signs_in(client, card, "team")
    done = post(client, "/api/signin/finish", path_and_query(back))
    assert done["tools_error"] is None
    [shown] = client.get(f"/api/bots/{bot}").json()["connections"]
    assert {t["tool"] for t in shown["tools"]} >= {"add_note", "whoami"}


def test_HB15_tools_that_cannot_be_read_after_a_sign_in_are_said_plainly(
    client: TestClient, home: Home, service: Standin
) -> None:
    bot, connection = make_bot(home, LOCAL_OWNER, service, mode="shared")
    card = post(client, f"/api/connections/{connection}/signin")["card"]
    back = browser_signs_in(client, card, "team")
    service.knobs.refuse_tokens = True
    done = post(client, "/api/signin/finish", path_and_query(back))
    assert done["account"] == "team@service.example"
    assert done["tools_error"]
    [shown] = client.get(f"/api/bots/{bot}").json()["connections"]
    assert shown["tools"] == []
    service.knobs.refuse_tokens = False
    post(client, f"/api/connections/{connection}/refresh")
    assert client.get(f"/api/bots/{bot}").json()["connections"][0]["tools"]


def test_HB13_a_yes_counts_only_for_the_account_that_the_card_showed(
    client: TestClient, home: Home, agent: Agent, service: Standin
) -> None:
    bot, connection = make_bot(home, LOCAL_OWNER, service, mode="shared")
    read_tools(home, LOCAL_OWNER, connection, service)
    chat = post(client, "/api/chats", {"bot": bot})["id"]
    post(client, f"/api/chats/{chat}/messages", {"text": "Post a note"})
    wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"])
    [old] = client.get("/api/cards").json()
    assert (old["kind"], old["account"]) == ("approve", "team@service.example")

    def sign_in_as(account: str) -> Any:
        card = post(client, f"/api/connections/{connection}/signin")["card"]
        back = browser_signs_in(client, card, account)
        return post(client, "/api/signin/finish", path_and_query(back))

    # A no to another account leaves everything as it was.
    other = sign_in_as("bea")["other"]
    assert (other["before"], other["now"]) == ("team@service.example", "bea@service.example")
    kept = post(client, "/api/signin/confirm", {"other": other["id"], "yes": False})
    assert kept["account"] == "team@service.example"
    other = sign_in_as("ada")["other"]
    done = post(client, "/api/signin/confirm", {"other": other["id"], "yes": True})
    assert done["account"] == "ada@service.example"
    go_on(home, {"agent": agent})

    path = f"/api/cards/{old['id']}/decide"
    assert client.post(path, json={"yes": True}).status_code == 422
    refused = client.post(path, json={"yes": True, "sign_in_id": old["sign_in_id"]})
    assert refused.status_code == 409
    assert "another one now" in refused.json()["detail"]
    assert service.notes == []
    [new] = client.get("/api/cards").json()
    assert new["account"] == "ada@service.example"
    post(client, path, {"yes": True, "sign_in_id": new["sign_in_id"]})
    go_on(home, {"agent": agent})
    assert service.notes == [{"account": "ada", "text": "Ship it on Friday."}]


def test_HB04_only_the_person_who_signed_in_confirms_another_account(
    hosted: Hosted, home: Home
) -> None:
    _, admin, member, _, connection = hosted

    def sign_in_as(account: str) -> Any:
        card = post(member, f"/api/connections/{connection}/signin")["card"]
        back = browser_signs_in(member, card, account)
        return post(member, "/api/signin/finish", path_and_query(back))

    assert sign_in_as("bea")["other"] is None
    other = sign_in_as("ada")["other"]
    body = {"other": other["id"], "yes": True}
    assert admin.post("/api/signin/confirm", json=body).status_code == 404
    assert signin.mine(home, person_id(home, "miro"))[0].account == "bea@service.example"
    assert post(member, "/api/signin/confirm", body)["account"] == "ada@service.example"
