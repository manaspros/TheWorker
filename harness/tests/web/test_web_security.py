"""HW02, HW03, HW04: who may ask, and what hosted mode refuses."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount

from theworker_harness.connect import bots, connections, rows, signin
from theworker_harness.context.messages import Message
from theworker_harness.core import approvals, tasks, tick
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.http import ModelError
from theworker_harness.native.models import Reply
from theworker_harness.store.db import now
from theworker_harness.types import (
    Capabilities,
    Engine,
    EngineEvent,
    Finished,
    Limits,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolSpec,
    Usage,
)
from theworker_harness.web import auth, backend, views
from theworker_harness.web.app import create_app
from theworker_harness.web.hosted import HostedLimits, Metered, workspace_for
from theworker_harness.web.security import CSP

from .conftest import CHANGE, PORT, FakeEngine, wait_for

People = Callable[[str], TestClient]

# --- HW04: local mode ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "evil.example"},
        {"Host": "127.0.0.1.evil.example"},
        {"Host": "localhost.evil.example:8765"},
        {"Origin": "http://evil.example"},
        {"Origin": "http://127.0.0.1:3000"},  # another program on this computer
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
    ],
)
def test_HW04_requests_from_another_site_or_host_are_refused(
    local: TestClient, headers: dict[str, str]
) -> None:
    for method, path, body in (
        ("GET", "/api/overview", None),
        ("POST", "/api/chats", {"engine": "fake"}),
    ):
        answer = local.request(method, path, json=body, headers={**CHANGE, **headers})
        assert answer.status_code in (403, 421), (path, headers, answer.text)
    assert local.get("/api/overview").json()["chats"] == []


def test_HW04_a_change_needs_the_worker_header(local: TestClient) -> None:
    answer = local.post("/api/chats", json={"engine": "fake"})
    assert answer.status_code == 403
    assert "X-Worker" in answer.json()["detail"]


def test_HW04_the_start_token_is_needed_and_the_cookie_is_strict(local_app: FastAPI) -> None:
    with TestClient(local_app, base_url=f"http://127.0.0.1:{PORT}") as client:
        assert client.get("/api/overview").status_code == 401
        wrong = client.post("/api/login", json={"token": "guess"}, headers=CHANGE)
        assert wrong.status_code == 401
        good = client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        cookie = good.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=strict" in cookie
        assert client.get("/api/overview").status_code == 200
        client.post("/api/logout", headers=CHANGE)
        assert client.get("/api/overview").status_code == 401


def test_HW04_a_restart_ends_local_sessions(
    home: Home, engines: dict[str, Engine], workspace: Path, local: TestClient
) -> None:
    again = create_app(home, engines, default_workspace=workspace)
    assert again.state.web.token != "start-token"
    with TestClient(again, base_url=f"http://127.0.0.1:{PORT}") as client:
        client.cookies.update(local.cookies)
        assert client.get("/api/overview").status_code == 401


def test_HW04_the_page_allows_no_inline_script(local: TestClient) -> None:
    page = local.get("/")
    assert page.status_code == 200
    assert page.headers["content-security-policy"] == CSP
    assert "script-src 'self'" in CSP
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", page.text, re.S)
    assert scripts
    assert all("src=" in attributes and not body.strip() for attributes, body in scripts)


def test_a_large_body_is_refused(local: TestClient) -> None:
    answer = local.post("/api/tasks", content=b"x" * 300_000, headers=CHANGE)
    assert answer.status_code == 413


def test_an_invalid_request_does_not_echo_what_was_sent(local: TestClient) -> None:
    answer = local.post("/api/login", json={"password": "hunter2-secret" * 40}, headers=CHANGE)
    assert answer.status_code == 422
    assert "hunter2" not in answer.text


# --- HW02: hosted accounts and owners -----------------------------------------------------------


def test_HW02_signup_needs_an_invite_and_each_invite_works_once(
    home: Home, hosted_app: FastAPI
) -> None:
    code = auth.create_invite(home)
    with TestClient(hosted_app, base_url="https://testserver") as client:
        body = {"invite": "made-up", "name": "mallory", "password": "long enough pw"}
        assert client.post("/api/signup", json=body, headers=CHANGE).status_code == 403
        body["invite"] = code
        answer = client.post("/api/signup", json=body, headers=CHANGE)
        assert answer.status_code == 200
        cookie = answer.headers["set-cookie"]
        assert cookie.startswith("__Host-worker=")
        assert {"secure", "httponly", "samesite=strict"} <= {
            part.strip().lower() for part in cookie.split(";")
        }
        again = client.post("/api/signup", json={**body, "name": "other"}, headers=CHANGE)
        assert again.status_code == 403
    dump = "\n".join(home.db.read().iterdump())
    for secret in ("long enough pw", code, cookie.split("=", 1)[1].split(";")[0]):
        assert secret not in dump


def test_HW02_sessions_expire_and_logout_ends_them(person: People, home: Home) -> None:
    asha = person("asha")
    token = asha.cookies["__Host-worker"]
    assert asha.get("/api/overview").status_code == 200
    asha.post("/api/logout", headers=CHANGE)
    asha.cookies.set("__Host-worker", token)
    assert asha.get("/api/overview").status_code == 401
    owner = str(home.db.read().execute("SELECT id FROM people WHERE name = 'asha'").fetchone()[0])
    expired = auth.open_session(home, owner, days=-1)
    assert auth.session_owner(home, expired) is None


def test_HW02_failed_sign_ins_are_limited(person: People, hosted_app: FastAPI) -> None:
    person("asha")
    with TestClient(hosted_app, base_url="https://testserver") as client:
        body = {"name": "asha", "password": "wrong password"}
        codes = [client.post("/api/login", json=body, headers=CHANGE) for _ in range(6)]
        assert [c.status_code for c in codes] == [401] * 5 + [429]
        right = {"name": "asha", "password": "asha-password"}
        assert client.post("/api/login", json=right, headers=CHANGE).status_code == 429


def test_HW02_the_hosted_page_never_offers_a_model_account_login(hosted_app: FastAPI) -> None:
    """R11. The only sign-in to the harness is its own name and password. The one "oauth" path is
    where a service that a bot is connected to sends the browser back."""
    paths = {r.path for r in hosted_app.routes if isinstance(r, APIRoute)}
    named = [p for p in paths if re.search("oauth|claude|chatgpt|openai|anthropic", p, re.I)]
    assert named == ["/oauth/{issuer}/callback"]
    built = Path(views.__file__).parent / "static" / "assets"
    text = "".join(p.read_text("utf-8") for p in built.glob("*.js"))
    assert not re.search(r"claude\.ai|chatgpt|auth\.openai|console\.anthropic", text, re.I)
    assert not [p for p in backend.PRESETS if re.search("anthropic|openai|claude", p.url, re.I)]


SECRET = "victim-zebra-7731"
# The body each changing route needs, so that a refusal is about ownership and not a bad request.
BODIES: dict[str, dict[str, Any]] = {
    "/api/bots/{bot_id}/code-mode": {"on": True},
    "/api/chats/{chat_id}/messages": {"text": "hello"},
    "/api/chats/{chat_id}/stop": {},
    "/api/chats/{chat_id}/task": {"goal": "take over"},
    "/api/tasks/{task_id}/asks": {"question": "What did it find?"},
    "/api/tasks/{task_id}/limits": {"max_attempts": 40},
    "/api/tasks/{task_id}/accept": {"files": [["rules.txt", None, "sha256:0"]]},
    "/api/tasks/{task_id}/wake": {},
    "/api/tasks/{task_id}/cancel": {},
    "/api/tasks/{task_id}/answer": {"text": "yes"},
    "/api/tasks/{task_id}/confirm": {"yes": True},
    "/api/tasks/{task_id}/schedule": {"at": "2031-01-01T09:00:00Z"},
    "/api/approvals/{approval_id}": {"yes": True},
    "/api/names/{pair_id}/yes": {},
    "/api/names/{pair_id}/undo": {},
    "/api/skills/{digest}/approve": {},
    "/api/skills/{digest}/suspend": {},
    "/api/skills/{digest}/rollback": {},
    "/api/skills/{digest}/restore": {},
    "/api/skills/{digest}/expire": {},
    "/api/bots/{bot_id}": {"instructions": "take over"},
    "/api/people/{person}/disable": {},
    "/api/bots/{bot_id}/members": {"name": "intruder", "role": "admin"},
    "/api/bots/{bot_id}/members/{person}/remove": {},
    "/api/bots/{bot_id}/invite": {"role": "admin"},
    "/api/bots/{bot_id}/look": {"url": "https://mcp.example.com/mcp"},
    "/api/bots/{bot_id}/connections": {"name": "mine", "url": "https://mcp.example.com/mcp"},
    "/api/connections/{connection_id}/mode": {"mode": "per_person"},
    "/api/connections/{connection_id}/signin": {},
    "/api/connections/{connection_id}/refresh": {},
    "/api/connections/{connection_id}/tools": {"tool": "add_note", "policy": "allow", "pin": "p"},
    "/api/connections/{connection_id}/turn": {"on": False},
    "/api/connections/{connection_id}/edit": {"url": "https://mcp.example.com/other"},
    "/api/chats/{chat_id}/withdraw": {},
    "/api/schedules/{task_id}/pause": {},
    "/api/schedules/{task_id}/resume": {},
    "/api/schedules/{task_id}/job": {"run": ["x"], "seen": "x"},
    "/api/schedules/{task_id}/job/preview": {},
    "/api/schedules/{task_id}/run": {},
    "/api/schedules/{task_id}/remove": {},
    "/api/schedules/{task_id}/edit": {"every": "day 9am"},
    "/api/connections/{connection_id}/remove": {},
    # Setting up a bot (setup_routes.py).
    "/api/bots/{bot_id}/services": {
        "source": "text",
        "what": "https://mcp.example.com/mcp",
        "mark": "x",
    },
    "/api/connections/{connection_id}/command": {"words": ["node", "x.js"]},
    "/api/connections/{connection_id}/approve": {"digest": "x"},
    "/api/connections/{connection_id}/prepare": {},
    "/api/connections/{connection_id}/value": {"name": "KEY", "value": "x"},
    "/api/connections/{connection_id}/value-seen": {"name": "KEY", "plain": True},
    "/api/connections/{connection_id}/check": {},
    "/api/connections/{connection_id}/try": {"tool": "whoami"},
    "/api/bots/{bot_id}/skills": {"digest": "0" * 64},
    "/api/bots/{bot_id}/skills-zip": {},
    "/api/bots/{bot_id}/skills/{digest}/fetch": {},
    "/api/bots/{bot_id}/skills-decide": {"name": "x", "digest": "x", "yes": True},
    "/api/bots/{bot_id}/skills-remove": {"name": "x"},
    "/api/cards/{card_id}/start": {},
    "/api/cards/{card_id}/allow": {"sign_in_id": "x"},
    "/api/cards/{card_id}/key": {"key": "sk-intruder-key-000000"},
    "/api/cards/{card_id}/decide": {"yes": True, "sign_in_id": "x"},
    "/api/calls/{call_id}/cancel": {},
    "/api/signins/{sign_in_id}/remove": {},
}
# Pages of the site. They hold no data: the script in them asks the API with the cookie.
PAGES = {"/connect/{card_id}", "/oauth/{issuer}/callback"}
# Changing routes without an id in the path. A new one must be added here after a person has
# checked that it cannot touch anybody else's data.
CHECKED_POSTS = {
    "/api/login",
    "/api/logout",
    "/api/signup",
    "/api/chats",
    "/api/tasks",
    "/api/calendar/rotate",
    # Says what a rule means. It reads and stores nothing of anybody.
    "/api/schedules/preview",
    # Makes a bot of one's own, and only for who is an admin already.
    "/api/bots",
    # The same, from a file. Nothing of another bot is read (test_web_setup.py, HU08).
    "/api/bot-files",
    # Says what a pasted text means. It reads and stores nothing of anybody.
    "/api/services/read",
    # Ends only a sign-in that this person started in this browser (test_web_connect.py, HB04).
    "/api/signin/finish",
    # Answers only a sign-in that the same person made (test_web_connect.py, HB13).
    "/api/signin/confirm",
    # Stores two names for oneself, in one's own folder (test_web_record.py, HF20).
    "/api/names",
}
OPEN_TO_ALL = {"/api/about", "/api/me", "/api/login", "/api/logout", "/api/signup"}
# What concerns the computer itself. A hosted server does not have these routes at all.
LOCAL_ONLY = {
    # Undo changes files of this computer.
    ("GET", "/api/undo"),
    ("GET", "/api/undo/diff"),
    ("GET", "/api/undo/said"),
    ("POST", "/api/undo"),
    ("POST", "/api/ask-pairs"),
    ("POST", "/api/proof"),
    ("GET", "/api/work"),
    ("POST", "/api/work/pause"),
    ("POST", "/api/work/go-on"),
    ("POST", "/api/work/stop"),
    ("POST", "/api/awake"),
    ("POST", "/api/engines/look"),
    ("POST", "/api/folder"),
    ("GET", "/api/models"),
    ("POST", "/api/models/{choice_id}"),
    ("POST", "/api/models/{choice_id}/stop"),
    ("GET", "/api/saved"),
    ("GET", "/api/saved/{key}"),
    ("POST", "/api/saved/{key}/yes"),
    ("POST", "/api/saved/{key}/no"),
    ("POST", "/api/saved/{key}/off"),
    # The places of skills, publishing and measuring belong to this computer (docs/SKILLS.md).
    ("GET", "/api/registry"),
    ("GET", "/api/registry/search"),
    ("GET", "/api/registry/updates"),
    ("POST", "/api/registry/add"),
    ("POST", "/api/registry/starters"),
    ("POST", "/api/registry/places"),
    ("POST", "/api/registry/places/remove"),
    ("POST", "/api/registry/install"),
    ("POST", "/api/registry/update"),
    ("POST", "/api/registry/daily"),
    ("POST", "/api/registry/measure/plan"),
    ("POST", "/api/registry/measure/start"),
    ("GET", "/api/skills/{digest}/text"),
    ("GET", "/api/skills/{digest}/publish"),
    ("POST", "/api/skills/{digest}/publish"),
    ("POST", "/api/skills/{digest}/unpublish"),
    ("GET", "/api/skills/{digest}/measure"),
    ("POST", "/api/skills/{digest}/leave-out"),
}
# Says nothing but whether this server knows a key that only this user can read.
OPEN_LOCALLY = {"/api/proof"}


def _victim(person: People, home: Home, app: FastAPI) -> tuple[TestClient, dict[str, str]]:
    victim = person("victim")
    chat = victim.post("/api/chats", json={"engine": "native"}, headers=CHANGE).json()["id"]
    victim.post(f"/api/chats/{chat}/messages", json={"text": SECRET}, headers=CHANGE)
    wait_for(lambda: not victim.get(f"/api/chats/{chat}").json()["busy"])
    form = {"goal": SECRET, "title": SECRET}
    task = victim.post("/api/tasks", json=form, headers=CHANGE).json()["id"]
    approval = approvals.ask(home, task, "send", {"to": SECRET})
    secret = victim.get("/api/calendar").json()["path"].split("/")[-1].removesuffix(".ics")
    two = {"name": SECRET, "other": "billing"}
    pair = victim.post("/api/names", json=two, headers=CHANGE).json()["id"]
    ids = {"chat_id": chat, "task_id": task, "approval_id": approval, "secret": secret}
    ids["pair_id"] = pair
    ids |= victims_bot(home, chat)
    return victim, ids


def victims_bot(home: Home, chat: str) -> dict[str, str]:
    """A bot of the victim with a connection, a sign-in, a card and a waiting call."""
    owner = str(home.db.read().execute("SELECT id FROM people WHERE name = 'victim'").fetchone()[0])
    bot = bots.create(home, LOCAL_OWNER, SECRET)
    bots.add_member(home, LOCAL_OWNER, bot, owner, "admin")
    connection = connections.add(
        home, owner, bot, "notes", "https://mcp.example.com/mcp", auth="key"
    )
    card = signin.ask(home, owner, connection)
    with home.db.tx() as tx:
        held = rows.link(tx, connection)
        signed = rows.record_sign_in(
            tx, held, held.principal(owner), owner, scopes=(), account=SECRET
        )
        run = tx.execute("SELECT id FROM runs WHERE chat_id = ?", (chat,)).fetchone()["id"]
        tx.execute(
            "INSERT INTO calls(id, connection_id, epoch, mode, actor, run_id, chat_id, tool,"
            " args_hash, args_shown, status, created_at, expires_at)"
            " VALUES ('call_victim',?,1,'shared',?,?,?,'add_note','h',?,'needs_approval',?,?)",
            (connection, owner, run, chat, SECRET, now(), "2999-01-01T00:00:00Z"),
        )
    return {
        "bot_id": bot,
        "connection_id": connection,
        "card_id": card,
        "sign_in_id": signed,
        "call_id": "call_victim",
        "person": owner,
    }


def _walk(app: FastAPI) -> list[tuple[str, str]]:
    found = []
    for route in app.routes:
        if isinstance(route, Mount):
            assert route.path == "/assets", f"a new mount needs an owner check: {route.path}"
            continue
        assert isinstance(route, APIRoute), f"a new kind of route needs a check: {route!r}"
        assert route.methods
        found += [(method, route.path) for method in route.methods]
    return found


def test_HW02_nobody_reads_streams_or_changes_anothers_work(
    person: People, home: Home, hosted_app: FastAPI
) -> None:
    victim, ids = _victim(person, home, hosted_app)
    intruder = person("intruder")
    before = victim.get(f"/api/tasks/{ids['task_id']}").json()
    leaks = [value for name, value in ids.items() if name != "person"] + [SECRET]
    walked = _walk(hosted_app)
    assert len(walked) > 25

    for method, path in walked:
        names = re.findall(r"{(\w+)}", path)
        if path in PAGES:
            url = path.format(**{**ids, "issuer": "x"})
            assert intruder.get(url).text == intruder.get("/").text, path
            continue
        if names == ["secret"]:
            # The secret is the whole credential of the feed, so only a wrong one is tried.
            assert intruder.get(path.replace("{secret}", "wrong")).status_code == 404
            continue
        if names:
            assert set(names) <= {*ids, "digest"}, f"{path}: say whose this id is"
            url = path.format(**{**ids, "digest": "sha256:" + "0" * 64})
            unknown = path.format(**{name: "nothing_here" for name in names})
            body = BODIES.get(path) if method == "POST" else None
            assert method == "GET" or body is not None, f"{method} {path}: give its body here"
            answer = intruder.request(method, url, json=body, headers=CHANGE)
            other = intruder.request(method, unknown, json=body, headers=CHANGE)
            expected = 403 if names == ["digest"] else 404
            assert answer.status_code == expected, (method, path, answer.text)
            assert answer.json() == other.json(), "unknown and not yours must look the same"
            continue
        if method == "GET":
            answer = intruder.get(path)
            assert not [x for x in leaks if x in answer.text], (path, answer.text[:500])
        else:
            assert path in CHECKED_POSTS, f"{method} {path}: not yet checked for owners"

    for query in (f"task={ids['task_id']}", f"chat={ids['chat_id']}"):
        assert intruder.get(f"/api/events?{query}").status_code == 404
    mine = victim.get("/api/events?after=0").text
    assert SECRET in mine, "the stream works for its owner, so an empty one means something"
    assert SECRET not in intruder.get("/api/events?after=0").text
    assert victim.get(f"/api/tasks/{ids['task_id']}").json() == before
    assert [p["id"] for p in victim.get("/api/names").json()["pairs"]] == [ids["pair_id"]]


def test_HW02_without_a_login_there_is_no_data(
    person: People, home: Home, hosted_app: FastAPI
) -> None:
    _, ids = _victim(person, home, hosted_app)
    with TestClient(hosted_app, base_url="https://testserver") as nobody:
        for method, path in _walk(hosted_app):
            if not path.startswith("/api") or path in OPEN_TO_ALL:
                continue
            url = path.format(**{**ids, "digest": "d", "issuer": "x"})
            body = BODIES.get(path) if method == "POST" else None
            if method == "POST" and body is None:
                body = {"goal": "x"} if path == "/api/tasks" else {}
            answer = nobody.request(method, url, json=body, headers=CHANGE)
            assert answer.status_code == 401, (method, path, answer.text)
        assert nobody.get("/api/me").json() == {"signed_in": False, "hosted": True}


def test_HW03_what_concerns_the_computer_is_only_there_locally(
    person: People, hosted_app: FastAPI, local_app: FastAPI
) -> None:
    assert set(_walk(local_app)) - set(_walk(hosted_app)) == LOCAL_ONLY
    asha = person("asha")
    with TestClient(local_app, base_url=f"http://127.0.0.1:{PORT}") as nobody:
        for method, path in sorted(LOCAL_ONLY):
            hosted = asha.request(method, path, json={}, headers=CHANGE)
            assert hosted.status_code == 404, (path, hosted.text)
            if path not in OPEN_LOCALLY:
                local = nobody.request(method, path, json={}, headers=CHANGE)
                assert local.status_code == 401, (path, local.text)


def test_HW02_open_live_views_are_limited(home: Home, engines: dict[str, Engine]) -> None:
    app = create_app(home, engines, token="t", max_streams=0)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        client.post("/api/login", json={"token": "t"}, headers=CHANGE)
        assert client.get("/api/events").status_code == 429


# --- HW03: hosted runs nothing on the server ----------------------------------------------------


@pytest.mark.parametrize("engine", ["claude", "codex", "shell", "made-up"])
def test_HW03_hosted_refuses_local_engines(person: People, engine: str) -> None:
    asha = person("asha")
    for path, body in (
        ("/api/chats", {"engine": engine}),
        ("/api/tasks", {"engine": engine, "goal": "g"}),
    ):
        assert asha.post(path, json=body, headers=CHANGE).status_code == 403
    assert [e["name"] for e in asha.get("/api/engines").json()] == ["native"]


def test_HW03_a_chat_with_a_local_engine_cannot_be_used_hosted(
    person: People, home: Home, hosted_app: FastAPI
) -> None:
    """For example one made by the command line on the same data folder."""
    asha = person("asha")
    chat = asha.post("/api/chats", json={"engine": "native"}, headers=CHANGE).json()["id"]
    with home.db.tx() as tx:
        tx.execute("UPDATE chats SET engine = 'claude' WHERE id = ?", (chat,))
    answer = asha.post(f"/api/chats/{chat}/messages", json={"text": "hi"}, headers=CHANGE)
    assert answer.status_code == 403
    assert hosted_app.state.web.engines.keys() == {"native"}


@pytest.mark.parametrize(
    "form",
    [
        {"checks": [{"kind": "command", "argv": ["whoami"]}]},
        {"checks": [{"kind": "http", "url": "http://169.254.169.254/"}]},
        {"checks": [{"kind": "file", "path": "/etc/passwd"}]},
        {"checks": [{"kind": "file", "path": "../../worker.db"}]},
        {"checks": [{"kind": "file", "path": "C:\\Windows\\win.ini"}]},
        {"checks": [{"kind": "receipt", "path": "\\\\host\\share", "public_key": "k"}]},
        {"protected": ["../*"]},
        {"access": "workspace_write"},
        {"access": "full"},
    ],
)
def test_HW03_hosted_refuses_checks_and_access_that_run_or_reach_out(
    person: People, form: dict[str, Any]
) -> None:
    asha = person("asha")
    answer = asha.post("/api/tasks", json={"goal": "g", **form}, headers=CHANGE)
    assert answer.status_code == 403, answer.text
    assert asha.get("/api/tasks").json() == []


def test_HW03_hosted_takes_no_folder_path_and_shows_none(person: People, home: Home) -> None:
    asha = person("asha")
    body = {"engine": "native", "workspace": str(home.path)}
    assert asha.post("/api/chats", json=body, headers=CHANGE).status_code == 400
    task = asha.post("/api/tasks", json={"goal": "g"}, headers=CHANGE).json()["id"]
    detail = asha.get(f"/api/tasks/{task}")
    assert detail.json()["workspace"] is None
    assert str(home.path) not in json.dumps(detail.json())
    stored = home.db.read().execute("SELECT workspace FROM tasks WHERE id = ?", (task,))
    assert Path(stored.fetchone()[0]).parent == home.path / "workspaces"


def test_HW03_hosted_runs_are_read_only(person: People, hosted_app: FastAPI) -> None:
    asha = person("asha")
    chat = asha.post("/api/chats", json={"engine": "native"}, headers=CHANGE).json()["id"]
    asha.post(f"/api/chats/{chat}/messages", json={"text": "hi"}, headers=CHANGE)
    wait_for(lambda: not asha.get(f"/api/chats/{chat}").json()["busy"])
    metered = hosted_app.state.web.engines["native"]
    assert [r.access for r in metered.engine.requests] == ["read_only"]


async def test_hosted_engines_refuse_a_run_without_an_owner_or_over_the_daily_limit(
    home: Home, tmp_path: Path
) -> None:
    inner = FakeEngine()
    metered = Metered(inner, home, HostedLimits(daily_tokens=10))
    request = RunRequest(run_id="run_unknown", prompt="p", cwd=tmp_path, access="full")
    events = [e async for e in metered.run(request)]
    assert len(events) == 1
    assert isinstance(events[0], Finished)
    assert events[0].status == "error"
    assert inner.requests == []


def test_hosted_stops_at_the_daily_token_limit_and_the_open_task_limit(home: Home) -> None:
    app = create_app(
        home,
        {"native": FakeEngine("native")},
        hosted=True,
        allowed_hosts=["testserver"],
        hosted_limits=HostedLimits(max_open_tasks=1, daily_tokens=1000),
    )
    with TestClient(app, base_url="https://testserver") as client:
        body = {"invite": auth.create_invite(home), "name": "asha", "password": "asha-password"}
        client.post("/api/signup", json=body, headers=CHANGE)
        chat = client.post("/api/chats", json={"engine": "native"}, headers=CHANGE).json()["id"]
        say = f"/api/chats/{chat}/messages"
        assert client.post(say, json={"text": "one"}, headers=CHANGE).status_code == 202
        wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"])
        over = client.post(say, json={"text": "two"}, headers=CHANGE)
        assert over.status_code == 429
        assert "token limit" in over.json()["detail"]
        assert client.post("/api/tasks", json={"goal": "a"}, headers=CHANGE).status_code == 200
        second = client.post("/api/tasks", json={"goal": "b"}, headers=CHANGE)
        assert second.status_code == 429


def test_hosted_people_see_skills_but_cannot_change_them(
    person: People, home: Home, tmp_path: Path
) -> None:
    from theworker_harness.skills import registry

    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: tidy-notes\ndescription: Keeps notes short.\n---\n\nBe brief.\n", "utf-8"
    )
    digest = registry.add(home, folder, origin=str(folder))
    before = registry.show(home, digest)
    asha = person("asha")
    listed = asha.get("/api/skills").json()
    assert listed["can_change"] is False
    assert [s["name"] for s in listed["skills"]] == ["tidy-notes"]
    assert str(tmp_path) not in json.dumps(listed)
    for action in ("approve", "suspend", "rollback"):
        answer = asha.post(f"/api/skills/{digest}/{action}", json={}, headers=CHANGE)
        assert answer.status_code == 403
        assert "operator" in answer.json()["detail"]
    after = registry.show(home, digest)
    assert (after.status, after.approved) == (before.status, False)


def test_R10_a_repeating_task_holds_a_place_for_its_run(home: Home) -> None:
    app = create_app(
        home,
        {"native": FakeEngine("native")},
        hosted=True,
        allowed_hosts=["testserver"],
        hosted_limits=HostedLimits(max_open_tasks=2),
    )
    with TestClient(app, base_url="https://testserver") as client:
        client.headers.update(CHANGE)
        body = {"invite": auth.create_invite(home), "name": "asha", "password": "asha-password"}
        assert client.post("/api/signup", json=body).status_code == 200
        repeating = {"goal": "Look again", "rule": "FREQ=DAILY"}
        assert client.post("/api/tasks", json=repeating).status_code == 200
        assert client.post("/api/tasks", json={"goal": "One more"}).status_code == 429


def test_R11_behind_a_proxy_only_the_address_it_added_is_counted(
    home: Home, hosted_app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "_SCRYPT_N", 2**10)
    client = TestClient(
        hosted_app, base_url="https://testserver", client=("127.0.0.1", 50_000), headers=CHANGE
    )

    def wrong(n: int, forwarded: str) -> int:
        body = {"name": f"nobody{n}", "password": "wrong-password"}
        headers = {"X-Forwarded-For": forwarded} if forwarded else {}
        return client.post("/api/login", json=body, headers=headers).status_code

    with client:
        # What the client wrote itself stands before the proxy's entry and changes nothing.
        answers = [wrong(n, f"10.0.0.{n}, 203.0.113.9") for n in range(21)]
        assert answers == [401] * 20 + [429]
        assert wrong(30, "203.0.113.10") == 401
        # A proxy that names no address must not turn everybody into one address.
        assert [wrong(n, "") for n in range(40, 65)] == [401] * 25


def test_R11_hosted_shows_no_model_name_or_server_folder(home: Home) -> None:
    class Missing(FakeEngine):
        def probe(self) -> Capabilities:
            detail = f"There is no key for secret-model in {home.config_file}."
            return Capabilities("native", False, detail=detail)

    metered = Metered(Missing("native"), home, HostedLimits())
    detail = metered.probe().detail
    assert str(home.path) not in detail
    assert "secret-model" not in detail
    assert "operator" in detail


def test_HW02_a_hosted_person_changes_limits_only_within_the_operators(
    person: People, home: Home
) -> None:
    client = person("asha")
    first = {"goal": "Look", "max_tokens": 1000}
    made = client.post("/api/tasks", json=first, headers=CHANGE)
    url = f"/api/tasks/{made.json()['id']}/limits"
    for refused in ({"max_attempts": 51}, {"max_tokens": 10**9}, {"max_tokens": None}):
        assert client.post(url, json=refused, headers=CHANGE).status_code == 403, refused
    assert client.post(url, json={}, headers=CHANGE).status_code == 400
    allowed = {"max_tokens": 500_000, "max_attempts": 50, "max_microusd": None}
    assert client.post(url, json=allowed, headers=CHANGE).status_code == 200
    limits = client.get(url.removesuffix("/limits")).json()["limits"]
    assert (limits["max_tokens"], limits["max_attempts"]) == (500_000, 50)
    too_many = {"goal": "Look", "max_attempts": 51}
    assert client.post("/api/tasks", json=too_many, headers=CHANGE).status_code == 403


def test_HW01_protected_files_are_accepted_only_as_they_were_shown(
    local: TestClient, home: Home, workspace: Path
) -> None:
    (workspace / "rules.txt").write_text("one\n", "utf-8")
    form = {"goal": "Keep the rules", "protected": ["rules.txt"], "engine": "fake"}
    task = local.post("/api/tasks", json=form, headers=CHANGE).json()["id"]
    (workspace / "rules.txt").write_text("two\n", "utf-8")
    shown = local.get(f"/api/tasks/{task}").json()["changed_files"]
    assert [f[0] for f in shown] == ["rules.txt"]
    (workspace / "rules.txt").write_text("three\n", "utf-8")
    url = f"/api/tasks/{task}/accept"
    assert local.post(url, json={"files": shown}, headers=CHANGE).status_code == 409
    shown = local.get(f"/api/tasks/{task}").json()["changed_files"]
    assert local.post(url, json={"files": shown}, headers=CHANGE).status_code == 200
    detail = local.get(f"/api/tasks/{task}").json()
    assert detail["changed_files"] == []
    assert "contract_set" in [e["type"] for e in detail["events"]]


@pytest.mark.parametrize(
    "why", ["the daily limit", "a refused connection", "no price for a money limit"]
)
def test_R10_a_hosted_run_that_reached_no_model_is_not_counted(home: Home, why: str) -> None:
    class Refusing:
        name = "refusing"
        priced = False

        async def stream(
            self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
        ) -> AsyncGenerator[TextDelta | Reply, None]:
            raise ModelError("The connection was refused.", maybe_billed=False)
            yield TextDelta("")

    owner = auth.signup(home, auth.create_invite(home), "asha", "asha-password")
    money = Limits(max_microusd=1000 if why == "no price for a money limit" else None)
    limits = HostedLimits(daily_tokens=0 if why == "the daily limit" else 500_000)
    engine = Metered(NativeEngine(home, Refusing()), home, limits)
    folder = workspace_for(home, owner)
    task = tasks.create(home, owner, "Look", folder, engine="native", limits=money)
    asyncio.run(tick.tick(home, {"native": engine}))
    run = tasks.runs(home, owner, task)[0]
    assert (run.usage, run.cost_microusd) == (Usage(), 0), run


_RAW = "POST https://admin:hunter2-pass@gateway.internal/v1?api_key=zz-9150-raw failed"


class _Refuses:
    """An engine whose provider answers with an address and a key in its words."""

    name = "fake"
    stopped: str | None = None

    def probe(self) -> Capabilities:
        return Capabilities(name="fake", available=True, version="1.0")

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        yield Started(session_id="s1", model="m")
        yield Note("engine_error", {"message": _RAW})
        yield Note("retry", {"attempt": 1, "error": _RAW})
        yield Note("unreadable_output", {"line": _RAW})
        yield Finished(status="error", text="", error=_RAW, stopped=self.stopped)  # type: ignore[arg-type]


@pytest.mark.parametrize("stopped", [None, "down", "key"])
def test_HW03_a_providers_own_words_stay_in_the_log_and_off_the_page(
    local: TestClient, home: Home, engines: dict[str, Engine], stopped: str | None
) -> None:
    engine = _Refuses()
    engine.stopped = stopped
    engines["fake"] = engine
    form = {"goal": "Look", "every": "day 9am", "tz": "UTC", "engine": "fake"}
    schedule = local.post("/api/tasks", json=form, headers=CHANGE).json()["id"]
    run = local.post(f"/api/schedules/{schedule}/run", json={}, headers=CHANGE).json()["id"]
    asyncio.run(tick.tick(home, engines))
    chat = local.post("/api/chats", json={"engine": "fake"}, headers=CHANGE).json()["id"]
    local.post(f"/api/chats/{chat}/messages", json={"text": "Hello"}, headers=CHANGE)
    wait_for(lambda: not local.get(f"/api/chats/{chat}").json()["busy"])

    paths = ["/api/events?after=0", "/api/overview", "/api/schedules", "/api/tasks"]
    paths += [f"/api/tasks/{run}", f"/api/chats/{chat}", f"/api/schedules/{schedule}"]
    replies = {path: local.get(path).text for path in paths}
    for path, text in replies.items():
        for secret in ("hunter2", "zz-9150", "gateway.internal"):
            assert secret not in text, path
    assert '"error"' in replies["/api/events?after=0"]
    said = "does not answer" if stopped == "down" else "refused the key"
    assert (said if stopped else "The log on the computer") in replies["/api/events?after=0"]
    stored = "\n".join(
        r["data"] for r in home.db.read().execute("SELECT data FROM events WHERE type = 'finished'")
    )
    assert "gateway.internal" in stored  # the person who runs the server can still find out
