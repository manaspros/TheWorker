"""A real office server, run in a thread over a database the tests own."""

from __future__ import annotations

import contextlib
import secrets
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
import uvicorn

from theworker.common.signing import Keypair
from theworker.office.app import create_app


@dataclass
class Office:
    url: str
    database_url: str
    key: Keypair
    tokens: dict[str, str]

    def client(self, who: str | None = None) -> httpx.Client:
        headers = {"Authorization": f"Bearer {self.tokens[who]}"} if who else {}
        return httpx.Client(base_url=self.url, headers=headers, timeout=20)


@contextlib.contextmanager
def serve(database_url: str, lab: bool) -> Iterator[Office]:
    key = Keypair.generate()
    tokens = {w: secrets.token_urlsafe(16) for w in ("officer", "clerk", "asha", "ravi")}
    app = create_app(
        database_url,
        key=key,
        officer_token=tokens["officer"],
        clerk_token=tokens["clerk"],
        agent_tokens={c: tokens[c] for c in ("asha", "ravi")},
        lab=lab,
    )
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert thread.is_alive()
        assert time.monotonic() < deadline
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield Office(f"http://127.0.0.1:{port}", database_url, key, tokens)
    finally:
        server.should_exit = True
        thread.join(10)


def payload_json(response: httpx.Response) -> Any:
    response.raise_for_status()
    return response.json()
