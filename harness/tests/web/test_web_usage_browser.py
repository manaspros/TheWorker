"""The Usage page, and a report against its log under a task's result. All made up."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect

from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.store.db import new_id, stamp
from theworker_harness.types import (
    Contract,
    EngineEvent,
    FileCheck,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Usage,
)

from .conftest import FakeEngine
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)


class Claiming(FakeEngine):
    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        said = "All tests pass. I pushed the branch."
        yield Started("session", "model")
        yield ToolStarted("1", "Bash", {"command": "pytest -q"})
        yield ToolFinished("1", False, "Exit code 1\n1 failed, 3 passed in 0.1s")
        (request.cwd / "done.txt").write_text("x", "utf-8")
        yield TextDelta(said)
        yield Finished("ok", said, Usage(1200, 0, 300), 1000, exit_code=0)


@pytest.fixture
def server(home: Home, tmp_path: Path) -> Iterator[Running]:
    folder = tmp_path / "report"
    folder.mkdir(parents=True)
    with _running(home, {"fake": Claiming()}, folder) as running:
        yield running


def _history(home: Home, folder: Path) -> None:
    task_id = tasks.create(
        home,
        home.owner,
        "Sort the inbox folder",
        folder,
        engine="fake",
        rule="FREQ=DAILY;BYHOUR=9",
    )
    now = datetime.now(UTC)
    with home.db.tx() as tx:
        for day in range(6):
            used = {"input_tokens": 4000 * (day + 1), "output_tokens": 500, "known": day != 2}
            tx.execute(
                "INSERT INTO runs(id, task_id, engine, status, usage, started_at)"
                " VALUES (?,?,'fake','ok',?,?)",
                (new_id("run"), task_id, json.dumps(used), stamp(now - timedelta(days=day))),
            )


def test_HQ08_the_page_shows_the_days_the_list_and_the_week(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    home: Home,
    tmp_path: Path,
) -> None:
    _history(home, tmp_path / "report")
    page = _open(browser, server, problems, scheme="dark")
    page.get_by_role("link", name="Schedules").click()
    page.get_by_role("link", name="Where the tokens went").click()
    expect(page.get_by_role("heading", name="The next 7 days")).to_be_visible()
    expect(page.get_by_role("list", name="Tokens by day").get_by_role("listitem")).to_have_count(7)
    expect(page.get_by_text("not enough yet")).to_be_visible()
    page.get_by_label("Group by").select_option("engine")
    expect(page.get_by_role("cell", name="total")).to_be_visible()
    _check(page, "90-usage-desktop")
    page.set_viewport_size({"width": 390, "height": 800})
    _check(page, "91-usage-phone")
    assert problems == []


def test_HK15_the_task_shows_what_the_log_contradicts(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    home: Home,
    tmp_path: Path,
) -> None:
    task_id = tasks.create(
        home,
        home.owner,
        "Make the file",
        tmp_path / "report",
        engine="fake",
        access="workspace_write",
        contract=Contract(checks=[FileCheck(path="done.txt")]),
    )
    page = _open(browser, server, problems, scheme="dark")
    page.goto(f"{page.url.split('#')[0]}#/task/{task_id}")
    report = page.get_by_role("list", name="The report against the log")
    expect(report).to_contain_text("Contradicted", timeout=20_000)
    expect(report).to_contain_text("I pushed the branch.")
    _check(page, "92-report-desktop")
    assert problems == []
