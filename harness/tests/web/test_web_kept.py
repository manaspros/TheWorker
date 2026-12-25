"""HT05 on the web: a message that the provider would not answer is shown as kept, can be taken
back, and is answered by itself."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.core import tick
from theworker_harness.home import Home
from theworker_harness.types import Engine

from .conftest import CHANGE, PORT, make_local, wait_for
from .kept_kit import Provider


@pytest.fixture
def provider() -> Provider:
    return Provider()


@pytest.fixture
def engines(provider: Provider) -> dict[str, Engine]:
    return {"fake": provider}


@pytest.fixture
def client(home: Home, engines: dict[str, Engine], workspace: Path) -> Iterator[TestClient]:
    app = make_local(home, engines, workspace)
    with TestClient(app, base_url=f"http://127.0.0.1:{PORT}") as made:
        made.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        yield made


def post(client: TestClient, path: str, body: dict[str, Any] | None = None) -> Any:
    return client.post(path, json=body or {}, headers=CHANGE)


def say(client: TestClient, chat: str, text: str) -> None:
    assert post(client, f"/api/chats/{chat}/messages", {"text": text}).status_code == 202
    wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"])


def new_chat(client: TestClient) -> str:
    return str(post(client, "/api/chats", {"engine": "fake"}).json()["id"])


def chat_of(client: TestClient, chat: str) -> dict[str, Any]:
    return dict(client.get(f"/api/chats/{chat}").json())


def test_HT05_a_refused_message_is_shown_as_kept_with_the_reason_and_the_next_try(
    client: TestClient,
) -> None:
    chat = new_chat(client)
    say(client, chat, "Sort the inbox.")

    found = chat_of(client, chat)
    waiting = found["waiting"]
    assert waiting["why"] == "down"
    assert waiting["messages"] == [found["messages"][0]["id"]]
    assert "kept" in waiting["text"]
    assert "worker" not in waiting["text"]
    assert waiting["next_try"] is not None
    assert not waiting["answering"]


def test_HT05_a_kept_message_is_withdrawn_one_at_a_time_or_all(client: TestClient) -> None:
    chat = new_chat(client)
    say(client, chat, "First thing.")
    say(client, chat, "Second thing.")
    first, second = chat_of(client, chat)["waiting"]["messages"]

    assert post(client, f"/api/chats/{chat}/withdraw", {"message": first}).status_code == 200
    assert chat_of(client, chat)["waiting"]["messages"] == [second]
    again = post(client, f"/api/chats/{chat}/withdraw", {"message": first})
    assert again.status_code == 409
    assert "does not wait" in again.json()["detail"]
    assert post(client, f"/api/chats/{chat}/withdraw").status_code == 200

    found = chat_of(client, chat)
    assert found["waiting"] is None
    assert [m for m in found["messages"] if m["role"] == "person"] == []
    types = [e["type"] for e in found["events"]]
    assert types.count("chat.withdrawn") == 2


def test_HT05_stop_ends_an_answer_in_the_background_by_withdrawing(
    client: TestClient, home: Home, engines: dict[str, Engine], provider: Provider
) -> None:
    chat = new_chat(client)
    say(client, chat, "Sort the inbox.")
    provider.why, provider.held = None, True
    with home.db.tx() as tx:  # the pause is over
        tx.execute("DELETE FROM engine_pauses")

    answering = threading.Thread(target=lambda: asyncio.run(tick.tick(home, engines)))
    answering.start()
    try:
        wait_for(lambda: (chat_of(client, chat)["waiting"] or {}).get("answering"))
        assert not chat_of(client, chat)["busy"]
        assert post(client, f"/api/chats/{chat}/stop").status_code == 200
        assert chat_of(client, chat)["waiting"] is None
    finally:
        provider.held = False
        answering.join(30)
    assert [m["role"] for m in chat_of(client, chat)["messages"]] == ["harness"]


def test_HT05_the_answer_comes_by_itself(
    client: TestClient, home: Home, engines: dict[str, Engine], provider: Provider
) -> None:
    chat = new_chat(client)
    say(client, chat, "Sort the inbox.")
    provider.why = None
    with home.db.tx() as tx:
        tx.execute("DELETE FROM engine_pauses")

    asyncio.run(tick.tick(home, engines))

    found = chat_of(client, chat)
    assert found["waiting"] is None
    assert found["messages"][-1]["text"] == "The answer to what you wrote."
