"""Review: limits that do not hold, and wakes that come twice, late or never (R1, R10, R12)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from core_support import DONE, Clock, Fake, make

from theworker_harness.context import search
from theworker_harness.context.messages import ToolCall
from theworker_harness.context.tools import context_tools
from theworker_harness.core import orchestrate, tasks, tick
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.native.models import Price, Scripted
from theworker_harness.types import (
    Finished,
    Limits,
    RunRequest,
    ToolContext,
    ToolError,
    Usage,
)


def later(clock: Clock, engine: Fake, home: Home, times: int) -> None:
    for _ in range(times):
        asyncio.run(tick.tick(home, {"fake": engine}))
        clock.move(days=1)


def test_R10_a_token_limit_stops_when_the_tokens_are_unknown(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """Command engines never report usage, and lost or stopped runs have none. A money limit
    treats that as unknown and asks. A token limit counts it as zero."""
    engine = Fake(lambda request: Finished("ok", "no usage reported", Usage(), None))
    task_id = make(home, workspace, limits=Limits(max_tokens=1000, max_no_progress=99))
    later(clock, engine, home, 4)
    assert tasks.get(home, home.owner, task_id).waiting_kind == "budget", (
        f"{len(engine.requests)} runs of unknown size under a limit of 1000 tokens"
    )


async def test_R10_runs_at_the_same_time_share_one_money_limit(home: Home, workspace: Path) -> None:
    parent = make(home, workspace, limits=Limits(max_microusd=1_000_000), access="read_only")
    parts = [orchestrate.Part(n, "Do it", DONE, limits=Limits()) for n in ("one", "two")]
    engine = Fake(pause=0.3)
    orchestrate.split(home, home.owner, parent, parts)
    await tick.tick(home, {"fake": engine}, max_parallel=2)
    allowed = [request.max_microusd or 0 for request in engine.requests[:2]]
    assert sum(allowed) <= 1_000_000, f"together they were allowed {allowed}"


async def test_R12_a_search_through_mcp_is_part_of_what_the_run_cost(
    home: Home, workspace: Path
) -> None:
    """Claude Code and Codex call `find` in another process. Its model calls are paid too."""
    (workspace / "a.txt").write_text("port = 8080\n", "utf-8")
    claim = {
        "status": "found",
        "answer": "8080",
        "evidence": [{"path": "a.txt", "line": 1, "quote": "port = 8080"}],
    }
    model = Scripted([ToolCall("r", "report", claim)], price=Price(1000, 1000, 1000))
    find = next(t for t in context_tools(home, model) if t.name == "find")

    def act(request: RunRequest) -> Finished:
        context = ToolContext(request.run_id, home.owner, workspace, "read_only", task_id)
        find.handler(context, {"question": "Which port is used?"})
        return Finished("ok", "done", Usage(10, 0, 10), 5)

    task_id = make(home, workspace, limits=Limits(max_microusd=10_000_000))
    await tick.tick(home, {"fake": Fake(act)})
    (event,) = home.db.read().execute(
        "SELECT json_extract(data, '$.cost_microusd') AS cost FROM events WHERE type = 'finding'"
    )
    assert event["cost"] > 0
    spent = tick._spent(home.db.read(), task_id)[1]
    assert spent == 5 + event["cost"], "the search was paid and is in no total"


def test_R1_a_moved_occurrence_runs_once(home: Home, workspace: Path, clock: Clock) -> None:
    """Daily at 9. On Monday at 10 the person moves Tuesday's run to Monday 18:00."""
    task_id = make(home, workspace, rule="FREQ=DAILY;BYHOUR=9", contract=DONE)
    (workspace / "done.txt").touch()
    tasks.reschedule(home, home.owner, task_id, datetime(2027, 1, 4, 18, tzinfo=UTC))
    engine = Fake()
    clock.now = datetime(2027, 1, 4, 18, 1, tzinfo=UTC)
    asyncio.run(tick.tick(home, {"fake": engine}))
    clock.now = datetime(2027, 1, 5, 9, 1, tzinfo=UTC)
    asyncio.run(tick.tick(home, {"fake": engine}))
    assert len(engine.requests) == 1, "Tuesday's work was done on Monday and again on Tuesday"


def test_R1_a_dead_worker_is_noticed_after_the_clock_is_set_back(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The clock was a day fast, the worker died, then the clock was corrected. A lease lasts 90
    seconds, so one that ends tomorrow cannot be real."""
    task_id = make(home, workspace)
    assert tick.claim_next(home, {"fake": Fake().probe()}, "dead", set()) is not None
    clock.move(days=-1)
    tick.recover(home)
    assert tasks.get(home, home.owner, task_id).status != "running", "stuck until tomorrow"


async def test_one_writer_works_in_a_folder_and_what_is_in_it(home: Home, workspace: Path) -> None:
    inner = workspace / "inner"
    inner.mkdir()
    now, most = 0, 0

    class Counting(Fake):
        async def run(self, request: RunRequest):  # type: ignore[no-untyped-def]
            nonlocal now, most
            now += 1
            most = max(most, now)
            await asyncio.sleep(0.2)
            now -= 1
            yield Finished("ok", "")

    make(home, workspace)
    make(home, inner)
    await tick.tick(home, {"fake": Counting()}, max_parallel=2)
    assert most == 1, "two writers changed the same files at the same time"


_RULE = """
import sys
from datetime import UTC, datetime
from theworker_harness.core.errors import CoreError
from theworker_harness.core.schedule import anchored
try:
    anchored("FREQ=MINUTELY;BYMONTH=2;BYMONTHDAY=30", "UTC", datetime(2027, 1, 1, tzinfo=UTC))
except CoreError:
    print("refused")
"""


def test_R10_a_schedule_that_never_comes_is_refused_quickly() -> None:
    """30 February. The rule is worked out while the database is locked for writing."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", _RULE], capture_output=True, text=True, timeout=4
        )
    except subprocess.TimeoutExpired:
        pytest.fail("still looking for 30 February after 4 seconds, with the database locked")
    assert done.stdout.strip() == "refused", done.stderr


def test_R10_a_slow_pattern_without_a_star_can_be_stopped(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`a?` repeated is as slow as `a*`. It runs in the harness's own process, where nothing,
    not even the run's time limit, can stop it."""
    monkeypatch.setattr(search, "PATTERN_SECONDS", 1)
    size = 25
    (workspace / "a.txt").write_text("a" * size + "\n", "utf-8")
    started = time.monotonic()
    with pytest.raises(ToolError):
        search.grep(workspace, "a?" * size + "a" * size)
    assert time.monotonic() - started < 4


def test_R3_a_task_cannot_be_given_the_harnesss_own_folder(home: Home, workspace: Path) -> None:
    """config.toml there names the commands the harness starts. An engine with write access to
    the folder could add one."""
    for folder in (home.path, home.path.parent):
        with pytest.raises(CoreError):
            make(home, folder)
