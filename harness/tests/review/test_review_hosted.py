"""Review: what one hosted person can do to the others, and to the operator's bill (R10, R11)."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from collections.abc import AsyncGenerator, Callable, Iterator, Sequence
from pathlib import Path

import pytest
from core_support import Clock, Fake
from fastapi.testclient import TestClient

from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Reply, Scripted
from theworker_harness.skills import registry
from theworker_harness.types import (
    Contract,
    Engine,
    FileCheck,
    RunRequest,
    TextDelta,
    ToolContext,
    ToolSpec,
    Usage,
)
from theworker_harness.web import auth, views
from theworker_harness.web.app import create_app

sys.path.insert(0, str(Path(__file__).parents[1] / "skills"))
from skill_helpers import approved, make_skill

CHANGE = {"X-Worker": "1"}
Enter = Callable[..., TestClient]


@pytest.fixture
def serve(home: Home) -> Iterator[Callable[[Engine], Enter]]:
    """A hosted server behind a proxy on the same machine, and people who sign up to it."""
    opened: list[TestClient] = []

    def start(engine: Engine) -> Enter:
        app = create_app(
            home, {"native": engine}, hosted=True, allowed_hosts=["testserver"], stream_lifetime_s=1
        )

        def enter(name: str, address: str = "198.51.100.7") -> TestClient:
            client = TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50_000))
            client.headers.update({**CHANGE, "X-Forwarded-For": address})
            if not opened:
                client.__enter__()
                opened.append(client)
            body = {"invite": auth.create_invite(home), "name": name, "password": f"{name}-pass-1"}
            assert client.post("/api/signup", json=body).status_code == 200
            return client

        return enter

    yield start
    for client in opened:
        client.__exit__(None, None, None)


def person_id(home: Home, name: str) -> str:
    row = home.db.read().execute("SELECT id FROM people WHERE name = ?", (name,))
    return str(row.fetchone()["id"])


class Slow:
    """Answers once, which is paid, and then thinks until it is stopped."""

    name = "slow"
    priced = False

    def __init__(self) -> None:
        self.second = threading.Event()
        self.calls = 0

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        self.calls += 1
        if self.calls > 1:
            self.second.set()
            await asyncio.sleep(60)
        call = ToolCall("c1", "list_files", {})
        yield Reply(Message("agent", calls=(call,)), "calls", Usage(400_000, 0, 1_000), 0)  # type: ignore[arg-type]


def test_R10_a_stopped_answer_still_counts_against_the_daily_limit(
    home: Home, serve: Callable[[Engine], Enter]
) -> None:
    """Stop every answer just before it ends, and the limit never fills."""
    model = Slow()
    client = serve(NativeEngine(home, model))("asha")
    chat = client.post("/api/chats", json={"engine": "native"}).json()["id"]
    assert client.post(f"/api/chats/{chat}/messages", json={"text": "hi"}).status_code == 202
    assert model.second.wait(10)
    assert client.post(f"/api/chats/{chat}/stop").status_code == 200
    counted = views.tokens_since(home, person_id(home, "asha"), views.day_start())
    assert counted >= 401_000, f"401,000 tokens were used and {counted} are counted"


def test_R11_a_stranger_cannot_keep_everybody_signed_out(
    home: Home, serve: Callable[[Engine], Enter], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server needs https, so it sits behind a proxy and every request has one address."""
    monkeypatch.setattr(auth, "_SCRYPT_N", 2**10)  # cheap passwords: only the counting matters
    enter = serve(Fake(name="native"))
    asha = enter("asha")
    asha.post("/api/logout")
    stranger = {"X-Forwarded-For": "203.0.113.9"}
    for n in range(20):
        wrong = {"name": f"nobody{n}", "password": "wrong-password"}
        assert asha.post("/api/login", json=wrong, headers=stranger).status_code == 401
    answer = asha.post("/api/login", json={"name": "asha", "password": "asha-pass-1"})
    assert answer.status_code == 200, answer.text


def test_R10_a_repeating_task_keeps_to_the_open_task_limit(
    home: Home, serve: Callable[[Engine], Enter], clock: Clock
) -> None:
    """A task every minute that waits for its person each time. The limit is 20 open tasks."""
    engine = Fake(name="native")
    client = serve(engine)("asha")
    made = client.post("/api/tasks", json={"goal": "Look again", "rule": "FREQ=MINUTELY"})
    assert made.status_code == 200, made.text

    async def minutes() -> None:
        for _ in range(26):
            clock.move(minutes=1)
            await tick.tick(home, {"native": engine})

    asyncio.run(minutes())
    count = views.open_task_count(home, person_id(home, "asha"))
    assert count <= 20, f"{count} open tasks, and one more every minute"


def test_R11_one_persons_failures_do_not_take_a_skill_from_others(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    """Skills belong to the installation. A hosted person sets checks that cannot pass."""
    digest = approved(home, make_skill(tmp_path / "skills"))
    owner = auth.signup(home, auth.create_invite(home), "mallory", "mallory-pass-1")

    def act(request: RunRequest) -> str:
        task = home.db.read().execute("SELECT task_id FROM runs WHERE id = ?", (request.run_id,))
        used = task.fetchone()["task_id"]
        context = ToolContext(request.run_id, owner, workspace, "read_only", used)
        registry.record_use(home, context, digest)
        return "done"

    for _ in range(3):
        never = Contract(checks=[FileCheck(path="never.txt")])
        tasks.create(home, owner, "Fail", workspace, contract=never)
    asyncio.run(tick.tick(home, {"native": Fake(act, name="native")}))
    skill = registry.show(home, digest)
    assert skill.status != "suspended", f"suspended for everyone: {skill.status_reason}"


def test_R11_a_hosted_error_does_not_show_the_servers_folders(
    home: Home, serve: Callable[[Engine], Enter]
) -> None:
    class Named(NativeEngine):
        """The operator's own model is fine. The person asks for one that is not there."""

        def probe(self):  # type: ignore[no-untyped-def]
            return NativeEngine(home, Scripted([])).probe()

    client = serve(Named(home))("asha")
    chat = client.post("/api/chats", json={"engine": "native", "model": "nope"}).json()["id"]
    client.post(f"/api/chats/{chat}/messages", json={"text": "hi"})
    for _ in range(200):
        found = client.get(f"/api/chats/{chat}").json()
        if not found["busy"] and found["runs"]:
            break
        time.sleep(0.02)  # the answer is made by another thread
    shown = json.dumps(found, ensure_ascii=False).replace("\\\\", "\\")
    assert "There is no model 'nope'" in shown
    assert str(home.path) not in shown, shown
