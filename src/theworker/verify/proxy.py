"""A recording proxy in front of each service, and the place where tests break a guarantee.

It keeps every body that crosses an HTTP boundary. Hooks can hold, change or drop a reply, which is
how a forged receipt, a bad notice or a dishonest office is played without touching product code.
"""

from __future__ import annotations

import http.client
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

VERIFIER = "X-TW-Verifier"  # marks our own requests; it is taken off before they go on
_HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host", "te", "upgrade"}


@dataclass(frozen=True)
class Reply:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes


@dataclass
class Exchange:
    seq: int
    part: str
    ours: bool
    method: str
    path: str  # with its query
    headers: dict[str, str]
    body: bytes
    at: float
    reply: Reply | None = None  # None: the connection closed without a whole reply
    done: bool = False

    @property
    def key(self) -> str:
        return self.headers.get("idempotency-key", "")

    @property
    def public(self) -> bool:
        """Anyone may read this, or another person's agent does."""
        return self.path.startswith(("/public/", "/peer/"))


# Before: may change the request, or answer it without the service. After: may change the reply;
# None drops the connection.
Before = Callable[[Exchange], "Exchange | Reply"]
After = Callable[[Exchange, Reply | None], Reply | None]


@dataclass
class _Upstream:
    host: str = ""
    port: int = 0


@dataclass
class Tape:
    """Every exchange of one world, in the order in which the requests arrived."""

    items: list[Exchange] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, make: Callable[[int], Exchange]) -> Exchange:
        with self.lock:
            item = make(len(self.items))
            self.items.append(item)
        return item

    def all(self) -> list[Exchange]:
        with self.lock:
            return list(self.items)

    def clear(self) -> None:
        with self.lock:
            self.items.clear()

    def product(self, part: str, method: str = "", prefix: str = "") -> list[Exchange]:
        """What the parts sent to each other, without the verifier's own requests."""
        return [
            e
            for e in self.all()
            if e.part == part
            and not e.ours
            and (not method or e.method == method)
            and e.path.startswith(prefix)
        ]


class Proxy:
    def __init__(self, part: str, tape: Tape) -> None:
        self.part = part
        self.tape = tape
        self._to = _Upstream()
        self.before: list[Before] = []
        self.after: list[After] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:
                pass

            def _any(self) -> None:
                outer._handle(self)

            do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = _any

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 64

            def handle_error(self, request: object, client_address: object) -> None:
                pass  # a client that was killed on purpose is not worth a traceback

        def listen(port: int) -> ThreadingHTTPServer:
            return Server(("127.0.0.1", port), Handler)

        self._listen = listen
        self._server = listen(0)
        self._port = int(self._server.server_address[1])
        self.url = f"http://127.0.0.1:{self._port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def forward_to(self, url: str) -> None:
        parts = urlsplit(url)
        self._to = _Upstream(parts.hostname or "", parts.port or 80)

    @contextmanager
    def unplugged(self) -> Iterator[None]:
        """Nobody listens on the port, so a caller cannot even connect."""
        self.close()
        try:
            yield
        finally:
            self._server = self._listen(self._port)
            threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _handle(self, client: BaseHTTPRequestHandler) -> None:
        length = int(client.headers.get("Content-Length") or 0)
        body = client.rfile.read(length)
        headers = {k.lower(): v for k, v in client.headers.items()}
        ours = headers.pop(VERIFIER.lower(), None) is not None
        seen = self.tape.add(
            lambda seq: Exchange(
                seq,
                self.part,
                ours,
                client.command,
                client.path,
                headers,
                body,
                time.monotonic(),
            )
        )
        reply = self._answer(seen)
        for change in list(self.after):
            reply = change(seen, reply)
        seen.reply, seen.done = reply, True
        client.close_connection = True
        if reply is None:
            return
        client.send_response_only(reply.status)
        for name, value in reply.headers:
            if name.lower() not in _HOP:
                client.send_header(name, value)
        client.send_header("Content-Length", str(len(reply.body)))
        client.send_header("Connection", "close")
        client.end_headers()
        client.wfile.write(reply.body)

    def _answer(self, seen: Exchange) -> Reply | None:
        going = replace(seen)
        for change in list(self.before):
            result = change(going)
            if isinstance(result, Reply):
                return result
            going = result
        return self.pass_on(going)

    def pass_on(self, going: Exchange) -> Reply | None:
        """The service's own answer, or None if it closed the connection early."""
        there = http.client.HTTPConnection(self._to.host, self._to.port, timeout=60)
        try:
            there.request(
                going.method,
                going.path,
                body=going.body or None,
                headers={k: v for k, v in going.headers.items() if k not in _HOP},
            )
            got = there.getresponse()
            return Reply(got.status, tuple(got.getheaders()), got.read())
        except (OSError, http.client.HTTPException):
            return None
        finally:
            there.close()


def json_reply(status: int, body: bytes, headers: Mapping[str, str] | None = None) -> Reply:
    return Reply(status, (("Content-Type", "application/json"), *(headers or {}).items()), body)
