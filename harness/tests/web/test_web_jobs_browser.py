"""Changing what a job runs, names of variables, when the next try is, and the parts of a bot."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.store import events

from .conftest import FakeEngine
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)


@pytest.fixture
def server(home: Home, tmp_path: Path) -> Iterator[Running]:
    folder = tmp_path / "shop"
    folder.mkdir()
    (folder / "report.py").write_text("print('one')\n", "utf-8")
    (folder / "totals.py").write_text("print('two')\n", "utf-8")
    with _running(home, {"fake": FakeEngine()}, folder) as running:
        yield running


def _base(server: Running) -> str:
    return server.url.split("/#")[0].rstrip("/")


def _job(page: Page) -> Locator:
    page.get_by_role("link", name="Schedules").click()
    page.get_by_role("button", name="Add a schedule").click()
    page.get_by_label("What runs").select_option("job")
    page.get_by_label("Name", exact=True).fill("Weekly numbers")
    page.get_by_label("One command on each line").fill("python report.py")
    page.get_by_label("How often").fill("monday 8am")
    # A value typed beside a name is not sent.
    names = page.get_by_label("Variables it may see, names only (optional)")
    names.fill("REPORT_TOKEN=hunter2")
    page.get_by_role("button", name="Add the schedule").click()
    expect(page.get_by_role("alert")).to_contain_text("Write names only")
    names.fill("")
    page.get_by_role("button", name="Add the schedule").click()
    page.get_by_role("listitem", name="Weekly numbers").get_by_role("button").click()
    sheet = page.get_by_role("region", name="Weekly numbers", exact=True)
    sheet.get_by_role("button", name="Change", exact=True).click()
    return sheet


def test_HP08_a_job_is_changed_only_after_the_person_saw_what_would_run(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems)
    sheet = _job(page)
    form = sheet.get_by_role("form", name="Change what Weekly numbers runs")
    commands = form.get_by_label("Commands, one on each line")
    expect(commands).to_have_value("python report.py")
    commands.fill("python totals.py")
    form.get_by_role("button", name="Show what would run").click()
    would = sheet.get_by_role("region", name="What would run")
    expect(would.get_by_label("Commands that would run")).to_have_text("python totals.py")
    expect(would.get_by_label("Text of totals.py")).to_contain_text("print('two')")
    _check(page, "80-job-change")

    # Typing again takes the yes away.
    commands.fill("python report.py")
    expect(would).to_have_count(0)
    commands.fill("python totals.py")
    form.get_by_role("button", name="Show what would run").click()
    expect(would.get_by_label("Text of totals.py")).to_be_visible()

    # The script changes after it was shown: the yes is refused, and nothing changes.
    (server.folder / "totals.py").write_text("print('something else')\n", "utf-8")
    would.get_by_role("button", name="Yes, run exactly this").click()
    expect(sheet.get_by_role("alert")).to_have_text("It changed since you looked. Look again.")
    expect(would).to_have_count(0)

    form.get_by_role("button", name="Show what would run").click()
    expect(would.get_by_label("Text of totals.py")).to_contain_text("something else")
    would.get_by_role("button", name="Yes, run exactly this").click()
    expect(form).to_have_count(0)  # saved; before that, "Change" would only close it
    sheet.get_by_role("button", name="Change", exact=True).click()
    expect(commands).to_have_value("python totals.py")
    # The browser says on its console that a request was refused, which this test asks for.
    assert [p for p in problems if "Failed to load resource" not in p] == []


def test_the_time_of_the_next_try_is_shown_while_it_is_still_to_come(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems)
    page.get_by_label("Message").fill("Go through the orders")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_text("I looked at the folder.")).to_be_visible(timeout=15_000)
    chat = str(server.home.db.read().execute("SELECT id FROM chats").fetchone()[0])

    def failed(retry_at: datetime) -> None:
        data = {"status": "failed", "stopped": "limited", "error": "limited"}
        with server.home.db.tx() as tx:
            events.emit(
                tx,
                LOCAL_OWNER,
                "finished",
                data | {"retry_at": retry_at.isoformat()},
                chat_id=chat,
            )

    failed(datetime.now(UTC) - timedelta(hours=1))
    failed(datetime.now(UTC) + timedelta(hours=2))
    said = page.get_by_text("It can be tried again")
    expect(said).to_have_count(1, timeout=15_000)
    _check(page, "81-next-try")
    assert problems == []


@pytest.mark.parametrize("width", [1280, 390])
def test_a_bot_has_four_parts(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    width: int,
) -> None:
    page = _open(browser, server, problems, width=width, height=800, scheme="dark")
    page.goto(f"{_base(server)}/#/bots")
    page.get_by_label("Name", exact=True).fill("Release bot")
    page.get_by_label("Instructions").fill("Prepare releases.")
    expect(page.get_by_label("Agent that does the thinking")).to_contain_text("Choose for me")
    page.get_by_role("button", name="Create the bot").click()
    parts = page.get_by_role("navigation", name="Parts of this bot")
    expect(parts.get_by_role("link")).to_have_text(["Services", "Skills", "How it works", "People"])
    for name, shows in (
        ("Services", page.get_by_role("heading", name="Release bot can use")),
        ("Skills", page.get_by_text("A skill is a written guide that the bot follows")),
        ("How it works", page.get_by_label("What it should know and do")),
        ("People", page.get_by_role("heading", name="Members")),
    ):
        parts.get_by_role("link", name=name, exact=True).click()
        expect(shows).to_be_visible()
        expect(parts.get_by_role("link", name=name, exact=True)).to_have_attribute(
            "aria-current", "page"
        )
        _check(page, f"82-bot-{name.split()[0].lower()}-{width}")
    assert problems == []
