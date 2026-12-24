"""No test here reaches Sarvam: every transport is a MockTransport and other sockets are refused."""

from __future__ import annotations

import base64
import io
import json
import secrets
import socket
import wave
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import psycopg
import pytest

from theworker.common import db
from theworker.sarvam import ledger as ledger_module
from theworker.sarvam.client import Sarvam
from theworker.sarvam.ledger import Ledger
from theworker.sarvam.transport import Transport

ADMIN = "postgresql://postgres:local-dev-only@127.0.0.1:5544/postgres"
KEY = "test-key-that-is-not-real"
RID = "20261224_57b44eab-f9ab-4346-9886-312bc7f7201b"

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def _offline(monkeypatch: pytest.MonkeyPatch) -> None:
    real = socket.socket.connect

    def connect(self: socket.socket, address: Any) -> None:
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
            raise AssertionError("a unit test tried to use the network")
        real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    for name in ("SARVAM_API_KEY", "TW_OPS_DATABASE_URL", "TW_SIGNING_SECRET"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def ops_url() -> Iterator[str]:
    name = f"test_ops_{secrets.token_hex(6)}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}".encode())
    try:
        yield ADMIN.rsplit("/", 1)[0] + f"/{name}"
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)".encode())


@pytest.fixture
def pool(ops_url: str) -> Iterator[db.Pool]:
    with db.pool(ops_url, max_size=4) as p:
        with p.connection() as conn:
            conn.execute("DROP TABLE IF EXISTS ledger")
            ledger_module.prepare(conn)
        yield p


@pytest.fixture
def ledger(pool: db.Pool) -> Ledger:
    return Ledger(pool)


class Fake:
    """Answers from a queue or a function, and remembers what was asked."""

    def __init__(self, ledger: Ledger) -> None:
        self.requests: list[httpx.Request] = []
        self.replies: list[httpx.Response | Exception] = []
        self.handler: Handler | None = None
        self.slept: list[float] = []
        self.transport = Transport(
            KEY,
            ledger,
            http=httpx.Client(transport=httpx.MockTransport(self._answer)),
            sleep=self.slept.append,
        )
        self.sarvam = Sarvam.on(self.transport)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.handler is not None:
            return self.handler(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def sent(self, index: int = -1) -> Any:
        return json.loads(self.requests[index].content)


@pytest.fixture
def fake(ledger: Ledger) -> Fake:
    return Fake(ledger)


def rows(pool: db.Pool) -> list[db.Row]:
    with pool.connection() as conn:
        return conn.execute(
            "SELECT * FROM ledger WHERE status <> 'SEED' ORDER BY entry_id"
        ).fetchall()


def ok(body: Any, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(status, json=body, headers={"x-request-id": RID, **headers})


def error(status: int, code: str, **headers: str) -> httpx.Response:
    body = {"error": {"message": "echo of क content", "code": code, "request_id": RID}}
    return httpx.Response(status, json=body, headers=headers)


def chat(content: Any, *, finish: str = "stop", calls: Any = None) -> httpx.Response:
    text = content if isinstance(content, str) or content is None else json.dumps(content)
    message = {"role": "assistant", "refusal": None, "content": text}
    if calls is not None:
        message["tool_calls"] = calls
    return ok(
        {
            "id": RID,
            "model": "sarvam-105b",
            "object": "chat.completion",
            "choices": [{"index": 0, "finish_reason": finish, "message": message}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 100,
                "total_tokens": 1100,
                "prompt_tokens_details": None,
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
        }
    )


def wav(seconds: float = 1.0) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(b"\0\0" * int(16000 * seconds))
    return out.getvalue()


def speech(sound: bytes) -> httpx.Response:
    return ok({"request_id": RID, "audios": [base64.b64encode(sound).decode()]})
