"""Whether an engine can say why its provider would not answer (docs/ALWAYS-ON.md, section 3).

No refusal was recorded live. The shapes are those of the Agent SDK's types and of Codex's error.rs.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from engine_support import FIXTURES, HERE, collect, finish_of

from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.engines.refusal import by_words, retry_time
from theworker_harness.home import Home
from theworker_harness.types import Engine, Finished, RunRequest, TextDelta, Usage

NOW = datetime(2027, 1, 4, 10, 0, tzinfo=UTC)
Record = dict[str, Any]


class Failing:
    """A CLI that prints these records, writes `stderr` and exits with `code`."""

    def __init__(self, folder: Path, home: Home, workspace: Path) -> None:
        self.folder, self.home, self.workspace = folder, home, workspace
        self.said = ""

    async def run(self, kind: str, *records: Record, stderr: str = "", code: int = 1) -> Finished:
        lines = "".join(json.dumps(r) + "\n" for r in records)
        (self.folder / "replay.jsonl").write_text(lines, "utf-8")
        (self.folder / "stderr.txt").write_text(stderr, "utf-8")
        (self.folder / "exit.txt").write_text(str(code), "utf-8")
        argv = [sys.executable, str(HERE / "fake_cli.py"), "fail", str(self.folder)]
        engines: dict[str, Callable[[], Engine]] = {
            "claude": lambda: ClaudeEngine(self.home, command=argv),
            "codex": lambda: CodexEngine(self.home, command=argv),
            "command": lambda: CommandEngine("mine", CommandSpec(argv=tuple(argv))),
        }
        engine = engines[kind]()
        request = RunRequest(run_id="r", prompt="p", cwd=self.workspace, access="read_only")
        events = await collect(engine.run(request))
        self.said = "".join(e.text for e in events if isinstance(e, TextDelta))
        return finish_of(events)


@pytest.fixture
def cli(tmp_path: Path, home: Home, workspace: Path) -> Failing:
    folder = tmp_path / "cli"
    folder.mkdir()
    return Failing(folder, home, workspace)


def claude(text: str, **more: Any) -> list[Record]:
    """What Claude Code prints when a request is refused: its own message, then the result."""
    message = {"role": "assistant", "content": [{"type": "text", "text": text}]}
    error = more.pop("error", "unknown")
    return [
        {"type": "system", "subtype": "init", "session_id": "s", "model": "m"},
        *more.pop("before", []),
        {"type": "assistant", "message": message, "error": error, "session_id": "s"},
        {
            "type": "result",
            "subtype": "success",
            "is_error": True,
            "result": text,
            "session_id": "s",
            "total_cost_usd": 0,
            "usage": {"input_tokens": 0, "output_tokens": 0},
            **more,
        },
    ]


def limit(**info: Any) -> Record:
    return {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", **info}}


async def test_HT05_claude_says_that_a_plan_limit_was_reached_and_until_when(cli: Failing) -> None:
    resets = int(NOW.timestamp())
    said = claude(
        "You've hit your weekly limit",
        error="rate_limit",
        before=[limit(resetsAt=resets)],
        api_error_status=429,
    )
    finished = await cli.run("claude", *said)
    assert (finished.status, finished.stopped, finished.retry_at) == ("error", "limited", NOW)
    # Nothing was used, and what Claude Code says about the error is no answer of the model.
    assert (finished.usage, finished.cost_microusd) == (Usage(), 0)
    assert (finished.text, cli.said) == ("", "")
    assert "weekly limit" in (finished.error or "")


@pytest.mark.parametrize(
    ("text", "more", "why"),
    [
        ("Credit balance is too low", {"error": "billing_error"}, "money"),
        ("You've hit your org's monthly spend limit", {"error": "rate_limit"}, "money"),
        ("Not included", {"before": [limit(errorCode="credits_required")]}, "money"),
        ("Invalid API key", {"error": "authentication_failed"}, "key"),
        ("Login expired · Please run /login", {}, "key"),
        ("API Error: 500 Internal server error", {"error": "server_error"}, "down"),
        ("Unable to connect to API", {}, "down"),
        ("Something new", {"api_error_status": 529}, "down"),
        ("The model said no", {}, None),
    ],
)
async def test_HT06_claude_says_why_it_was_refused(
    cli: Failing, text: str, more: Record, why: str | None
) -> None:
    assert (await cli.run("claude", *claude(text, **more))).stopped == why


async def test_HT05_claude_killed_while_it_retried_says_the_provider_was_down(cli: Failing) -> None:
    start = {"type": "system", "subtype": "init", "session_id": "s", "model": "m"}
    retry = {"type": "system", "subtype": "api_retry", "attempt": 3, "error": "overloaded"}
    assert (await cli.run("claude", start, retry)).stopped == "down"


async def test_a_run_that_worked_or_hit_our_own_limit_was_not_refused(cli: Failing) -> None:
    lines = (FIXTURES / "claude_tools.jsonl").read_text("utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    warned = await cli.run("claude", limit(resetsAt=1), *records, code=0)
    assert (warned.status, warned.stopped, warned.retry_at) == ("ok", None, None)
    records[-1] |= {"subtype": "error_max_turns", "is_error": True, "errors": ["rate limit"]}
    assert (await cli.run("claude", *records)).stopped is None


async def test_HT05_codex_says_why_and_until_when(cli: Failing) -> None:
    begun = [{"type": "thread.started", "thread_id": "t"}, {"type": "turn.started"}]
    text = "You\u2019ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro) or"
    text += " try again at Jan 7th, 2027 3:05 PM."
    failed = {"type": "turn.failed", "error": {"message": text}}
    finished = await cli.run("codex", *begun, failed)
    there = datetime(2027, 1, 7, 15, 5).astimezone()
    assert (finished.stopped, finished.retry_at) == ("limited", there)
    assert (finished.usage, finished.cost_microusd) == (Usage(), 0)

    # It had worked, so what it used is unknown and not nothing.
    item = {"id": "1", "type": "agent_message", "text": "Looking."}
    worked = await cli.run("codex", *begun, {"type": "item.completed", "item": item}, failed)
    assert (worked.stopped, worked.usage, worked.cost_microusd) == (
        "limited",
        Usage(known=False),
        None,
    )
    cut = "stream disconnected before completion: error sending request"
    broke = await cli.run("codex", *begun, {"type": "turn.failed", "error": {"message": cut}})
    assert (broke.stopped, broke.usage.known) == ("down", False)


@pytest.mark.parametrize(
    ("code", "stderr", "why"),
    [
        (75, "", "down"),
        (69, "", "down"),
        (1, "Error: HTTP 429", "limited"),
        (1, "no such file", None),
    ],
)
async def test_HT05_a_command_says_why_by_its_exit_code_or_stderr(
    cli: Failing, code: int, stderr: str, why: str | None
) -> None:
    assert (await cli.run("command", stderr=stderr, code=code)).stopped == why


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("You\u2019ve hit your usage limit. Visit https://x to purchase more credits.", "limited"),
        ("Your workspace is out of credits. Add credits to continue.", "money"),
        ("You hit your spend cap set in your workspace.", "money"),
        ("Quota exceeded. Check your plan and billing details.", "money"),
        ("exceeded retry limit, last status: 429 Too Many Requests", "limited"),
        ("exceeded retry limit, last status: 503 Service Unavailable", "down"),
        ("unexpected status 401 Unauthorized: x, url: https://y", "key"),
        ("Your access token could not be refreshed. Please log out and sign in again.", "key"),
        ("Selected model is at capacity. Please try a different model.", "down"),
        ("Connection failed: dns", "down"),
        ("unexpected status 400 Bad Request: no such model", None),
        (
            "stream disconnected before completion: Incomplete response returned,"
            " reason: content_filter",
            None,
        ),
        ("the engine exited with code 1 without finishing: expected 429 rows", None),
    ],
)
def test_HT06_the_words_of_a_refusal(text: str, why: str | None) -> None:
    assert by_words(text) == why


def test_HT05_the_time_a_provider_names() -> None:
    today = NOW.astimezone()
    assert retry_time("or try again at 3:05 PM.", NOW) == today.replace(hour=15, minute=5)
    assert retry_time("Please try again in 1.5s.", NOW) == NOW + timedelta(seconds=1.5)
    assert retry_time("try again in 2 hours 5 minutes", NOW) == NOW + timedelta(minutes=125)
    assert retry_time("Try again later.", NOW) is None
    assert retry_time("try again at Foo 99th, 2027 3:05 PM", NOW) is None
