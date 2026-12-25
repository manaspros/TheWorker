"""What a run says when its provider would not answer. The server here is a real one, on this
computer, so that statuses, headers and broken connections are what a client really meets."""

from __future__ import annotations

import json
import os
import socket
import struct
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.home import Home
from theworker_harness.native import http
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Anthropic, OpenAICompatible, Price
from theworker_harness.types import Finished, RunRequest, Usage

HOUR = timedelta(hours=1)


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)


def delta(finish: str | None = None, **fields: Any) -> dict[str, Any]:
    return {"choices": [{"delta": fields, "finish_reason": finish}]}


LOOK = {"index": 0, "id": "c1", "function": {"name": "list_files", "arguments": "{}"}}
ANSWERED = sse(
    delta("tool_calls", tool_calls=[LOOK]),
    {"choices": [], "usage": {"prompt_tokens": 1_000, "completion_tokens": 20}},
)
DONE = sse(
    delta("stop", content="ok"),
    {"choices": [], "usage": {"prompt_tokens": 1_100, "completion_tokens": 5}},
)
BEGUN = sse(delta(content="The answer is"))


class Provider:
    """Gives its replies in order, and the last one for ever."""

    def __init__(self) -> None:
        self.replies: list[tuple[int, dict[str, str], bytes]] = []
        self.asked = 0
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers["content-length"]))
                at = min(provider.asked, len(provider.replies) - 1)
                provider.asked += 1
                status, headers, body = provider.replies[at]
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
                if "content-length" in headers:  # it promised more: break the connection
                    reset = struct.pack("hh" if os.name == "nt" else "ii", 1, 0)
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, reset)
                    self.connection.close()

            def log_message(self, *_args: object) -> None:
                pass

        class Server(ThreadingHTTPServer):
            def handle_error(self, *_args: object) -> None:
                pass  # the broken connection

        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def says(self, status: int, error: object = None, **headers: str) -> None:
        named = {name.replace("_", "-"): value for name, value in headers.items()}
        self.replies.append((status, named, json.dumps({"error": error}).encode()))

    def streams(self, body: bytes, **headers: str) -> None:
        named = {name.replace("_", "-"): value for name, value in headers.items()}
        self.replies.append((200, named, body))


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Iterator[Provider]:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(http, "_WAIT_S", 0.0)
    made = Provider()
    thread = threading.Thread(target=made.server.serve_forever, args=(0.02,))
    thread.start()
    yield made
    made.server.shutdown()
    made.server.server_close()
    thread.join()


async def run(home: Home, repo: Path, model: Any) -> Finished:
    asked = RunRequest("r1", "Which files are there?", repo, "read_only")
    events = [e async for e in NativeEngine(home, model).run(asked)]
    last = events[-1]
    assert isinstance(last, Finished)
    return last


def openai(provider: Provider) -> OpenAICompatible:
    return OpenAICompatible("m", provider.url, price=Price(1, 1, 1))


@pytest.mark.parametrize(
    ("status", "error", "stopped", "asked"),
    [
        (401, {"message": "Bad key"}, "key", 1),
        (403, {"message": "This key may not use the model"}, "key", 1),
        (402, {"message": "Pay"}, "money", 1),
        (429, {"message": "Slow down", "type": "rate_limit_error"}, "limited", 4),
        (429, {"message": "Look at your plan", "code": "insufficient_quota"}, "money", 1),
        (429, {"message": "You reached your monthly spending limit"}, "money", 1),
        (400, {"message": "Your credit balance is too low to use the API"}, "money", 1),
        (408, None, "down", 4),
        (500, {"message": "Oops"}, "down", 4),
        (503, "busy", "down", 4),
        (529, {"message": "Overloaded", "type": "overloaded_error"}, "down", 4),
        # The provider did answer: the request itself is at fault, and nobody else must wait.
        (404, {"message": "No such model"}, None, 1),
        (409, {"message": "Conflict"}, None, 4),
        (400, {"message": "Not allowed in a prompt: 'quota exceeded, rate limit'"}, None, 1),
    ],
)
async def test_R17_a_refusal_says_why(
    home: Home,
    repo: Path,
    provider: Provider,
    status: int,
    error: object,
    stopped: str | None,
    asked: int,
) -> None:
    provider.says(status, error)
    finished = await run(home, repo, openai(provider))
    assert (finished.status, finished.stopped, finished.retry_at) == ("error", stopped, None)
    assert f"HTTP {status}" in str(finished.error)
    assert provider.asked == asked
    assert finished.usage == Usage()


async def test_R17_the_time_to_come_back_is_kept(
    home: Home, repo: Path, provider: Provider
) -> None:
    now = datetime.now(UTC)
    for header in ("3600", format_datetime(now + HOUR, usegmt=True)):
        provider.asked, provider.replies = 0, []
        provider.says(429, {"message": "Later"}, retry_after=header)
        finished = await run(home, repo, openai(provider))
        assert finished.stopped == "limited"
        assert finished.retry_at is not None
        assert abs(finished.retry_at - now - HOUR) < timedelta(seconds=30)
        assert provider.asked == 1  # nobody sits here for an hour, or asks sooner than told
    for header in ("soon", "nan", "-5", "Wed, 99 Foo 2026"):
        provider.asked, provider.replies = 0, []
        provider.says(503, retry_after=header)
        finished = await run(home, repo, openai(provider))
        assert finished.stopped == "down"
        assert finished.retry_at is None or finished.retry_at <= datetime.now(UTC)
        assert provider.asked == 4
    provider.replies = []
    provider.says(429, retry_after="9" * 400)
    finished = await run(home, repo, openai(provider))
    assert finished.retry_at is not None


async def test_R17_a_short_wait_is_waited_out(home: Home, repo: Path, provider: Provider) -> None:
    provider.says(429, retry_after="0")
    provider.says(503, retry_after="0.05")
    provider.streams(DONE)
    finished = await run(home, repo, openai(provider))
    assert (finished.status, finished.text, finished.stopped) == ("ok", "ok", None)


async def test_R17_answers_before_the_refusal_are_still_counted(
    home: Home, repo: Path, provider: Provider
) -> None:
    provider.streams(ANSWERED)
    provider.says(402, {"message": "No credit"})
    finished = await run(home, repo, openai(provider))
    assert (finished.status, finished.stopped) == ("error", "money")
    assert finished.usage == Usage(1_000, 0, 20)
    assert finished.cost_microusd == 1_020


async def test_R17_no_connection_is_an_outage(
    home: Home, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(http, "TRIES", 2)  # Windows takes two seconds to refuse each one
    monkeypatch.setattr(http, "_WAIT_S", 0.0)
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    with socket.socket() as taken:  # a port that nothing listens on
        taken.bind(("127.0.0.1", 0))
        model = OpenAICompatible("m", f"http://127.0.0.1:{taken.getsockname()[1]}")
        finished = await run(home, repo, model)
    assert finished.stopped == "down"
    assert "Could not connect" in str(finished.error)


async def test_R17_a_connection_that_breaks_is_an_outage_with_an_unknown_cost(
    home: Home, repo: Path, provider: Provider
) -> None:
    provider.streams(ANSWERED)
    provider.streams(BEGUN, content_length="5000")
    finished = await run(home, repo, openai(provider))
    assert (finished.status, finished.stopped) == ("error", "down")
    assert "connection to the model broke" in str(finished.error)
    assert provider.asked == 2  # it may have been billed, so it is not sent again
    assert finished.usage == Usage(1_000, 0, 20)
    assert finished.cost_microusd is None


@pytest.mark.parametrize(
    ("error", "stopped"),
    [
        ({"type": "overloaded_error", "message": "Overloaded"}, "down"),
        ({"type": "api_error", "message": "Internal"}, "down"),
        ({"type": "rate_limit_error", "message": "Slow down"}, "limited"),
        ({"type": "billing_error", "message": "Pay"}, "money"),
        ({"type": "authentication_error", "message": "Key"}, "key"),
        ({"type": "permission_error", "message": "Key"}, "key"),
        ({"code": 502, "message": "Upstream"}, "down"),
        ({"type": "invalid_request_error", "message": "rate limit in your text"}, None),
    ],
)
async def test_R17_an_error_inside_an_answer_says_why(
    home: Home, repo: Path, provider: Provider, error: dict[str, Any], stopped: str | None
) -> None:
    provider.streams(BEGUN + sse({"type": "error", "error": error}))
    finished = await run(home, repo, openai(provider))
    assert (finished.status, finished.stopped) == ("error", stopped)
    provider.replies = []
    provider.streams(sse({"type": "error", "error": error}))
    model = Anthropic("m", base_url=provider.url)
    assert (await run(home, repo, model)).stopped == stopped


async def test_R17_a_missing_key_is_said_to_be_the_key(
    home: Home, repo: Path, provider: Provider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    finished = await run(home, repo, openai(provider))
    assert (finished.stopped, provider.asked) == ("key", 0)
    # No model at all is a mistake in the config, not a provider that refuses.
    events = [e async for e in NativeEngine(home).run(RunRequest("r", "?", repo, "read_only"))]
    assert isinstance(events[-1], Finished)
    assert (events[-1].status, events[-1].stopped) == ("error", None)
