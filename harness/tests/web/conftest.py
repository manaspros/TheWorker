"""Fake engines and signed-in clients for the web tests. Nothing here starts a real engine."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from theworker_harness.home import Home
from theworker_harness.types import (
    Capabilities,
    Engine,
    EngineEvent,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Usage,
)
from theworker_harness.web import auth
from theworker_harness.web.app import create_app

PORT = 8765
CHANGE = {"X-Worker": "1"}


class FakeEngine:
    def __init__(self, name: str = "fake", *, local_only: bool = False, reply: str = "") -> None:
        self.name = name
        self.local_only = local_only
        self.reply = reply
        self.requests: list[RunRequest] = []

    def probe(self) -> Capabilities:
        return Capabilities(
            name=self.name, available=True, version="1.0", local_only=self.local_only
        )

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        reply = self.reply or "I looked at the folder."
        yield Started(session_id="s1", model="fake-model")
        yield ToolStarted("t1", "read_file", {"path": "notes.md"})
        yield ToolFinished("t1", True, "one line")
        for at in range(0, len(reply), 24):
            yield TextDelta(reply[at : at + 24])
        yield Finished(status="ok", text=reply, usage=Usage(1200, 0, 80))


def wait_for(check: Callable[[], Any], seconds: float = 10) -> Any:
    """Poll until `check` is true: the chat turn runs on the server's loop, not in this thread."""
    deadline = time.monotonic() + seconds
    while not (found := check()):
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.02)
    return found


@pytest.fixture
def engines() -> dict[str, Engine]:
    return {"fake": FakeEngine()}


def make_local(home: Home, engines: dict[str, Engine], folder: Any, **options: Any) -> FastAPI:
    return create_app(
        home,
        engines,
        token="start-token",
        default_workspace=folder,
        stream_lifetime_s=0.5,
        **options,
    )


@pytest.fixture
def local_app(home: Home, engines: dict[str, Engine], workspace: Any) -> FastAPI:
    return make_local(home, engines, workspace)


@pytest.fixture
def local(local_app: FastAPI) -> Iterator[TestClient]:
    """A signed-in client of a local server."""
    with TestClient(local_app, base_url=f"http://127.0.0.1:{PORT}") as client:
        answer = client.post("/api/login", json={"token": "start-token"}, headers=CHANGE)
        assert answer.status_code == 200, answer.text
        yield client


@pytest.fixture
def hosted_app(home: Home) -> FastAPI:
    engines: dict[str, Engine] = {
        "native": FakeEngine("native"),
        "claude": FakeEngine("claude", local_only=True),
        "codex": FakeEngine("codex", local_only=True),
        "shell": FakeEngine("shell", local_only=True),
    }
    return create_app(
        home, engines, hosted=True, allowed_hosts=["testserver"], stream_lifetime_s=0.5
    )


@pytest.fixture
def person(home: Home, hosted_app: FastAPI) -> Iterator[Callable[[str], TestClient]]:
    """Signs up a new hosted person and returns their client."""
    opened: list[TestClient] = []

    def make(name: str) -> TestClient:
        client = TestClient(hosted_app, base_url="https://testserver")
        client.__enter__()
        opened.append(client)
        body = {"invite": auth.create_invite(home), "name": name, "password": f"{name}-password"}
        answer = client.post("/api/signup", json=body, headers=CHANGE)
        assert answer.status_code == 200, answer.text
        return client

    yield make
    for client in opened:
        client.__exit__(None, None, None)
