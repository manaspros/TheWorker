"""The one way out to Sarvam: reserve, send, try again a little, settle."""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from theworker.sarvam import errors
from theworker.sarvam.ledger import Ledger

API = "https://api.sarvam.ai"
MANAGED = "https://chat.sarvamclaw.sarvam.ai"
VOICE = "https://apps.sarvam.ai/api"

MAX_TRIES = 3
_LONGEST_WAIT = 10.0
_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}")

Json = dict[str, Any]


@dataclass(frozen=True)
class Bill:
    product: str
    model: str
    purpose: str
    worst_case: Decimal
    # The real cost, read from the reply. None leaves the reservation open for the caller to settle.
    actual: Callable[[Json], Decimal] | None


@dataclass(frozen=True)
class Reply:
    body: Json
    status: int
    request_id: str | None
    entry: int | None  # the ledger line, for a caller that settles later


class Transport:
    def __init__(
        self,
        key: str | None,
        ledger: Ledger | None,
        *,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = key
        self._ledger = ledger
        # Evidence may only come from a transport that opened its own connection.
        self.live = http is None
        self._http = http or httpx.Client(timeout=httpx.Timeout(45, connect=5))
        self.sleep = sleep

    def __repr__(self) -> str:
        return f"Transport(live={self.live})"

    @property
    def ledger(self) -> Ledger:
        if self._ledger is None:
            raise errors.NotConfigured("NO_LEDGER")
        return self._ledger

    def paid(
        self, bill: Bill, method: str, url: str, *, tries: int = MAX_TRIES, **request: Any
    ) -> Reply:
        """Every try is its own ledger line, because every try may be billed.

        Set `tries` to 1 for a call that must not happen twice.
        """
        return self._send(bill, method, url, tries, request)

    def free(self, method: str, url: str, *, tries: int = MAX_TRIES, **request: Any) -> Reply:
        """Status checks, results and set-up calls, which have no price."""
        return self._send(None, method, url, tries, request)

    def _send(self, bill: Bill | None, method: str, url: str, tries: int, request: Json) -> Reply:
        headers = {**self._auth(url), **(request.pop("headers", None) or {})}
        for attempt in range(1, tries + 1):
            entry = self._reserve(bill)
            try:
                response = self._http.request(method, url, headers=headers, **request)
            except httpx.HTTPError as problem:
                # A connection that never opened carried no request.
                sent = not isinstance(problem, httpx.ConnectError | httpx.ConnectTimeout)
                if entry is not None and sent:
                    self.ledger.unknown(entry, None, None)
                elif entry is not None:
                    self.ledger.settle(entry, Decimal(0), None, None)
                code = "TIMEOUT" if isinstance(problem, httpx.TimeoutException) else "NO_CONNECTION"
                # `from None`: the original holds the request, and the request holds the key.
                raise errors.Unreachable(code) from None
            body = _json(response)
            request_id = _request_id(response, body)
            if response.is_success:
                return self._success(bill, entry, response, body, request_id)
            if entry is not None:
                if response.status_code >= 500:
                    self.ledger.unknown(entry, request_id, response.status_code)
                else:
                    self.ledger.refused(entry, request_id, response.status_code)
            failure = _failure(response.status_code, body, request_id)
            again = isinstance(failure, errors.RateLimited | errors.ServerFailed)
            if not again or attempt == tries:
                raise failure
            self.sleep(_wait(response.headers, attempt))
        raise AssertionError("unreachable")

    def _reserve(self, bill: Bill | None) -> int | None:
        if bill is None:
            return None
        return self.ledger.reserve(bill.product, bill.model, bill.purpose, bill.worst_case)

    def _success(
        self,
        bill: Bill | None,
        entry: int | None,
        response: httpx.Response,
        body: Any,
        request_id: str | None,
    ) -> Reply:
        status = response.status_code
        if status != 204 and not isinstance(body, dict):
            if entry is not None:
                self.ledger.unknown(entry, request_id, status)
            raise errors.BadReply("NOT_A_JSON_OBJECT", status=status, request_id=request_id)
        reply = Reply(body or {}, status, request_id, entry)
        if bill is not None and entry is not None and bill.actual is not None:
            try:
                cost = bill.actual(reply.body)
            except (KeyError, TypeError, ValueError, ArithmeticError):
                self.ledger.unknown(entry, request_id, status)
            else:
                self.ledger.settle(entry, cost, request_id, status)
        return reply

    def _auth(self, url: str) -> dict[str, str]:
        if url.startswith(f"{VOICE}/"):
            return {}  # its own key, which only the Voice Agents client holds
        if not self._key:
            raise errors.NotConfigured("NO_KEY")
        if url.startswith(f"{API}/"):
            return {"api-subscription-key": self._key}
        if url.startswith(f"{MANAGED}/"):
            return {"Authorization": f"Bearer {self._key}", "X-Panja-Origin": "managed_agents"}
        raise errors.BadInput("UNKNOWN_HOST")


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _request_id(response: httpx.Response, body: Any) -> str | None:
    found = response.headers.get("x-request-id") or response.headers.get("x-kong-request-id")
    if not found and isinstance(body, dict):
        error = body.get("error")
        inner = error.get("request_id") if isinstance(error, dict) else None
        found = inner or body.get("request_id") or body.get("id")
    return str(found) if found else None


def _failure(status: int, body: Any, request_id: str | None) -> errors.SarvamError:
    code = _code(body) or f"HTTP_{status}"
    kind: type[errors.SarvamError] = errors.Rejected
    if status in (401, 403):
        kind = errors.AuthFailed
    elif status == 402 or code == "seat_budget_exhausted_error":
        kind = errors.NoCredits
    elif status == 429:
        kind = errors.RateLimited
    elif status >= 500:
        kind = errors.ServerFailed
    return kind(code, status=status, request_id=request_id)


def _code(body: Any) -> str | None:
    """Only a short code is taken. The message may repeat what we sent."""
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    found = error.get("code") if isinstance(error, dict) else body.get("code")
    return found if isinstance(found, str) and _CODE.fullmatch(found) else None


def _wait(headers: Mapping[str, str], attempt: int) -> float:
    try:
        asked = float(headers.get("retry-after", ""))
    except ValueError:
        asked = 0.0
    return min(max(asked, 0.5 * 2 ** (attempt - 1)), _LONGEST_WAIT)
