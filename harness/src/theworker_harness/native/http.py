"""One streamed POST: retries before the first byte, server-sent events, errors in plain words."""

from __future__ import annotations

import asyncio
import json
import math
import os
import ssl
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import cache
from typing import Any

import httpx

from ..context.clean import hide_variable
from ..engines.refusal import Why, by_status, by_words, retry_time

TRIES = 4
_WAIT_S = 2.0
_MAX_WAIT_S = 60.0
_TIMEOUT = httpx.Timeout(connect=20, read=300, write=60, pool=20)
_LONGEST = timedelta(days=366)
_BROKEN = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, httpx.ProxyError)
_BUSY = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


class ModelError(Exception):
    """Shown to the person: what happened and what to do.

    `maybe_billed`: the server had started to answer, so the call may cost money we cannot see.
    `stopped`: why the provider would not answer, if that is what happened. `retry_at`: until when,
    if it said so.
    """

    def __init__(
        self,
        text: str,
        *,
        maybe_billed: bool = False,
        stopped: Why | None = None,
        retry_at: datetime | None = None,
    ) -> None:
        super().__init__(text)
        self.maybe_billed = maybe_billed
        self.stopped = stopped
        self.retry_at = retry_at


@dataclass(frozen=True)
class Key:
    """The name of an environment variable. The value is read when needed and never kept."""

    env: str

    def __post_init__(self) -> None:
        hide_variable(self.env)

    def read(self) -> str:
        value = os.environ.get(self.env, "").strip()
        if not value:
            raise ModelError(
                f"Set the environment variable {self.env} to your API key.", stopped="key"
            )
        return value

    @property
    def is_set(self) -> bool:
        return bool(os.environ.get(self.env, "").strip())


async def events(
    url: str,
    body: Mapping[str, Any],
    headers: Mapping[str, str],
    secret: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """The JSON of each `data:` line. Tries again only while nothing has been received."""
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    sent = {"content-type": "application/json", "accept": "text/event-stream", **headers}
    async with httpx.AsyncClient(
        timeout=_TIMEOUT, transport=transport, verify=_certificates()
    ) as client:
        for left in reversed(range(TRIES)):
            pause = min(_WAIT_S * 2 ** (TRIES - 1 - left), _MAX_WAIT_S)
            try:
                async with client.stream("POST", url, content=data, headers=sent) as reply:
                    if reply.status_code == 200:
                        async for event in _parse(reply):
                            yield event
                        return
                    status, error = reply.status_code, _error(await reply.aread())
                    detail = _detail(error, secret)
                    why = _why(error, status)
                    asked = _retry_at(reply.headers.get("retry-after"), detail)
                    wait = (asked - datetime.now(UTC)).total_seconds() if asked else pause
                    # A wait of hours, or for a payment, is not one to sit through here.
                    if status not in _BUSY or not left or why == "money" or wait > _MAX_WAIT_S:
                        raise ModelError(
                            _status_text(status, detail, why), stopped=why, retry_at=asked
                        )
                    pause = max(wait, 0.0)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
                if not left:
                    host = httpx.URL(url).host
                    raise ModelError(
                        f"Could not connect to {host}. Check the network and the base URL.",
                        stopped="down",
                    ) from error
            except httpx.HTTPError as error:
                # The request may have been worked on and billed, so it is not sent again here.
                raise ModelError(
                    f"The connection to the model broke ({type(error).__name__}). Run it again.",
                    maybe_billed=True,
                    stopped="down" if isinstance(error, _BROKEN) else None,
                ) from None
            await asyncio.sleep(pause)


@cache
def _certificates() -> ssl.SSLContext:
    """Kept, because reading the list of authorities took half a second on Windows."""
    return httpx.create_ssl_context()


async def _parse(reply: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    # Not aiter_lines(): it also breaks lines at characters that may appear inside the JSON.
    pending = b""
    async for chunk in reply.aiter_bytes():
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            if (event := _event(line)) is not None:
                yield event
    if (event := _event(pending)) is not None:
        yield event


def _event(line: bytes) -> dict[str, Any] | None:
    if not line.startswith(b"data:"):
        return None
    data = line[5:].strip()
    if not data or data == b"[DONE]":
        return None
    try:
        event = json.loads(data)
    except ValueError:
        raise ModelError(
            "The model's server sent an answer that is not valid JSON.", maybe_billed=True
        ) from None
    if not isinstance(event, dict):
        raise ModelError(
            "The model's server sent an answer of an unknown shape.", maybe_billed=True
        )
    return event


def mid_answer(error: object, secret: str) -> ModelError:
    """For an error that the server sent as part of an answer it had begun."""
    detail = _detail(error, secret)
    return ModelError(
        f"The model's server failed: {detail}",
        maybe_billed=True,
        stopped=_why(error),
        retry_at=_retry_at(None, detail),
    )


def _why(error: object, status: object = None) -> Why | None:
    """From the kind of the error first, then from the status. The words of a refused request may
    repeat what a person wrote, so they count only for a refusal that is about the account."""
    kinds, said = "", str(error)
    if isinstance(error, Mapping):
        code = error.get("code")
        status = code if status is None and isinstance(code, int) else status
        kinds = f"{error.get('type')} {code}"
        said = str(error.get("message"))
    if "insufficient_quota" in kinds or "billing" in kinds:
        return "money"
    if status in (402, 403, 429) and by_words(said) == "money":
        return "money"
    if status == 400 and said.startswith("Your credit balance"):  # Anthropic
        return "money"
    if status is not None:
        return by_status(status)
    if "permission_error" in kinds:
        return "key"
    if any(kind in kinds for kind in ("api_error", "server_error", "timeout_error")):
        return "down"
    return by_words(kinds)


def _retry_at(header: str | None, detail: str) -> datetime | None:
    """When to ask again: seconds or a date in the header, or a time in the text."""
    now = datetime.now(UTC)
    if not header:
        return retry_time(detail, now)
    try:
        seconds = float(header)
        if math.isnan(seconds):
            return None
        return now + timedelta(seconds=min(max(seconds, 0), _LONGEST.total_seconds()))
    except ValueError:
        pass
    try:
        at = parsedate_to_datetime(header)
    except (ValueError, OverflowError):
        return None
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    return min(at, now + _LONGEST)


def _error(raw: bytes) -> object:
    try:
        return json.loads(raw)["error"]
    except (ValueError, KeyError, TypeError):
        return raw.decode("utf-8", "replace")


def _detail(error: object, secret: str) -> str:
    text = error.get("message") if isinstance(error, Mapping) else error
    return clean(str(text or ""), secret)


def clean(text: str, secret: str) -> str:
    """Servers sometimes repeat the key in an error."""
    if secret:
        text = text.replace(secret, "[key]")
    return " ".join(text.split())[:300]


def _status_text(status: int, detail: str, why: Why | None) -> str:
    advice = "The account has no credit left, or reached a spending limit"
    if why != "money":
        advice = _ADVICE.get(
            status, "The model's server failed. Try again later" if status >= 500 else "Refused"
        )
    return f"{advice} (HTTP {status}): {detail}" if detail else f"{advice} (HTTP {status})."


_ADVICE = {
    400: "The request was refused",
    401: "The API key was refused. Check it",
    403: "The API key may not do this. Check it",
    404: "The model or address was not found. Check the model name and base URL",
    429: "The model's rate limit was reached. Try again later",
}
