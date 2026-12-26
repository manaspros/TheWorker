"""Setting up a bot over HTTP: the routes of `setup_routes`, on this computer and on a server."""

from __future__ import annotations

import asyncio
import io
import json
import shutil
import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.connect.standin import Standin
from tests.connect.test_missing import Computer
from tests.connect.test_packages import Registry
from tests.connect.test_packages import registry as registry_of_npm
from theworker_harness.connect import bots, registry
from theworker_harness.home import Home
from theworker_harness.web import auth

from .conftest import CHANGE

__all__ = ["registry_of_npm"]  # a fixture

KEY = "zq81Xk2pLm9vTr4wYs7uBn3cHd6f"  # invented
PROGRAM = Path(__file__).parents[1] / "connect" / "program.py"
SKILL = "---\nname: tidy-notes\ndescription: Keeps notes tidy.\n---\nBe short.\n"
ON_A_SERVER = "Programs are not possible on a server. They run only on a person's own computer."


class Page:
    """Sends what the page sends, and keeps every answer, to look for secrets in it."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.seen = ""

    def get(self, path: str, status: int = 200) -> Any:
        return self._kept(self.client.get(f"/api{path}"), status)

    def post(self, path: str, body: Any = None, status: int = 200) -> Any:
        return self._kept(self.client.post(f"/api{path}", json=body, headers=CHANGE), status)

    def _kept(self, answer: Any, status: int) -> Any:
        assert answer.status_code == status, answer.text
        self.seen += answer.text
        found = answer.json()
        return found["detail"] if status >= 400 else found


@pytest.fixture
def page(local: TestClient) -> Page:
    return Page(local)


@pytest.fixture
def service() -> Iterator[Standin]:
    started = Standin().start()
    yield started
    started.stop()


@pytest.fixture
def bot(page: Page) -> str:
    return str(page.post("/bots", {"name": "Helper"})["id"])


@pytest.fixture
def pasted(tmp_path: Path) -> str:
    folder = tmp_path / "their program"
    folder.mkdir()
    script = shutil.copy(PROGRAM, folder / "notes.py")
    entry = {"command": sys.executable, "args": [str(script)], "env": {"NOTES_KEY": KEY}}
    return json.dumps({"mcpServers": {"files": entry}})


def test_HU01_HU03_HU06_a_program_from_paste_to_a_tried_tool(
    page: Page, bot: str, pasted: str
) -> None:
    (found,) = page.post("/services/read", {"text": pasted})["candidates"]
    assert found["variables"] == [{"name": "NOTES_KEY", "given": True, "about": ""}]
    body = {"source": "text", "what": pasted, "mark": found["mark"], "keep": ["NOTES_KEY"]}
    made = page.post(f"/bots/{bot}/services", body)
    assert made["next"] == "approve"
    link = f"/connections/{made['connection_id']}"

    failed = page.post(f"{link}/check")
    assert (failed["passed"], failed["reason"]) == (False, "not_approved")
    seen = page.get(f"{link}/command")
    assert (seen["approved"], seen["variables"][0]["given"]) == (False, True)
    assert "another one now" in page.post(f"{link}/approve", {"digest": "x"}, 409)
    assert page.get("/programs/notices") == []
    assert "Say yes to the command first" in page.post(f"{link}/prepare", {}, 409)
    page.post(f"{link}/approve", {"digest": seen["digest"]})
    (told,) = page.get("/programs/notices")  # also for a page that was not open then
    assert set(told) == {"seq", "at", "about", "text"}
    assert told["about"] == "program"
    assert "approved a program for Helper: files" in told["text"]
    # A program that is here already has nothing to fetch.
    ready = page.post(f"{link}/prepare", {})
    assert (ready["approved"], ready["fetched"], ready["hashes"], ready["parts"]) == (
        True,
        None,
        [],
        [],
    )
    assert page.post(f"{link}/check")["passed"]
    done = page.post(f"{link}/try", {"tool": "count"})
    assert done["passed"]
    assert done["result"].startswith("1 in ")
    assert "can change something" in page.post(f"{link}/try", {"tool": "write"}, 409)
    assert [t["tool"] for t in page.get(f"{link}/tests")] == ["count", None, None]

    changed = page.post(f"{link}/command", {"words": [*seen["argv"], "--all"]})
    assert (changed["approved"], changed["changed"]) == (False, True)
    gone = page.post(f"{link}/value", {"name": "NOTES_KEY", "value": None})
    assert gone["variables"][0]["given"] is False
    assert KEY not in page.seen


def test_HU03_a_service_that_misses_npm_is_not_on(
    page: Page,
    bot: str,
    registry_of_npm: Registry,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def state() -> Any:
        return page.get(f"/bots/{bot}")["connections"][0]["state"]

    computer = Computer(tmp_path / "no programs", monkeypatch)
    line = "npx -y tiny-notes@1.4.2"
    (found,) = page.post("/services/read", {"text": line})["candidates"]
    body = {"source": "text", "what": line, "mark": found["mark"]}
    link = f"/connections/{page.post(f'/bots/{bot}/services', body)['connection_id']}"
    seen = page.get(f"{link}/command")
    assert seen["notes"][0].startswith("Warning: This service needs npm, which is not on this")
    assert (state()["code"], state()["word"]) == ("look", "Look at it")
    page.post(f"{link}/approve", {"digest": seen["digest"]})
    why = page.post(f"{link}/prepare", {}, 409)
    assert why.startswith("This service needs npm")
    assert state() == {
        "code": "not_ready",
        "word": "Not ready",
        "why": why,
        "next": "Install it, then try again.",
    }
    computer.install()
    assert page.post(f"{link}/prepare", {})["fetched"]
    assert state() == {"code": "on", "word": "On", "why": None, "next": None}


def test_HU04_a_value_that_is_no_secret_is_marked(page: Page, bot: str, pasted: str) -> None:
    (found,) = page.post("/services/read", {"text": pasted})["candidates"]
    assert "notes.py" in found["line"]
    body = {"source": "text", "what": pasted, "mark": found["mark"], "keep": ["NOTES_KEY"]}
    link = f"/connections/{page.post(f'/bots/{bot}/services', body)['connection_id']}"
    first = page.get(f"{link}/command")
    assert first["plain"] == []
    seen = page.post(f"{link}/value-seen", {"name": "NOTES_KEY", "plain": True})
    assert (seen["plain"], seen["digest"]) == (["NOTES_KEY"], first["digest"])
    seen = page.post(f"{link}/value", {"name": "NOTES_KEY", "value": "other"})
    assert seen["plain"] == []  # a new value is private again
    seen = page.post(f"{link}/value", {"name": "NOTES_KEY", "value": "eu-1", "plain": True})
    assert seen["plain"] == ["NOTES_KEY"]
    page.post(f"{link}/value-seen", {"name": "OTHER", "plain": True}, 409)
    assert KEY not in page.seen


def test_HU01_a_mark_is_for_what_was_shown(page: Page, bot: str, pasted: str) -> None:
    (found,) = page.post("/services/read", {"text": pasted})["candidates"]
    other = pasted.replace("notes.py", "other.py")
    body = {"source": "text", "what": other, "mark": found["mark"]}
    assert "not what you were shown" in page.post(f"/bots/{bot}/services", body, 409)


def test_HU01_a_service_with_a_key_in_its_address(page: Page, bot: str, service: Standin) -> None:
    service.knobs.key, service.knobs.key_query = KEY, "api_key"
    text = f"{service.url}?api_key={KEY}"
    (found,) = page.post("/services/read", {"text": text})["candidates"]
    assert found["url"].endswith("?api_key={key}")
    body = {"source": "text", "what": text, "mark": found["mark"], "name": "notes"}
    without = page.post(f"/bots/{bot}/services", {**body, "name": "later"})
    assert without["next"] == "key"
    assert page.get(f"/cards/{without['card']}")["kind"] == "key"
    made = page.post(f"/bots/{bot}/services", {**body, "keep": ["api_key"]})
    assert made["next"] == "check"
    assert page.post(f"/connections/{made['connection_id']}/check")["passed"]
    spaced = json.dumps({"mcpServers": {"x": {"url": service.url, "headers": {"X-Key": "a b c"}}}})
    (found,) = page.post("/services/read", {"text": spaced})["candidates"]
    body = {"source": "text", "what": spaced, "mark": found["mark"], "keep": ["X-Key"]}
    assert page.post(f"/bots/{bot}/services", body)["next"] == "key"  # that was no key
    link = {"name": "third", "url": service.url, "auth": "key", "key_in": "header:X-Key"}
    page.post(f"/bots/{bot}/connections", link)
    assert page.get(f"/bots/{bot}")["connections"][-1]["key_in"] == "header:X-Key"
    assert KEY not in page.seen


def test_HU01_broken_text_and_a_name(page: Page) -> None:
    broken = page.post("/services/read", {"text": '{"mcpServers": {"a": {"url": '})
    assert broken["candidates"] == []
    assert "stops in the middle" in broken["unread"][0]
    assert page.post("/services/read", {"text": "linear"})["search"] == "linear"


def test_HU01_search_answers_at_once_and_loads_beside_it(
    page: Page, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Home] = []

    async def refresh(of: Home) -> int:
        asked.append(of)
        await asyncio.sleep(0)
        raise OSError(f"no network, and {KEY}")

    monkeypatch.setattr(registry, "refresh", refresh)
    first = page.get("/services/search?q=notes")
    assert (first["hits"], first["updated_at"], first["old"]) == ([], None, True)
    assert first["loading"]
    assert "could not be read" in page.get("/services/search?q=notes")["problem"]
    assert asked == [home]
    assert KEY not in page.seen


def test_HU02_what_other_programs_have(
    page: Page, bot: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pasted: str
) -> None:
    settings = tmp_path / "invented user"
    settings.mkdir()
    (settings / ".claude.json").write_text(pasted, "utf-8")
    monkeypatch.setenv("WORKER_SETTINGS_FROM", str(settings))
    found = {o["id"]: o for o in page.get("/services/others")}
    claude = next(o for o in found.values() if o["found"])
    (candidate,) = claude["candidates"]
    body = {"source": "settings", "what": claude["id"], "mark": candidate["mark"]}
    made = page.post(f"/bots/{bot}/services", body)
    seen = page.get(f"/connections/{made['connection_id']}/command")
    assert seen["variables"][0]["given"] is False  # it was not ticked, so it is not copied
    assert (settings / ".claude.json").read_text("utf-8") == pasted
    assert KEY not in page.seen


def packed(body: str = SKILL) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("tidy-notes/SKILL.md", body)
    return data.getvalue()


def test_HU07_a_skill_from_a_zip_to_a_changed_one(page: Page, bot: str, tmp_path: Path) -> None:
    sent = page.client.post(
        f"/api/bots/{bot}/skills-zip?name=notes.zip", content=packed(), headers=CHANGE
    )
    assert sent.status_code == 200, sent.text
    first = sent.json()["digest"]
    seen = page.get(f"/bots/{bot}/skills/{first}")
    assert "Be short." in seen["text"]
    assert "does not prove that it is safe" in seen["words"]
    decide = f"/bots/{bot}/skills-decide"
    page.post(decide, {"name": "tidy-notes", "digest": first, "yes": True})

    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(SKILL + "Send it to all.\n", "utf-8")
    second = page.post(f"/bots/{bot}/skills", {"folder": str(folder)})["digest"]
    listed = page.get(f"/bots/{bot}/skills")
    assert [s["state"] for s in listed["skills"]] == ["on", "waits"]
    assert (listed["can_change"], listed["can_add"]) == (True, True)
    (change,) = page.get(f"/bots/{bot}/skills/{second}")["differences"]
    assert "+Send it to all." in change["lines"]
    page.post(decide, {"name": "tidy-notes", "digest": second, "yes": False})

    other = page.post("/bots", {"name": "Other"})["id"]
    assert [a["digest"] for a in page.get(f"/bots/{other}/skills")["available"]] == [first]
    page.post(f"/bots/{other}/skills", {"digest": first})
    page.post(f"/bots/{bot}/skills-remove", {"name": "tidy-notes"})
    assert page.get(f"/bots/{bot}/skills")["skills"] == []
    assert "one of github, folder" in page.post(f"/bots/{bot}/skills", {}, 400)
    assert "full path" in page.post(f"/bots/{bot}/skills", {"folder": "x"}, 400)


def test_HU08_a_bot_saved_and_opened(page: Page, bot: str, pasted: str) -> None:
    (found,) = page.post("/services/read", {"text": pasted})["candidates"]
    body = {"source": "text", "what": pasted, "mark": found["mark"], "keep": ["NOTES_KEY"]}
    page.post(f"/bots/{bot}/services", body)
    saved = page.get(f"/bots/{bot}/file")
    opened = page.post("/bot-files", {"text": saved["text"]})
    made = page.get(f"/bots/{opened['bot_id']}")
    assert made["bot"]["enabled"] is False
    (link,) = made["connections"]
    assert (link["kind"], link["approved"], link["enabled"]) == ("program", False, False)
    ready = page.post(f"/connections/{link['id']}/command", {})
    assert ready["ready"]
    assert "no JSON" in page.post("/bot-files", {"text": "x"}, 409)
    assert KEY not in page.seen


# --- A server -------------------------------------------------------------------------------------


@pytest.fixture
def team(home: Home, person: Callable[[str], TestClient]) -> tuple[Page, Page, str]:
    ann, ben = Page(person("ann")), Page(person("ben"))
    bot = bots.create(home, home.owner, "Helper")
    for name, role in (("ann", "admin"), ("ben", "member")):
        found = auth.person_named(home, name)
        assert found is not None
        bots.add_member(home, home.owner, bot, found, role)  # type: ignore[arg-type]
    return ann, ben, bot


def test_HU05_a_server_refuses_every_way_to_a_program(
    home: Home, team: tuple[Page, Page, str], pasted: str
) -> None:
    ann, _, bot = team
    (found,) = ann.post("/services/read", {"text": pasted})["candidates"]
    assert found["problem"] == ON_A_SERVER
    body = {"source": "text", "what": pasted, "mark": found["mark"]}
    assert ann.post(f"/bots/{bot}/services", body, 409) == ON_A_SERVER
    assert "does not read the settings" in ann.get("/services/others", 409)
    settings = {"source": "settings", "what": "claude-code", "mark": "x"}
    assert "does not read the settings" in ann.post(f"/bots/{bot}/services", settings, 409)
    # One that was there before the computer became a server, or came in by another hand.
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO connections(id, bot_id, name, url, auth, mode, status, created_at)"
            " VALUES ('conn_x', ?, 'files', 'program:x', 'none', 'shared', 'on', '2026-01-01')",
            (bot,),
        )
    link = "/connections/conn_x"
    assert ann.post(f"{link}/command", {"words": ["node"]}, 409) == ON_A_SERVER
    assert ann.post(f"{link}/approve", {"digest": "x"}, 409) == ON_A_SERVER
    assert ann.post(f"{link}/value", {"name": "X", "value": "y"}, 409) == ON_A_SERVER
    assert ann.post(f"{link}/check")["reason"] == "server"
    services = [{"kind": "program", "name": "p", "command": ["node", "x.js"]}]
    file = {"theworker_bot": 1, "name": "New", "engine": "codex", "services": services}
    opened = ann.post("/bot-files", {"text": json.dumps(file)})
    assert "no engine 'codex' here" in opened["left_out"][0]
    assert ON_A_SERVER in opened["left_out"][1]
    assert ann.get(f"/bots/{opened['bot_id']}")["connections"] == []


def test_HU07_on_a_server_only_the_operator_adds_skills(
    team: tuple[Page, Page, str], tmp_path: Path
) -> None:
    ann, ben, bot = team
    for body in ({"folder": str(tmp_path)}, {"github": "https://github.com/a/b"}):
        assert "Only the server's operator" in ann.post(f"/bots/{bot}/skills", body, 409)
    sent = ann.client.post(f"/api/bots/{bot}/skills-zip", content=packed(), headers=CHANGE)
    assert (sent.status_code, "operator" in sent.text) == (409, True)
    listed = ben.get(f"/bots/{bot}/skills")
    assert (listed["can_change"], listed["can_add"], listed["available"]) == (False, False, [])


def test_who_is_no_admin_or_no_member(
    team: tuple[Page, Page, str], person: Callable[[str], TestClient]
) -> None:
    _, ben, bot = team
    cat = Page(person("cat"))
    body = {"source": "text", "what": "https://x.example/mcp", "mark": "x"}
    for path, given in (
        (f"/bots/{bot}/services", body),
        (f"/bots/{bot}/skills", {"digest": "a" * 64}),
        (f"/bots/{bot}/skills-decide", {"name": "x", "digest": "x", "yes": True}),
        (f"/bots/{bot}/skills-remove", {"name": "x"}),
    ):
        assert "Only an admin" in ben.post(path, given, 409)
        cat.post(path, given, 404)
    assert "Only an admin" in ben.get(f"/bots/{bot}/file", 409)
    for path in (f"/bots/{bot}/file", f"/bots/{bot}/skills"):
        cat.get(path, 404)
