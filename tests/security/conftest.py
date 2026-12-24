"""The agent's own test harness, reused: a real office process and temporary databases."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import httpx
import pytest
from agent.conftest import (
    Agent,
    Office,
    agent,
    agents_database,
    faultless,
    make_agent,
    office,
    rules_office,
    serve,
)
from fastapi import FastAPI, Request, Response

__all__ = [
    "agent",
    "agents_database",
    "faultless",
    "make_agent",
    "office",
    "rules_office",
    "serve",
]


@dataclass
class Gateway:
    """Stands between an agent and the real office, as a proxy or a bad line would.

    `on_post` gets the request's path and a function that passes it on. It returns what the agent
    sees. The default passes everything on.
    """

    office: Office
    url: str = ""
    on_post: Callable[[str, Callable[[], Response]], Response] = lambda _path, forward: forward()
    lookups_work: bool = True
    posts: list[str] = field(default_factory=list)

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.api_route("/{path:path}", methods=["GET", "POST"])
        async def handle(path: str, request: Request) -> Response:
            body = await request.body()
            kept = ("authorization", "content-type", "idempotency-key")
            headers = {k: v for k, v in request.headers.items() if k in kept}

            def forward() -> Response:
                reply = httpx.request(
                    request.method,
                    f"{self.office.url}/{path}",
                    params=dict(request.query_params),
                    content=body,
                    headers=headers,
                    timeout=20,
                )
                return Response(reply.content, reply.status_code, media_type="application/json")

            if request.method == "POST":
                self.posts.append(path)
                return self.on_post(path, forward)
            if path.startswith("sends/") and not self.lookups_work:
                return Response("bad gateway", 502)
            return forward()

        return app


@pytest.fixture
def gateway(office: Office, serve: Callable[[FastAPI], str]) -> Gateway:
    made = Gateway(office)
    made.url = serve(made.app())
    return made


@pytest.fixture
def dripping_url() -> Iterator[str]:
    """A server that starts a reply and then sends one byte at a time, for 10 seconds."""
    listener = socket.create_server(("127.0.0.1", 0))
    stop = threading.Event()

    def drip(conn: socket.socket) -> None:
        with conn:
            try:
                conn.recv(65536)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
                end = time.monotonic() + 10
                while time.monotonic() < end and not stop.is_set():
                    conn.sendall(b" ")
                    time.sleep(0.3)
            except OSError:
                return

    def accept() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=drip, args=(conn,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    stop.set()
    listener.close()


def stored_text(agent: Agent, table: str) -> str:
    rows = agent.rows(f"SELECT to_jsonb(x) AS row FROM {table} x")
    return json.dumps([r["row"] for r in rows], ensure_ascii=False)
