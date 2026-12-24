"""HTTP to the office and to peers. Replies are sorted by what they prove."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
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


class Wire:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.Client(timeout=settings.http_timeout, follow_redirects=False)
        self._auth = {"Authorization": f"Bearer {settings.office_token}"}

    def close(self) -> None:
        self._client.close()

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
        headers = {"Content-Type": "application/json"}
        if kind is not SendKind.SKILL_REQUEST:
            headers |= {**self._auth, "Idempotency-Key": key}
        try:
            reply = self._client.post(
                url, content=body.encode(), headers=headers, extensions={"trace": trace}
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return NotSent()
        except httpx.HTTPError:
            return Unknown()
        if reply.status_code in (200, 201):
            if kind is SendKind.SKILL_REQUEST:
                return Answered(reply.content) if len(reply.content) <= MAX_REPLY else Unknown()
            ack = _ack(reply)
            return Acked(ack) if ack else Unknown()
        code = _code(reply)
        if 400 <= reply.status_code < 500 and (
            reply.status_code not in _UNSURE or (reply.status_code == 409 and code != "KEY_REUSED")
        ):
            return Refused(reply.status_code, code)
        return Unknown()

    def look_up(self, key: str) -> Acked | Absent | Unknown:
        try:
            reply = self._client.get(f"{self._settings.office_url}/sends/{key}", headers=self._auth)
        except httpx.HTTPError:
            return Unknown()
        if reply.status_code == 200:
            ack = _ack(reply)
            return Acked(ack) if ack else Unknown()
        # A 404 from something that is not the office's own handler proves nothing.
        if reply.status_code == 404 and _code(reply) == "NOT_FOUND":
            return Absent()
        return Unknown()

    # --- reads: None means "no answer now", never "no" --------------------------------------

    def filing(self, filing_id: str) -> FilingView | None:
        reply = self._get(f"/filings/{filing_id}", self._auth)
        try:
            return FilingView.model_validate_json(reply.content) if reply else None
        except ValidationError:
            return None

    def checklist(self, task: Task) -> Checklist | None:
        reply = self._get(f"/public/checklists/{task.value}")
        try:
            found = Checklist.model_validate_json(reply.content) if reply else None
        except ValidationError:
            return None
        return found if found and found.task is task else None

    def notices(self, task: Task) -> list[Any]:
        """Unverified. One malformed notice must not hide the others."""
        reply = self._get(f"/public/notices?task={task.value}")
        try:
            items = reply.json() if reply else []
        except ValueError:
            return []
        return items if isinstance(items, list) else []

    def _get(self, path: str, headers: dict[str, str] | None = None) -> httpx.Response | None:
        try:
            reply = self._client.get(self._settings.office_url + path, headers=headers)
        except httpx.HTTPError:
            return None
        return reply if reply.status_code == 200 else None


def _ack(reply: httpx.Response) -> Ack | None:
    try:
        return Ack.model_validate_json(reply.content)
    except ValidationError:
        return None


def _code(reply: httpx.Response) -> str:
    try:
        code = reply.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return "NO_CODE"
    # It goes to the log and the timeline, so it has to look like a code.
    ok = isinstance(code, str) and code.isascii() and code.replace("_", "").isalnum()
    return code[:60].upper() if ok else "NO_CODE"
