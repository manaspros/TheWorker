"""The line and the sheets in a real browser: one decision once, a point and its sheet, the pile on
a phone, a long chat, and both sizes and themes at four widths."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from tests.connect.standin import Standin
from theworker_harness.core import approvals, tasks
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.store import events
from theworker_harness.types import Contract, PersonCheck

from .conftest import FakeEngine
from .connect_kit import Agent
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)
from .test_web_connect_browser import a_bot_ready, say


@pytest.fixture
def server(home: Home, tmp_path: Path) -> Iterator[Running]:
    folder = tmp_path / "shop"
    folder.mkdir()
    with _running(home, {"fake": FakeEngine()}, folder) as running:
        yield running


def _later() -> datetime:
    return datetime.now(UTC) + timedelta(days=1)


def _base(server: Running) -> str:
    return server.url.split("/#")[0].rstrip("/")


def _task_that_asks(server: Running) -> str:
    """A task that waits for a yes, with its request on record."""
    task = tasks.create(
        server.home,
        LOCAL_OWNER,
        "Send the weekly report",
        server.folder,
        engine="fake",
        contract=Contract(checks=[PersonCheck()]),
        start_at=_later(),
    )
    approvals.ask(server.home, task, "send_report", {"to": "office@example.com", "pages": 3})
    return task


def _chat(page: Page, server: Running, groups: int) -> str:
    """A chat with `groups` answers, each after one tool call: two entries on the line each."""
    page.get_by_label("Message").fill("Go through the orders")
    page.get_by_role("button", name="Send", exact=True).click()
    expect(page.get_by_text("I looked at the folder.")).to_be_visible(timeout=15_000)
    chat = str(server.home.db.read().execute("SELECT id FROM chats").fetchone()[0])
    with server.home.db.tx() as tx:
        for i in range(groups):
            call = f"long-{i}"
            started = {"id": call, "name": "read_file", "input": {"path": f"order-{i}.txt"}}
            done = {"id": call, "ok": i % 7 != 3, "output": f"<b>order {i}</b>"}
            said = {"id": f"m-{i}", "role": "agent", "text": f"Order {i} is checked."}
            for kind, data in (("tool_started", started), ("tool_finished", done)):
                events.emit(tx, LOCAL_OWNER, kind, data, chat_id=chat)
            events.emit(tx, LOCAL_OWNER, "message", said, chat_id=chat)
    expect(page.get_by_text(f"Order {groups - 1} is checked.")).to_be_visible(timeout=15_000)
    return chat


def test_a_decision_is_on_the_page_once(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    task = _task_that_asks(server)
    page = _open(browser, server, problems)
    page.goto(f"{_base(server)}/#/task/{task}")

    expect(page.get_by_role("button", name="Approve exactly this")).to_have_count(1)
    expect(page.get_by_role("button", name="Deny")).to_have_count(1)
    expect(page.get_by_label("Exact payload of send_report")).to_have_count(1)
    line = page.get_by_role("region", name="Task activity").get_by_role(
        "button", name="Approve send_report?"
    )
    expect(line).to_have_count(1)
    expect(page.locator(".e.end:not(.settled)")).to_have_count(1)
    _check(page, "60-one-decision")

    page.get_by_role("button", name="Approve exactly this").click()
    # The yellow goes out and the line says what happened.
    said = page.get_by_role("region", name="Task activity")
    expect(said.get_by_role("button", name="You approved: send_report")).to_be_visible()
    expect(page.get_by_role("button", name="Approve send_report?")).to_have_count(0)
    expect(page.get_by_role("button", name="Approve exactly this")).to_have_count(0)
    assert problems == []


def test_a_new_request_never_takes_the_place_of_the_one_in_front(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    task = _task_that_asks(server)
    page = _open(browser, server, problems)
    page.goto(f"{_base(server)}/#/task/{task}")
    front = page.locator(".sheet.front")
    expect(front.get_by_label("Exact payload of send_report")).to_be_visible()
    approvals.ask(server.home, task, "delete_archive", {"all": True})
    # It is told on the line and lies on the pile. The buttons under the pointer stay the same ones.
    said = page.get_by_role("region", name="Task activity")
    later = said.get_by_role("button", name="Approve delete_archive?")
    expect(later).to_be_visible(timeout=15_000)
    expect(front.get_by_label("Exact payload of send_report")).to_be_visible()
    expect(page.get_by_role("button", name="Approve exactly this")).to_have_count(1)
    assert problems == []


def test_the_pop_up_is_never_shown_together_with_its_sheet(
    browser: Browser,  # noqa: F811
    home: Home,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    service = Standin().start()
    folder = tmp_path / "shop"
    folder.mkdir()
    try:
        with _running(home, {"agent": Agent(home)}, folder) as server:
            a_bot_ready(home, service)
            page = _open(browser, server, problems)
            say(page, "Release bot", "Post a note that we ship on Friday.")
            dialog = page.get_by_role("dialog", name="Sign in to notes")
            expect(dialog).to_be_visible(timeout=15_000)
            expect(page.get_by_label("Exact arguments of add_note")).to_have_count(1)
            expect(page.locator(".sheet[data-id^='card-']")).to_have_count(0)

            dialog.get_by_role("button", name="Not now").click()
            expect(page.locator(".sheet.front[data-id^='card-']")).to_have_count(1)
            expect(page.get_by_label("Exact arguments of add_note")).to_have_count(1)
            expect(page.get_by_role("button", name="Sign in at")).to_have_count(1)
    finally:
        service.stop()
    assert problems == []


def test_a_point_and_its_sheet_choose_each_other_by_mouse_and_keyboard(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems)
    _chat(page, server, 3)
    points = page.locator(".e[data-sheet]")
    front = page.locator(".sheet.front")
    expect(points).to_have_count(4)  # the answer that was sent, and the three added
    first, second = points.nth(0), points.nth(1)
    one, two = first.get_attribute("data-sheet"), second.get_attribute("data-sheet")
    assert one
    assert two

    # The words, then the point itself, by mouse.
    first.get_by_role("button").click()
    expect(front).to_have_attribute("data-id", one)
    second.locator(".dot").click()
    expect(front).to_have_attribute("data-id", two)
    expect(second.get_by_role("button")).to_have_attribute("aria-current", "true")

    # The sheet's top edge marks its point.
    page.locator(f".sheet[data-id='{one}'] .tab").click()
    expect(first.get_by_role("button")).to_have_attribute("aria-current", "true")
    expect(second.get_by_role("button")).not_to_have_attribute("aria-current", "true")

    # By keyboard the focus stays on what was pressed.
    words = second.get_by_role("button")
    words.focus()
    page.keyboard.press("Enter")
    expect(front).to_have_attribute("data-id", two)
    expect(words).to_be_focused()
    edge = page.locator(f".sheet[data-id='{one}'] .tab")
    edge.focus()
    page.keyboard.press("Space")
    expect(front).to_have_attribute("data-id", one)
    expect(edge).to_be_focused()
    expect(edge).to_have_attribute("aria-expanded", "true")

    # What a service or a tool said is shown as text.
    words.click()
    expect(front.get_by_text("<b>order 0</b>")).to_be_visible()
    expect(front.locator("b", has_text="order 0")).to_have_count(0)
    assert problems == []


def test_on_a_phone_the_pile_comes_up_and_escape_gives_the_focus_back(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    task = _task_that_asks(server)
    page = _open(browser, server, problems, width=390, height=780, scheme="dark")
    page.goto(f"{_base(server)}/#/task/{task}")
    pile = page.get_by_role("dialog", name="Proof, next run and limits")
    line = page.get_by_role("button", name="Approve send_report?")
    expect(line).to_be_visible()
    expect(page.get_by_role("button", name="Approve exactly this")).to_have_count(0)
    _check(page, "61-phone-talk-alone")

    for way in ("Escape", "button"):
        line.focus()
        page.keyboard.press("Enter")
        expect(pile).to_be_visible()
        expect(pile.locator(".sheet.front .tab")).to_be_focused()
        expect(pile.get_by_role("button", name="Approve exactly this")).to_be_visible()
        if way == "Escape":
            _check(page, "62-phone-pile")
            page.keyboard.press("Escape")
        else:
            pile.get_by_role("button", name="Back to the talk").click()
        expect(pile).to_be_hidden()
        expect(line).to_be_focused()
    assert problems == []


def test_a_long_chat_stays_usable_and_never_pulls_back_a_person_who_scrolled_away(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems)
    chat = _chat(page, server, 100)
    assert page.locator(".e").count() >= 200
    flow = page.get_by_role("region", name="Conversation")
    jump = page.get_by_role("button", name="Go to the newest")
    gap = "(e) => e.scrollHeight - e.scrollTop - e.clientHeight"
    expect(jump).to_have_count(0)
    assert flow.evaluate(gap) < 48

    # Scrolled away: what arrives does not move the page.
    flow.evaluate("(e) => { e.scrollTop = 200; }")
    expect(jump).to_be_visible()
    with server.home.db.tx() as tx:
        said = {"id": "late", "role": "agent", "text": "One more order came in."}
        events.emit(tx, LOCAL_OWNER, "message", said, chat_id=chat)
    expect(page.get_by_text("One more order came in.")).to_be_attached(timeout=15_000)
    assert flow.evaluate("(e) => e.scrollTop") == 200
    _check(page, "63-long-chat-scrolled-away")
    jump.click()
    expect(jump).to_have_count(0)
    assert flow.evaluate(gap) < 48

    # A frame stays short while the whole chat goes by.
    slowest = flow.evaluate(
        """async (e) => {
          const frame = () => new Promise((done) => requestAnimationFrame(done));
          const times = [];
          for (let i = 0; i <= 60; i++) {
            const from = performance.now();
            e.scrollTop = (e.scrollHeight - e.clientHeight) * (i / 60);
            await frame();
            times.push(performance.now() - from);
          }
          return times.sort((a, b) => a - b)[Math.floor(times.length * 0.9)];
        }"""
    )
    assert slowest < 100, slowest

    # The pile folds the older sheets away, and every one can still be reached.
    sheets = page.locator(".sheet")
    expect(sheets).to_have_count(6)
    older = page.get_by_role("button", name=re.compile(r"^\d+ older$"))
    expect(older).to_have_text("95 older")
    _check(page, "64-long-chat-pile")
    older.click()
    expect(sheets).to_have_count(101)
    sheets.first.locator(".tab").click()
    expect(page.locator(".sheet.front")).to_contain_text("notes.md")
    page.get_by_role("button", name="Fold the older ones away").click()
    expect(sheets).to_have_count(6)
    # And from the line: the oldest point brings its sheet up again.
    page.locator(".e[data-sheet]").nth(1).get_by_role("button").click()
    expect(page.locator(".sheet.front")).to_contain_text("order-0.txt")
    assert problems == []


@pytest.mark.parametrize("size", ["dense", "large"])
@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_both_sizes_and_themes_fit_four_widths_and_can_be_read(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    scheme: str,
    size: str,
) -> None:
    task = _task_that_asks(server)
    tasks.create(
        server.home,
        LOCAL_OWNER,
        "Look over the supplier price list every week and say what changed " + "x" * 60,
        server.folder,
        engine="fake",
        contract=Contract(checks=[PersonCheck()]),
        rule="FREQ=WEEKLY;BYDAY=MO;BYHOUR=8",
        start_at=_later(),
    )
    page = _open(browser, server, problems, scheme=scheme)
    if size == "large":
        page.goto(f"{_base(server)}/#/settings")
        more = page.get_by_role("switch", name="Larger text")
        more.click()
        page.reload()  # the choice is remembered
        expect(more).to_be_checked()
        page.goto(f"{_base(server)}/#/")
    _chat(page, server, 2)
    chat = page.url.split("#")[1]
    pages = {"new": "/", "chat": chat, "task": f"/task/{task}", "schedules": "/schedules"}
    body = "parseFloat(getComputedStyle(document.body).fontSize)"
    assert page.evaluate(body) == (17 if size == "large" else 14.5)
    for width, height in ((390, 780), (1280, 800), (1440, 900), (1920, 1080)):
        page.set_viewport_size({"width": width, "height": height})
        for name, path in pages.items():
            page.goto(f"{_base(server)}/#{path}")
            if name == "new":
                expect(page.get_by_role("heading", name="What should get done?")).to_be_visible()
            elif name == "chat":
                expect(page.locator("h1")).to_have_text("Go through the orders")
                expect(page.get_by_text("Order 1 is checked.")).to_be_visible()
            elif name == "task":
                said = page.get_by_role("region", name="Task activity")
                expect(said.get_by_role("button", name="Approve send_report?")).to_be_visible()
            else:
                expect(page.get_by_role("listitem", name=re.compile("^Look over"))).to_be_visible()
            _check(page, f"65-{name}-{size}-{scheme}-{width}")
    assert problems == []
