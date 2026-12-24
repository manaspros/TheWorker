"""HTTP to the office and to peers. Replies are sorted by what they prove."""

from __future__ import annotations

import json
import ssl
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import httpcore
from pydantic import ValidationError

from theworker.agent.settings import Settings
from theworker.contracts import Ack, Checklist, FilingView, SendKind, Task

MAX_REPLY = 1024 * 1024


@dataclass(frozen=True)
class Acked:
    """The other side has it."""

    ack: Ack


@dataclass(frozen=True)
class Answered:
    """A peer's reply, still unread: `raw` is untrusted."""

    raw: bytes


@dataclass(frozen=True)
class NotSent:
    """No connection was made, so nothing can have arrived."""


@dataclass(frozen=True)
class Refused:
    """A definite no: the other side did not record it."""

    status: int
    code: str


@dataclass(frozen=True)
class Unknown:
    """It may or may not have been recorded."""


@dataclass(frozen=True)
class Absent:
    """The office says that it never committed this key."""


SendResult = Acked | Answered | NotSent | Refused | Unknown

# Statuses that a proxy or an overloaded server may give after the work was done.
_UNSURE = frozenset({408, 409, 425, 429})

# What the office and the agents answer with (docs/CONTRACTS.md). Any other word is somebody else's.
KNOWN_CODES = frozenset(
    {
        "ALREADY_DECIDED",
        "BAD_SIGNATURE",
        "FORBIDDEN",
        "IDEMPOTENCY_KEY_REQUIRED",
        "INVALID_REQUEST",
        "KEY_REUSED",
        "NOT_FOUND",
        "PII_REFUSED",
        "REQUEST_ID_REUSED",
        "SUPERSEDED",
        "TOO_MANY_REQUESTS",
        "UNAUTHORIZED",
        "WRONG_TASK",
    }
)
NO_CODE = "NO_CODE"


class _Deadline(httpcore.NetworkBackend):
    """One end for a whole request. The library's own timeouts start again with every byte."""

    def __init__(self) -> None:
        self._real = httpcore.SyncBackend()
        self._until = 0.0

    def start(self, seconds: float) -> None:
        self._until = time.monotonic() + seconds

    def left(self, timeout: float | None) -> float:
        left = self._until - time.monotonic()
        if left <= 0:
            raise httpcore.ReadTimeout("the whole request took too long")
        return left if timeout is None else min(left, timeout)

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        stream = self._real.connect_tcp(
            host, port, self.left(timeout), local_address, socket_options
        )
        return _Stream(stream, self)


class _Stream(httpcore.NetworkStream):
    def __init__(self, real: httpcore.NetworkStream, deadline: _Deadline) -> None:
        self._real, self._deadline = real, deadline

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._real.read(max_bytes, self._deadline.left(timeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._real.write(buffer, self._deadline.left(timeout))

    def close(self) -> None:
        self._real.close()

    def start_tls(
        self,
        ssl_context: ssl.SSLContext,
        server_hostname: str | None = None,
        timeout: float | None = None,
    ) -> httpcore.NetworkStream:
        left = self._deadline.left(timeout)
        return _Stream(self._real.start_tls(ssl_context, server_hostname, left), self._deadline)

    def get_extra_info(self, info: str) -> Any:
        return self._real.get_extra_info(info)


@dataclass(frozen=True)
class _Reply:
    status: int
    body: bytes


class _TooLong(Exception):
    pass


# The request may have arrived, but there is no whole reply.
_FAILURES = (
    httpcore.TimeoutException,
    httpcore.NetworkError,
    httpcore.ProtocolError,
    httpcore.UnsupportedProtocol,
    _TooLong,
)


class Wire:
    """For one worker thread. No request outlasts `Settings.request_seconds`, whatever the other
    side does, and no redirect is followed."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._deadline = _Deadline()
        self._pool = httpcore.ConnectionPool(
            ssl_context=ssl.create_default_context(),
            network_backend=self._deadline,
            # Shorter than uvicorn's 5 seconds: a request on a connection that the other side is
            # just closing would look like one that may have arrived.
            keepalive_expiry=2.0,
        )
        self._auth = {"Authorization": f"Bearer {settings.office_token}"}

    def close(self) -> None:
        self._pool.close()

    def _request(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None = None,
        trace: Callable[[str, Any], None] | None = None,
    ) -> _Reply:
        each = dict.fromkeys(("connect", "read", "write", "pool"), self._settings.http_timeout)
        extensions: dict[str, Any] = {"timeout": each}
        if trace is not None:
            extensions["trace"] = trace
        self._deadline.start(self._settings.request_seconds)
        with self._pool.stream(
            method, url, headers=list(headers.items()), content=body, extensions=extensions
        ) as reply:
            found = bytearray()
            for chunk in reply.iter_stream():
                found += chunk
                if len(found) > MAX_REPLY:
                    raise _TooLong
            return _Reply(reply.status, bytes(found))

    # --- sends ---------------------------------------------------------------------------

    def send(
        self,
        kind: SendKind,
        key: str,
        body: str,
        *,
        filing_id: str | None = None,
        peer_url: str | None = None,
        on_sent: Callable[[], None],
    ) -> SendResult:
        """`on_sent` runs when the last byte of the request has left and no reply has been read."""

        def trace(event: str, _: Any) -> None:
            if event.endswith("send_request_body.complete"):
                on_sent()

        base = self._settings.office_url
        match kind:
            case SendKind.FILE | SendKind.REFILE:
                url = f"{base}/filings"
            case SendKind.AMEND:
                url = f"{base}/filings/{filing_id}/amendments"
            case SendKind.REMIND:
                url = f"{base}/filings/{filing_id}/reminders"
            case SendKind.SKILL_REQUEST:
                url = f"{peer_url}/peer/skill-requests"
        to_peer = kind is SendKind.SKILL_REQUEST
        headers = {"Content-Type": "application/json"}
        if not to_peer:
            headers |= {**self._auth, "Idempotency-Key": key}
        try:
            reply = self._request("POST", url, headers, body.encode(), trace)
        except (httpcore.ConnectError, httpcore.ConnectTimeout):
            return NotSent()
        except _FAILURES:
            return Unknown()
        if reply.status in (200, 201):
            if to_peer:
                return Answered(reply.body)
            ack = _ack(reply)
            return Acked(ack) if ack else Unknown()
        code = _code(reply)
        if not 400 <= reply.status < 500:
            return Unknown()
        if to_peer:
            # Asking a peer again does no harm, so a no in unknown words is still a no.
            return Unknown() if reply.status in _UNSURE - {409} else Refused(reply.status, code)
        if code == NO_CODE or code == "KEY_REUSED" or reply.status in _UNSURE - {409}:
            return Unknown()  # not the office's own words, or not a no
        return Refused(reply.status, code)

    def look_up(self, key: str) -> Acked | Absent | Unknown:
        try:
            url = f"{self._settings.office_url}/sends/{key}"
            reply = self._request("GET", url, self._auth)
        except _FAILURES:
            return Unknown()
        if reply.status == 200:
            ack = _ack(reply)
            return Acked(ack) if ack else Unknown()
        # A 404 from something that is not the office's own handler proves nothing.
        if reply.status == 404 and _code(reply) == "NOT_FOUND":
            return Absent()
        return Unknown()

    # --- reads: None means "no answer now", never "no" --------------------------------------

    def filing(self, filing_id: str) -> FilingView | None:
        reply = self._get(f"/filings/{filing_id}", self._auth)
        try:
            return FilingView.model_validate_json(reply.body) if reply else None
        except ValidationError:
            return None

    def checklist(self, task: Task) -> Checklist | None:
        reply = self._get(f"/public/checklists/{task.value}")
        try:
            found = Checklist.model_validate_json(reply.body) if reply else None
        except ValidationError:
            return None
        return found if found and found.task is task else None

    def notices(self, task: Task) -> list[Any]:
        """Unverified. One malformed notice must not hide the others."""
        reply = self._get(f"/public/notices?task={task.value}")
        try:
            items = json.loads(reply.body) if reply else []
        except ValueError:
            return []
        return items if isinstance(items, list) else []

    def _get(self, path: str, headers: dict[str, str] | None = None) -> _Reply | None:
        try:
            reply = self._request("GET", self._settings.office_url + path, headers or {})
        except _FAILURES:
            return None
        return reply if reply.status == 200 else None


def _ack(reply: _Reply) -> Ack | None:
    try:
        return Ack.model_validate_json(reply.body)
    except ValidationError:
        return None


def _code(reply: _Reply) -> str:
    """One of our own codes, or none. A stranger's words are not kept, not even as a code."""
    try:
        code = json.loads(reply.body)["error"]["code"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return NO_CODE
    return code if isinstance(code, str) and code in KNOWN_CODES else NO_CODE
