"""Second review: hosted mode, for the operator's bill and for everybody else (R10, R11)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
from collections.abc import AsyncGenerator, Callable, Iterator, Sequence

import pytest
from core_support import Clock, Fake
from fastapi.testclient import TestClient

from theworker_harness.context.messages import Message
from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.http import ModelError
from theworker_harness.native.models import Reply
from theworker_harness.types import Engine, TextDelta, ToolSpec
from theworker_harness.web import auth, views
from theworker_harness.web.app import create_app
from theworker_harness.web.hosted import HostedLimits, Metered

Enter = Callable[..., TestClient]


@pytest.fixture
def serve(home: Home, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Enter]]:
    monkeypatch.setattr(auth, "_SCRYPT_N", 2**10)  # cheap passwords: only the counting matters
    monkeypatch.setattr(auth, "_DUMMY_HASH", auth.hash_password("nobody has this password"))
    opened: list[TestClient] = []

    def start(engine: Engine, proxies: Sequence[str] = ()) -> Enter:
        app = create_app(
            home, {"native": engine}, hosted=True, allowed_hosts=["testserver"], proxies=proxies
        )

        def enter(name: str, peer: str = "127.0.0.1") -> TestClient:
            client = TestClient(app, base_url="https://testserver", client=(peer, 50_000))
            client.headers.update({"X-Worker": "1", "X-Forwarded-For": "198.51.100.7"})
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


class OneLongAnswer:
    """Streams its answer, and is stopped just before the count that comes with its end."""

    name = "long"
    priced = False

    def __init__(self) -> None:
        self.shown = threading.Event()

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        yield TextDelta("word " * 20_000)
        self.shown.set()
        await asyncio.sleep(60)


def test_R10_an_answer_stopped_near_its_end_counts(home: Home, serve: Callable[..., Enter]) -> None:
    model = OneLongAnswer()
    client = serve(NativeEngine(home, model))("asha")
    chat = client.post("/api/chats", json={"engine": "native"}).json()["id"]
    assert client.post(f"/api/chats/{chat}/messages", json={"text": "hi"}).status_code == 202
    assert model.shown.wait(10)
    assert client.post(f"/api/chats/{chat}/stop").status_code == 200
    counted = views.tokens_since(home, person_id(home, "asha"), views.day_start())
    assert counted > 0, "about 20,000 tokens were written and paid for, and none are counted"


class Down:
    """A model whose server fails once the question was sent."""

    name = "down"
    priced = False

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply, None]:
        raise ModelError("The model did not answer (502).", maybe_billed=True)
        yield TextDelta("")


@pytest.mark.parametrize("why", ["the daily limit was reached", "the model was down"])
def test_R1_a_hosted_task_goes_on_after_one_bad_day(
    home: Home, serve: Callable[..., Enter], clock: Clock, why: str
) -> None:
    """Every hosted task has a token limit. A run without a count makes it wait until the person
    removes the limit, and the hosted page has no way to do that."""
    client = serve(Fake(name="native"))("asha")
    task_id = client.post("/api/tasks", json={"goal": "Look"}).json()["id"]
    used_up = HostedLimits(daily_tokens=0 if "daily" in why else 500_000)
    bad = Metered(NativeEngine(home, Down()), home, used_up)
    good = Fake(name="native")

    async def days() -> None:
        await tick.tick(home, {"native": bad})
        for _ in range(3):
            clock.move(days=1)
            await tick.tick(home, {"native": Metered(good, home, HostedLimits())})

    asyncio.run(days())
    task = tasks.get(home, person_id(home, "asha"), task_id)
    assert good.requests, f"it never ran again: {task.waiting_on}"


_RULE = """
from datetime import UTC, datetime
from theworker_harness.core.errors import Refused
from theworker_harness.core.schedule import anchored
try:
    anchored("FREQ=HOURLY;BYMINUTE=10,21,36,0,23,2,29,59,55,50;BYDAY=SU,WE;BYEASTER=46;BYWEEKNO=29",
             "UTC", datetime(2026, 12, 25, tzinfo=UTC))
except Refused:
    print("refused")
"""


def test_R10_no_schedule_takes_seconds_to_refuse() -> None:
    """It is outside the transaction now, but it holds the interpreter. 40 such requests by one
    person left everybody else's page without an answer for over a minute."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", _RULE], capture_output=True, text=True, timeout=4
        )
    except subprocess.TimeoutExpired:
        pytest.fail("still working on one short rule after 4 seconds")
    assert done.stdout.strip() == "refused", done.stderr


def test_R11_a_space_in_the_name_does_not_give_new_guesses(
    home: Home, serve: Callable[..., Enter]
) -> None:
    asha = serve(Fake(name="native"))("asha")
    asha.post("/api/logout")
    codes = []
    for n in range(30):
        body = {"name": "asha" + " " * n, "password": "wrong-password"}
        head = {"X-Forwarded-For": f"203.0.113.{n}"}
        codes.append(asha.post("/api/login", json=body, headers=head).status_code)
    assert codes.count(401) <= 5, f"{codes.count(401)} guesses at one password. The limit is 5"


def test_R11_a_stranger_behind_two_proxies(home: Home, serve: Callable[..., Enter]) -> None:
    asha = serve(Fake(name="native"), proxies=["10.0.0.2"])("asha")
    asha.post("/api/logout")
    for n in range(20):
        wrong = {"name": f"nobody{n}", "password": "wrong-password"}
        asha.post("/api/login", json=wrong, headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.2"})
    answer = asha.post(
        "/api/login",
        json={"name": "asha", "password": "asha-pass-1"},
        headers={"X-Forwarded-For": "198.51.100.7, 10.0.0.2"},
    )
    assert answer.status_code == 200, answer.text
