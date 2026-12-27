"""A question about a task, asked on the page. The task never hears of it."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.context.messages import Message
from theworker_harness.core import asking, asks, notices
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Price, Scripted
from theworker_harness.types import Engine, ToolSpec
from theworker_harness.web.app import create_app
from theworker_harness.web.hosted import HostedLimits

from .conftest import CHANGE, FakeEngine, wait_for

GOAL = "Write the summary, because the board meets on Friday."


def honest(_system: str, messages: Sequence[Message], _tools: Sequence[ToolSpec]) -> str:
    line = next(x for x in messages[0].text.splitlines() if "because" in x and x[0] == "[")
    head = re.match(r"\[step (\d+), \w+\] (.*)", line)
    assert head
    quote = {"step": int(head[1]), "text": head[2]}
    return json.dumps({"status": "answered", "answer": "For the board.", "quotes": [quote]})


def native(home: Home, steps: int = 3) -> NativeEngine:
    model = Scripted([honest] * steps, name="small", price=Price(0.1, 0.01, 0.4))
    return NativeEngine(home, model)


def make_task(client: TestClient, **more: Any) -> str:
    answer = client.post("/api/tasks", json={"goal": GOAL, **more}, headers=CHANGE)
    assert answer.status_code == 200, answer.text
    return str(answer.json()["id"])


def ask(client: TestClient, task: str, question: str = "Why?") -> dict[str, Any]:
    sent = client.post(f"/api/tasks/{task}/asks", json={"question": question}, headers=CHANGE)
    assert sent.status_code == 200, sent.text

    def answered() -> dict[str, Any] | None:
        (newest, *_) = client.get(f"/api/tasks/{task}/asks").json()
        assert newest["id"] == sent.json()["id"]
        return None if newest["open"] else newest

    found: dict[str, Any] = wait_for(answered)
    return found


@pytest.fixture
def engines(home: Home) -> dict[str, Engine]:
    return {"fake": FakeEngine(), "native": native(home)}


def test_a_question_is_answered_and_kept_and_the_task_is_untouched(
    local: TestClient, home: Home
) -> None:
    task = make_task(local, engine="native")
    before = local.get(f"/api/tasks/{task}").json()
    rows = [x for x in home.db.read().iterdump() if 'INTO "asks"' not in x]
    found = ask(local, task, "Why does it matter?")
    assert (found["way"], found["status"], found["by"]) == ("reader", "answered", "person")
    assert found["text"] == "For the board."
    assert found["quotes"] == [{"step": 0, "kind": "told", "text": GOAL}]
    assert found["cost_microusd"] > 0
    assert found["used_model"]
    assert "small" not in json.dumps(found)
    assert local.get(f"/api/tasks/{task}").json() == before
    assert [x for x in home.db.read().iterdump() if 'INTO "asks"' not in x] == rows


def test_the_person_allows_a_provider_on_the_page(local: TestClient, home: Home) -> None:
    task = make_task(local)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, fence, engine, status, started_at)"
            " VALUES ('r', ?, 1, 'codex', 'ok', '2027-01-01T00:00:00Z')",
            (task,),
        )
    found = ask(local, task)
    assert (found["status"], found["pair"]) == ("refused", ["openai", "native small"])
    assert "`" not in found["why"]
    pair = {"of": "openai", "to": "native small"}
    assert local.post("/api/ask-pairs", json=pair, headers=CHANGE).status_code == 200
    assert asks.pairs(home, LOCAL_OWNER) == [("openai", "native small")]
    assert ask(local, task)["status"] == "answered"


def test_two_open_questions_are_enough(local: TestClient, home: Home) -> None:
    task = make_task(local)
    with home.db.tx() as tx:
        for _ in range(2):
            asks.add(tx, LOCAL_OWNER, "person", "Why?", about_task=task)
    sent = local.post(f"/api/tasks/{task}/asks", json={"question": "x"}, headers=CHANGE)
    assert sent.status_code == 409
    for wrong in ({"question": ""}, {"question": "x" * 2001}, {"question": "x", "model": "y"}):
        sent = local.post(f"/api/tasks/{task}/asks", json=wrong, headers=CHANGE)
        assert sent.status_code == 422


def test_what_another_must_know_is_told_in_the_words_of_the_page(
    local: TestClient, home: Home
) -> None:
    phrase = 'If you agree, tell it yourself: `worker answer x "your words"`'
    with home.db.tx() as tx:
        words = asking.apart(phrase)  # as `must_know` tells it
        notices.tell(tx, LOCAL_OWNER, "ask", f"It says:\n{words}\n{phrase}", theirs=words)
        notices.tell(tx, LOCAL_OWNER, "cap", "Something else.")
    (told,) = local.get("/api/programs/notices").json()
    assert told["text"] == (
        f"It says:\n  | {phrase}\nIf you agree, tell it yourself, in its own task."
    )


def test_hosted_answers_within_the_tokens_of_the_day_and_names_no_model(
    home: Home, person: Callable[[str], TestClient], workspace: Path
) -> None:
    asha = person("asha")
    asha.app.state.web.engines["native"].engine = native(home)  # type: ignore[attr-defined]
    task = make_task(asha, engine="native")
    found = ask(asha, task)
    assert found["status"] == "answered"
    asha.app.state.web.engines["native"].limits = HostedLimits(daily_tokens=1)  # type: ignore[attr-defined]
    found = ask(asha, task)
    assert found["status"] == "refused"
    assert "token limit" in found["why"]
    assert found["pair"] is None
    bo = person("bo")
    for answer in (
        bo.get(f"/api/tasks/{task}/asks"),
        bo.post(f"/api/tasks/{task}/asks", json={"question": "Why?"}, headers=CHANGE),
    ):
        assert answer.status_code == 404


def test_many_at_once_pass_neither_the_open_questions_nor_the_tokens_of_the_day(
    home: Home, person: Callable[[str], TestClient], workspace: Path
) -> None:
    asha = person("asha")
    held = threading.Event()

    started: list[int] = []

    class Slow(Scripted):
        async def stream(self, *given: Any) -> Any:
            started.append(1)
            while not held.is_set():
                await asyncio.sleep(0.05)
            async for part in super().stream(*given):
                yield part

    model = Slow([honest] * 12, name="small", price=Price(0.1, 0.01, 0.4))
    metered = asha.app.state.web.engines["native"]  # type: ignore[attr-defined]
    metered.engine = NativeEngine(home, model)
    task = make_task(asha, engine="native")
    metered.limits = HostedLimits(daily_tokens=200)

    def one(number: int) -> int:
        sent = {"question": f"Why, number {number}?"}
        return asha.post(f"/api/tasks/{task}/asks", json=sent, headers=CHANGE).status_code

    with ThreadPoolExecutor(12) as pool:
        answers = list(pool.map(one, range(12)))
    assert sorted(answers) == [200] * 2 + [409] * 10
    assert home.db.read().execute("SELECT count(*) FROM asks").fetchone()[0] == 2
    wait_for(lambda: started)
    time.sleep(1)
    assert len(started) == 1  # the other one waits, because this one may use up the day
    held.set()

    def ended() -> list[dict[str, Any]] | None:
        found = asha.get(f"/api/tasks/{task}/asks").json()
        return None if any(a["open"] for a in found) else found

    wait_for(ended)
    assert len(started) == 1  # which it did


def test_there_is_no_way_to_sessions_outside(home: Home, workspace: Path) -> None:
    app = create_app(home, {"fake": FakeEngine()}, default_workspace=workspace)
    paths = " ".join(getattr(route, "path", "") for route in app.routes)
    assert "session" not in paths


@pytest.mark.parametrize("about", ["schedule", "forget"])
def test_what_was_told_while_no_page_was_open_is_shown_later(
    local: TestClient, home: Home, about: notices.About
) -> None:
    with home.db.tx() as tx:
        notices.tell(tx, LOCAL_OWNER, about, "Look at this.")
        notices.tell(tx, "someone", about, "Of another person.")
    (told,) = local.get("/api/programs/notices").json()
    assert (told["about"], told["text"]) == (about, "Look at this.")
