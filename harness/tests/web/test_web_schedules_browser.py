"""The Schedules page and kept messages in a real browser, at desktop and phone width."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from theworker_harness.core.controls import EngineControls
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.toolbox import control_tools
from theworker_harness.types import ToolContext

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
    folder = tmp_path / "report"
    (folder / "inbox").mkdir(parents=True)
    with _running(home, {"fake": FakeEngine()}, folder) as running:
        yield running


def _sheet(page: Page, title: str) -> Locator:
    """Presses the schedule's line and returns the sheet that it opens."""
    page.get_by_role("listitem", name=title).get_by_role("button").click()
    return page.get_by_role("region", name=title)


def test_HP01_a_schedule_is_added_from_the_form_and_looked_after(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems)
    page.get_by_role("link", name="Schedules").click()
    expect(page.get_by_text("Nothing runs on a schedule yet.")).to_be_visible()
    page.get_by_role("button", name="Add a schedule").click()
    page.get_by_label("Goal").fill("Sort the inbox folder")
    page.get_by_label("Check 1").select_option(label="I decide")
    page.get_by_label("How often").fill("weekday 9am")
    expect(page.get_by_text("Runs every weekday at 09:00. Next times:")).to_be_visible()
    expect(page.locator(".times li")).to_have_count(5)
    page.get_by_label("Start only when").select_option(label="Files changed")
    page.get_by_label("Files in the folder, comma separated").fill("inbox/*")
    _check(page, "40-add-a-schedule-desktop")
    page.get_by_role("button", name="Add the schedule").click()

    row = _sheet(page, "Sort the inbox folder")
    expect(row.get_by_text("Watch", exact=True)).to_be_visible()
    expect(row.get_by_text("the files inbox/*")).to_be_visible()
    expect(row.get_by_text("It has not run yet")).to_be_visible()
    expect(row.get_by_text("0 tokens")).to_be_visible()

    row.get_by_role("button", name="Pause").click()
    row.get_by_role("button", name="Pause it").click()
    expect(row.get_by_text("Not while paused")).to_be_visible()
    # A pause is not something that waits for the person.
    expect(page.locator('section[data-group="needs_you"]')).to_have_count(0)
    expect(page.locator('section[data-group="waiting"]')).to_contain_text("Paused")
    _check(page, "41-schedule-paused-desktop")
    row.get_by_role("button", name="Resume").click()
    expect(row.get_by_role("button", name="Pause")).to_be_visible()

    row.get_by_role("button", name="Run once now").click()
    expect(row.get_by_text("Started.")).to_be_visible()
    expect(row.get_by_text("Finished, waits for your judgement").first).to_be_visible(
        timeout=20_000
    )
    row.get_by_role("button", name="Run once now").click()
    row.get_by_role("button", name="History").click()
    history = row.get_by_role("list", name="History")
    expect(history.get_by_text("Not judged", exact=True)).to_be_visible(timeout=20_000)
    expect(history.get_by_text("Resumed", exact=True)).to_be_visible()

    row.get_by_role("button", name="Change").click()
    row.get_by_label("How often").fill("monday 8am")
    expect(row.get_by_text("Runs every Monday at 08:00.")).to_be_visible()
    row.get_by_role("button", name="Save the change").click()
    expect(row.get_by_text("every Monday at 08:00 (")).to_be_visible()

    page.set_viewport_size({"width": 390, "height": 780})
    _check(page, "42-schedules-phone")
    row = _sheet(page, "Sort the inbox folder")
    row.get_by_role("button", name="Remove").click()
    row.get_by_role("button", name="Yes, remove it").click()
    expect(page.get_by_text("Nothing runs on a schedule yet.")).to_be_visible()
    assert problems == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_HP04_an_agents_proposal_is_approved_on_the_page(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    scheme: str,
) -> None:
    home = server.home
    page = _open(browser, server, problems, width=390, height=780, scheme=scheme)
    page.get_by_label("Message").fill("Keep an eye on the news.")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_text("I looked at the folder.")).to_be_visible(timeout=15_000)
    chat = home.db.read().execute("SELECT id, workspace FROM chats").fetchone()
    context = ToolContext(
        "run_x", LOCAL_OWNER, Path(chat["workspace"]), "read_only", chat_id=chat["id"]
    )
    (tool,) = [t for t in control_tools(EngineControls(home)) if t.name == "schedule"]
    tool.handler(context, {"action": "propose", "goal": "Look at the news", "when": "day 8am"})

    page.goto(server.url.split("/#")[0].rstrip("/") + "/#/schedules")
    row = _sheet(page, "Look at the news")
    shown = row.get_by_label("What you are asked to allow")
    for said in ("every day at 08:00", "Access: read only", "Done when:", "is not known yet"):
        expect(shown).to_contain_text(said)
    expect(row.get_by_text("Waits for your yes")).to_be_visible()
    _check(page, f"43-proposal-phone-{scheme}")
    page.keyboard.press("Escape")
    _check(page, f"43-schedules-line-phone-{scheme}")
    page.set_viewport_size({"width": 1360, "height": 860})
    _check(page, f"44-proposal-desktop-{scheme}")

    row.get_by_role("link", name="Look at the news").click()
    card = page.get_by_label("What you are asked to allow")
    expect(card).to_contain_text("A new schedule: Look at the news")
    page.get_by_role("button", name="Approve exactly this").click()
    expect(page.get_by_text("This is a schedule.")).to_be_visible()
    page.get_by_role("link", name="Schedules", exact=True).click()
    expect(row.get_by_text("Waits for your yes")).to_have_count(0)
    expect(row.get_by_role("button", name="Pause")).to_be_visible()
    assert problems == []


def test_HP08_a_job_is_added_from_the_form(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems, scheme="dark")
    page.get_by_role("link", name="Schedules").click()
    page.get_by_role("button", name="Add a schedule").click()
    page.get_by_label("What runs").select_option(label="A command, with no model (a job)")
    page.get_by_label("Name", exact=True).fill("Weekly numbers")
    page.get_by_label("One command on each line").fill("python report.py")
    page.get_by_label("How often").fill("monday 8am")
    _check(page, "45-add-a-job-desktop-dark")
    page.get_by_role("button", name="Add the schedule").click()
    row = _sheet(page, "Weekly numbers")
    expect(row.get_by_text("Job", exact=True)).to_be_visible()
    expect(row.get_by_text("None: a job calls no model")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 780})
    _check(page, "46-job-phone-dark")
    assert problems == []
