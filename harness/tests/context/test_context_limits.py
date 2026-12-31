"""What a search may cost: time in the harness, and money outside the built-in loop."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest

from theworker_harness.context import search
from theworker_harness.context.messages import ToolCall
from theworker_harness.context.tools import context_tools, with_searches
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Price, Scripted
from theworker_harness.toolbox import control_tools
from theworker_harness.types import (
    Finished,
    RunRequest,
    ToolContext,
    ToolError,
    ToolSpec,
    Usage,
)

QUOTE = [{"path": "src/net.py", "line": 5, "quote": "TIMEOUT_SECONDS = 41"}]
CLAIM = {"status": "found", "answer": "41", "evidence": QUOTE}


@pytest.mark.parametrize(
    "pattern",
    [
        "a?" * 28 + "a" * 28,
        "(a+)+$",
        "(a|a)" * 28 + "b",
        "[\x01-\U0010ffff]" * 600,  # slow to compile, not to run
    ],
)
def test_R10_no_pattern_can_hold_up_the_harness(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch, pattern: str
) -> None:
    (ctx.workspace / "long.txt").write_text("a" * 28 + "!\n", "utf-8")
    monkeypatch.setattr(search, "PATTERN_SECONDS", 1)
    started = time.monotonic()
    with pytest.raises(ToolError, match="simpler"):
        search.grep(ctx.workspace, pattern, ignore_case=True)
    assert time.monotonic() - started < 4


def test_R10_the_search_process_ends_by_itself_if_the_harness_is_gone() -> None:
    """Nobody waits for it here, as after a crash. It still stops, in the middle of a match."""
    asked = '[[["' + "a" * 40 + '!"]], "(a+)+$", 0]'
    child = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", search._MATCHER, "1"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert child.stdin is not None
    child.stdin.write(asked.encode())
    child.stdin.close()
    assert child.wait(timeout=10) != 0


def test_patterns_that_cannot_be_used_are_explained(ctx: ToolContext) -> None:
    for pattern in ("(", "(" * 900, "a{99999999999}", "[z-a]"):
        with pytest.raises(ToolError, match="not a valid"):
            search.grep(ctx.workspace, pattern)
    with pytest.raises(ToolError, match="too long"):
        search.grep(ctx.workspace, "x" * 5_000)


def test_words_are_searched_without_a_second_process(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", None)
    assert search.grep(ctx.workspace, "TIMEOUT_SECONDS|parseHTTPReply")[1] == 2
    assert search.grep(ctx.workspace, r"^TIMEOUT.SECONDS\b")[1] == 1


def add_run(home: Home, ctx: ToolContext) -> None:
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO chats(id, owner, title, engine, workspace, created_at, updated_at)"
            " VALUES ('c1', ?, 't', 'fake', ?, '2026-01-01', '2026-01-01')",
            (ctx.owner, str(ctx.workspace)),
        )
        tx.execute(
            "INSERT INTO runs(id, chat_id, engine, status, started_at)"
            " VALUES ('r1', 'c1', 'fake', 'running', '2026-01-01')"
        )


def test_R12_a_search_over_mcp_is_added_to_its_run(home: Home, ctx: ToolContext) -> None:
    ctx = replace(ctx, task_id=None, chat_id="c1")
    add_run(home, ctx)
    ended = Finished("ok", "done", Usage(10, 4, 2), 5)
    with home.db.tx() as tx:
        assert with_searches(tx, "r1", ended) == ended

    model = Scripted([ToolCall("r", "report", CLAIM)] * 2, price=Price(1000, 1000, 1000))
    find = next(t for t in context_tools(home, model) if t.name == "find")
    find.handler(ctx, {"question": "How long is the timeout?"})
    find.handler(ctx, {"question": "How long is the timeout?"})  # from the store, free
    with home.db.tx() as tx:
        total = with_searches(tx, "r1", ended)
        assert with_searches(tx, "another", ended) == ended
    assert total.usage.input_tokens > 10
    assert total.usage.output_tokens > 2
    extra = total.usage.input_tokens - 10 + total.usage.output_tokens - 2
    assert total.cost_microusd == 5 + extra * 1000

    # A search whose price is not known makes the total unknown, not smaller.
    free = next(
        t
        for t in context_tools(home, Scripted([ToolCall("r", "report", CLAIM)]))
        if t.name == "find"
    )
    free.handler(ctx, {"question": "And the retries?"})
    with home.db.tx() as tx:
        assert with_searches(tx, "r1", ended).cost_microusd is None


async def test_R12_the_built_in_loop_counts_its_searches_once(home: Home, ctx: ToolContext) -> None:
    add_run(home, ctx)
    price = Price(1000, 1000, 1000)
    scout = Scripted([ToolCall("r", "report", CLAIM)], price=price)
    model = Scripted([ToolCall("f", "find", {"question": "Timeout?"}), "41"], price=price)
    engine = NativeEngine(home, model, context_tools(home, scout), search="find")
    events = [e async for e in engine.run(RunRequest("r1", "?", ctx.workspace, "read_only"))]
    finished = events[-1]
    assert isinstance(finished, Finished)
    with home.db.tx() as tx:
        assert with_searches(tx, "r1", finished) == finished


def test_R12_a_search_that_breaks_is_still_counted(
    home: Home, ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = replace(ctx, task_id=None, chat_id="c1")
    add_run(home, ctx)

    def full(*_: Any) -> str:
        raise OSError("the disk is full")

    monkeypatch.setattr("theworker_harness.context.scout._look", full)
    model = Scripted(
        [ToolCall("a", "read_file", {"path": "src/net.py"})], price=Price(1000, 1000, 1000)
    )
    find = next(t for t in context_tools(home, model) if t.name == "find")
    assert "TIMEOUT_SECONDS" in find.handler(ctx, {"question": "TIMEOUT_SECONDS"})
    with home.db.tx() as tx:
        total = with_searches(tx, "r1", Finished("ok", "", Usage(), 0))
    assert total.usage.input_tokens > 0


async def test_a_chat_is_not_offered_the_tools_of_a_task(home: Home, ctx: ToolContext) -> None:
    seen: list[set[str]] = []

    def look(_s: str, _m: object, tools: Sequence[ToolSpec]) -> str:
        seen.append({t.name for t in tools})
        return "hi"

    controls: Any = None  # never called here
    task_only = control_tools(controls)
    skill = ToolSpec("load_skill", "", {"type": "object"}, "control", lambda _c, _a: "")
    add_run(home, ctx)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO tasks(id, owner, title, goal, workspace, contract, limits, status,"
            " created_at, updated_at)"
            " VALUES ('t1', ?, 't', 'g', ?, '{}', '{}', 'cancelled', '2026-01-01', '2026-01-01')",
            (ctx.owner, str(ctx.workspace)),
        )
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, status, started_at)"
            " VALUES ('r2', 't1', 'fake', 'running', '2026-01-01')"
        )
    for run_id in ("r1", "r2"):
        engine = NativeEngine(home, Scripted([look]), extra_tools=[*task_only, skill])
        async for _ in engine.run(RunRequest(run_id, "hi", ctx.workspace, "read_only")):
            pass
    names = {t.name for t in task_only}
    assert {"propose_next", "ask_person", "request_done"} <= names
    chat, task = seen
    assert not names & chat
    assert {"note", "recall", "load_skill"} <= chat
    assert names - {"ask"} <= task
    assert "ask" not in task  # it is alone, so there is nobody to ask
