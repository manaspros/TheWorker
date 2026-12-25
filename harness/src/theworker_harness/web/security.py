"""Which requests are let in at all, and the headers every answer carries.

A plain ASGI wrapper, so that it also covers streams, static files and unknown paths.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY = 256 * 1024
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
_HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
]
_OPENER = b"cross-origin-opener-policy"


def _headers_for(path: str) -> list[tuple[bytes, bytes]]:
    """The page keeps hold of the sign-in windows it opens, to see them close. The page a service
    sends such a window back to says nothing about openers: a policy there, unlike the service's,
    would cut the window off just when the sign-in ends."""
    kept = [(name, value) for name, value in _HEADERS if name != _OPENER]
    if path.startswith("/oauth/"):
        return [*kept, (b"cache-control", b"no-store")]
    if path == "/" or path.startswith("/connect/"):
        return [*kept, (_OPENER, b"same-origin-allow-popups")]
    return list(_HEADERS)


class TooLarge(Exception):
    pass


def host_name(host: str) -> str:
    return (urlsplit(f"//{host}").hostname or "").lower()


class Guard:
    """Refuses unknown host names (DNS rebinding) and requests made by other sites (HW04)."""

    def __init__(self, app: ASGIApp, *, hosts: Collection[str], hosted: bool) -> None:
        self.app = app
        self.hosts = frozenset(h.lower() for h in hosts)
        self.hosted = hosted

    def _refusal(self, scope: Scope, headers: dict[str, str]) -> tuple[int, str] | None:
        host = headers.get("host", "").lower()
        try:
            name = host_name(host)
        except ValueError:
            name = ""
        if not name or (name not in self.hosts and host not in self.hosts):
            return 421, "This address is not served here. Use the link the harness printed."
        api = str(scope["path"]).startswith("/api")
        changes = scope["method"] not in SAFE_METHODS
        origin = headers.get("origin")
        if origin is not None and (api or changes):
            found = urlsplit(origin)
            secure_needed = self.hosted and name not in LOOPBACK
            schemes = ("https",) if secure_needed else ("http", "https")
            if found.scheme not in schemes or found.netloc.lower() != host:
                return 403, "This request came from another site and was refused."
        if (api or changes) and headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return 403, "This request came from another site and was refused."
        if changes and headers.get("x-worker") != "1":
            return 403, "Changes need the X-Worker header. Reload the page and try again."
        length = headers.get("content-length", "0")
        if not length.isdigit() or int(length) > MAX_BODY:
            return 413, "That is too large to send. Shorten it and try again."
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        api = str(scope["path"]).startswith("/api")
        started = False

        async def send_guarded(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                extra = _headers_for(str(scope["path"]))
                if api:
                    extra.append((b"cache-control", b"no-store"))
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        refusal = self._refusal(scope, headers)
        if refusal is not None:
            await _answer(send_guarded, *refusal)
            return

        received = 0

        async def receive_limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY:
                raise TooLarge
            return message

        try:
            await self.app(scope, receive_limited, send_guarded)
        except TooLarge:
            if not started:
                await _answer(send_guarded, 413, "That is too large to send.")


async def _answer(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
