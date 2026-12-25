"""One streamed POST: retries before the first byte, server-sent events, errors in plain words."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from ..context.clean import hide_variable

TRIES = 4
_WAIT_S = 2.0
_MAX_WAIT_S = 60.0
_TIMEOUT = httpx.Timeout(connect=20, read=300, write=60, pool=20)
_BUSY = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


class ModelError(Exception):
    """Shown to the person: what happened and what to do.

    `maybe_billed`: the server had started to answer, so the call may cost money we cannot see.
    """

    def __init__(self, text: str, *, maybe_billed: bool = False) -> None:
        super().__init__(text)
        self.maybe_billed = maybe_billed


@dataclass(frozen=True)
class Key:
    """The name of an environment variable. The value is read when needed and never kept."""

    env: str

    def __post_init__(self) -> None:
        hide_variable(self.env)

    def read(self) -> str:
        value = os.environ.get(self.env, "").strip()
        if not value:
            raise ModelError(f"Set the environment variable {self.env} to your API key.")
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
    wait_s: float = _WAIT_S,
) -> AsyncIterator[dict[str, Any]]:
    """The JSON of each `data:` line. Tries again only while nothing has been received."""
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    sent = {"content-type": "application/json", "accept": "text/event-stream", **headers}
    async with httpx.AsyncClient(timeout=_TIMEOUT, transport=transport) as client:
        for left in reversed(range(TRIES)):
            pause = min(wait_s * 2 ** (TRIES - 1 - left), _MAX_WAIT_S)
            try:
                async with client.stream("POST", url, content=data, headers=sent) as reply:
                    if reply.status_code == 200:
                        async for event in _parse(reply):
                            yield event
                        return
                    detail = _explain(await reply.aread(), secret)
                    if reply.status_code not in _BUSY or not left:
                        raise ModelError(_status_text(reply.status_code, detail))
                    pause = _asked_wait(reply.headers.get("retry-after"), pause)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
                if not left:
                    host = httpx.URL(url).host
                    raise ModelError(
                        f"Could not connect to {host}. Check the network and the base URL."
                    ) from error
            except httpx.HTTPError as error:
                # The request may have been worked on and billed, so it is not sent again here.
                raise ModelError(
                    f"The connection to the model broke ({type(error).__name__}). Run it again.",
                    maybe_billed=True,
                ) from None
            await asyncio.sleep(pause)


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


def _asked_wait(header: str | None, otherwise: float) -> float:
    try:
        return min(max(float(header or ""), 0.0), _MAX_WAIT_S)
    except ValueError:
        return otherwise


def _explain(raw: bytes, secret: str) -> str:
    try:
        error = json.loads(raw)["error"]
        text = error["message"] if isinstance(error, dict) else error
    except (ValueError, KeyError, TypeError):
        text = raw.decode("utf-8", "replace")
    return clean(str(text), secret)


def clean(text: str, secret: str) -> str:
    """Servers sometimes repeat the key in an error."""
    if secret:
        text = text.replace(secret, "[key]")
    return " ".join(text.split())[:300]


def _status_text(status: int, detail: str) -> str:
    advice = {
        400: "The request was refused",
        401: "The API key was refused. Check it",
        402: "The account has no credit left",
        403: "The API key may not do this. Check it",
        404: "The model or address was not found. Check the model name and base URL",
        429: "The model's rate limit was reached. Try again later",
    }.get(status, "The model's server failed. Try again later" if status >= 500 else "Refused")
    return f"{advice} (HTTP {status}): {detail}" if detail else f"{advice} (HTTP {status})."
