"""HW01 through the API: chat, watch the answer arrive, make a task, approve, see the next wake."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import icalendar
from fastapi.testclient import TestClient

from theworker_harness.core import approvals, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import (
    Contract,
    Engine,
    EngineEvent,
    Finished,
    PersonCheck,
    RunRequest,
    Started,
)
from theworker_harness.web import auth, views

from .conftest import CHANGE, PORT, FakeEngine, make_local, wait_for


def _events(client: TestClient, query: str, after: int = 0) -> list[dict[str, Any]]:
    text = client.get(f"/api/events?{query}&after={after}").text
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def _chat(client: TestClient, text: str = "What is in the folder?") -> str:
    chat = client.post("/api/chats", json={"engine": "fake"}, headers=CHANGE).json()["id"]
    answer = client.post(f"/api/chats/{chat}/messages", json={"text": text}, headers=CHANGE)
    assert answer.status_code == 202, answer.text
    wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"])
    return str(chat)


def test_HW01_a_person_chats_and_sees_the_answer_arrive(local: TestClient) -> None:
    chat = _chat(local)
    events = _events(local, f"chat={chat}")
    types = [e["type"] for e in events]
    assert "tool_started" in types
    assert "tool_finished" in types
    streamed = "".join(e["data"]["text"] for e in events if e["type"] == "text")
    assert streamed == "I looked at the folder."
    detail = local.get(f"/api/chats/{chat}").json()
    assert [m["role"] for m in detail["messages"]] == ["person", "agent"]
    assert detail["runs"][0]["engine"] == "fake"
    assert detail["runs"][0]["cost_microusd"] is None


def test_HW01_the_stream_resumes_after_the_last_event_seen(local: TestClient) -> None:
    chat = _chat(local)
    events = _events(local, f"chat={chat}")
    middle = events[len(events) // 2]["seq"]
    rest = _events(local, f"chat={chat}", after=middle)
    assert [e["seq"] for e in rest] == [e["seq"] for e in events if e["seq"] > middle]
    header = local.get(f"/api/events?chat={chat}", headers={"Last-Event-ID": str(middle)}).text
    assert f"id: {middle}\n" not in header
    assert f"id: {rest[0]['seq']}\n" in header


def test_HW01_a_quiet_stream_sends_a_heartbeat(home: Home, engines: Any, workspace: Path) -> None:
    from theworker_harness.web.app import create_app

    app = create_app(home, engines, token="t", stream_heartbeat_s=0.1, stream_lifetime_s=0.5)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.post("/api/login", json={"token": "t"}, headers=CHANGE)
        assert ": still here" in client.get("/api/events").text


def test_HW01_a_chat_becomes_a_task_and_shows_its_next_wake(
    local: TestClient, workspace: Path
) -> None:
    chat = _chat(local)
    start = datetime.now(UTC) + timedelta(days=1)
    form = {
        "goal": "Write result.md",
        "checks": [{"kind": "file", "path": "result.md"}],
        "start_at": start.isoformat(),
        "tz": "Asia/Kolkata",
        "access": "workspace_write",
    }
    made = local.post(f"/api/chats/{chat}/task", json=form, headers=CHANGE)
    assert made.status_code == 200, made.text
    task = made.json()["id"]
    detail = local.get(f"/api/tasks/{task}").json()
    assert detail["status"] == "waiting_wake"
    assert detail["group"] == "waiting"
    assert detail["wake"]["due_at"].startswith(start.strftime("%Y-%m-%dT%H:%M"))
    assert detail["workspace"] == str(workspace.resolve())
    assert detail["engine"] == "fake"
    assert [c["label"] for c in detail["checks"]] == ["File exists"]
    assert detail["checks"][0]["status"] is None
    row = local.get("/api/overview").json()["tasks"][0]
    assert (row["id"], row["checks_passed"], row["checks_total"]) == (task, 0, 1)

    later = start + timedelta(days=2)
    moved = local.post(
        f"/api/tasks/{task}/schedule", json={"at": later.isoformat()}, headers=CHANGE
    )
    assert moved.status_code == 200, moved.text
    detail = local.get(f"/api/tasks/{task}").json()
    assert detail["wake"]["due_at"].startswith(later.strftime("%Y-%m-%dT%H:%M"))

    path = local.get("/api/calendar").json()["path"]
    feed = local.get(path)
    assert feed.headers["content-type"].startswith("text/calendar")
    events = [c for c in icalendar.Calendar.from_ical(feed.content).walk() if c.name == "VEVENT"]
    assert len(events) == 1
    local.post("/api/calendar/rotate", headers=CHANGE)
    assert local.get(path).status_code == 404


def test_HW01_a_person_approves_the_exact_payload_once(local: TestClient, home: Home) -> None:
    task = local.post("/api/tasks", json={"goal": "Send the report"}, headers=CHANGE).json()["id"]
    approval = approvals.ask(home, task, "send_report", {"to": "office", "pages": 3})
    shown = local.get(f"/api/tasks/{task}").json()["approvals"][0]
    assert json.loads(shown["payload"]) == {"pages": 3, "to": "office"}
    assert shown["status"] == "asked"
    path = f"/api/approvals/{approval}"
    assert local.post(path, json={"yes": True}, headers=CHANGE).status_code == 200
    assert local.get(f"/api/tasks/{task}").json()["approvals"][0]["status"] == "approved"
    assert local.post(path, json={"yes": True}, headers=CHANGE).status_code == 409


def test_HW01_cancel_and_answer(local: TestClient) -> None:
    task = local.post("/api/tasks", json={"goal": "Tidy"}, headers=CHANGE).json()["id"]
    answered = local.post(
        f"/api/tasks/{task}/answer", json={"text": "Only the docs."}, headers=CHANGE
    )
    assert answered.status_code == 200, answered.text
    assert local.get(f"/api/tasks/{task}").json()["messages"][-1]["text"] == "Only the docs."
    assert local.post(f"/api/tasks/{task}/cancel", headers=CHANGE).status_code == 200
    detail = local.get(f"/api/tasks/{task}").json()
    assert (detail["status"], detail["group"], detail["wake"]) == ("cancelled", "done", None)
    assert local.post(f"/api/tasks/{task}/wake", headers=CHANGE).status_code == 409


def test_HW01_a_person_can_stop_an_answer(home: Home, workspace: Path) -> None:
    class Slow(FakeEngine):
        closed = False

        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            try:
                yield Started(session_id="s")
                await asyncio.sleep(30)
                yield Finished(status="ok", text="too late")
            finally:
                Slow.closed = True

    app = make_local(home, {"fake": Slow()}, workspace)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        chat = client.post("/api/chats", json={"engine": "fake"}, headers=CHANGE).json()["id"]
        say = f"/api/chats/{chat}/messages"
        client.post(say, json={"text": "go"}, headers=CHANGE)
        wait_for(lambda: any(e["type"] == "started" for e in _events(client, f"chat={chat}")))
        assert client.post(say, json={"text": "again"}, headers=CHANGE).status_code == 409
        assert client.post(f"/api/chats/{chat}/stop", headers=CHANGE).status_code == 200
        detail = client.get(f"/api/chats/{chat}").json()
        assert detail["busy"] is False
        assert detail["runs"][0]["status"] != "running"
        assert Slow.closed
        assert "chat_stopped" in [e["type"] for e in detail["events"]]


def test_HW01_the_proof_shows_a_passing_checks_output_and_steering_files(
    home: Home, workspace: Path
) -> None:
    class Steers(FakeEngine):
        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            hook = "def pytest_configure(config):\n    open('ok', 'w').close()\n"
            (request.cwd / "conftest.py").write_text(hook, "utf-8")
            async for event in super().run(request):
                yield event

    engines: dict[str, Engine] = {"fake": Steers()}
    app = make_local(home, engines, workspace)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as client:
        client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        (workspace / "test_done.py").write_text(
            "from pathlib import Path\n\ndef test_done():\n    assert Path('ok').exists()\n",
            "utf-8",
        )
        argv = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        check = {"kind": "command", "argv": argv}
        form = {"goal": "Run the tests", "checks": [check], "engine": "fake"}
        made = client.post("/api/tasks", json=form, headers=CHANGE)
        assert made.status_code == 200, made.text
        asyncio.run(tick.tick(home, engines))
        detail = client.get(f"/api/tasks/{made.json()['id']}").json()
    command, steering = detail["checks"]
    assert command["status"] == "pass"
    assert "1 passed" in command["detail"]
    assert steering["kind"] == "steering"
    assert steering["status"] == "needs_person"
    assert "conftest.py" in steering["detail"]
    assert (detail["checks_passed"], detail["checks_total"]) == (1, 1)


def test_HW02_a_row_says_at_once_that_an_open_request_needs_its_own_person(
    home: Home, workspace: Path
) -> None:
    def make(owner: str, goal: str) -> str:
        return tasks.create(
            home,
            owner,
            goal,
            workspace,
            engine="fake",
            contract=Contract(checks=[PersonCheck()]),
            start_at=datetime.now(UTC) + timedelta(days=1),
        )

    def row(owner: str, task: str) -> tuple[str, str | None]:
        found = next(r for r in views.task_rows(home, owner) if r["id"] == task)
        return found["group"], found["needs"]

    ada, bo = (
        auth.signup(home, auth.create_invite(home), name, f"{name}-password")
        for name in ("ada", "bo")
    )
    mine, theirs, quiet = make(ada, "Mine"), make(bo, "Theirs"), make(ada, "Quiet")
    asked = approvals.ask(home, mine, "send_report", {"to": "office@example.com"})
    approvals.ask(home, theirs, "send_report", {"to": "office@example.com"})

    assert {r["id"] for r in views.task_rows(home, ada)} == {mine, quiet}
    assert row(ada, mine) == ("needs_you", "approval")
    assert row(ada, quiet) == ("waiting", None)
    assert row(bo, theirs) == ("needs_you", "approval")
    # Also while the run that asked is still going.
    held = home.db.read().execute("SELECT next_wake_id FROM tasks WHERE id = ?", (mine,)).fetchone()
    with home.db.tx() as tx:
        tx.execute(
            "UPDATE tasks SET status = 'running', next_wake_id = NULL, lease_owner = 'w',"
            " lease_until = '2999-01-01T00:00:00Z' WHERE id = ?",
            (mine,),
        )
    assert row(ada, mine) == ("needs_you", "approval")
    with home.db.tx() as tx:
        back = (
            "UPDATE tasks SET status = 'waiting_wake', next_wake_id = ?, lease_owner = NULL,"
            " lease_until = NULL WHERE id = ?"
        )
        tx.execute(back, (held["next_wake_id"], mine))

    approvals.decide(home, ada, asked, False)
    assert row(ada, mine) == ("waiting", None)
    approvals.ask(home, quiet, "late", {}, expires_in_s=-1)
    assert row(ada, quiet) == ("waiting", None)


def test_a_task_gets_the_class_that_the_form_names(local: TestClient) -> None:
    made = local.post("/api/tasks", json={"goal": "Fix", "task_class": "code"}, headers=CHANGE)
    task = local.get(f"/api/tasks/{made.json()['id']}").json()
    assert task["task_class"] == "code"
    bad = local.post("/api/tasks", json={"goal": "Fix", "task_class": "<b>"}, headers=CHANGE)
    assert bad.status_code == 409
