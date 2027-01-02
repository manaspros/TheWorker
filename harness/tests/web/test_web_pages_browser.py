"""The theme a person starts with, the three links at the foot of the list and what is behind them,
what stands under "Needs you", and every other page in both themes on a desk and on a phone."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from theworker_harness.core import approvals, tasks
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.types import Contract, PersonCheck
from theworker_harness.web import auth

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
    with _running(home, {"fake": FakeEngine()}, folder) as running:
        yield running


def _base(server: Running) -> str:
    return server.url.split("/#")[0].rstrip("/")


def _task(server: Running, goal: str) -> str:
    return tasks.create(
        server.home,
        LOCAL_OWNER,
        goal,
        server.folder,
        engine="fake",
        contract=Contract(checks=[PersonCheck()]),
        start_at=datetime.now(UTC) + timedelta(days=1),
    )


BLACK = "rgb(0, 0, 0)"
_PAINT = "getComputedStyle(document.body).backgroundColor"


def test_the_page_starts_black_and_a_choice_is_kept(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    # A computer set to light, and a browser that has kept nothing.
    context = browser.new_context(color_scheme="light", reduced_motion="reduce")
    page = context.new_page()
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(server.url)
    expect(page.get_by_role("main")).to_be_visible()
    assert page.evaluate(_PAINT) == BLACK
    assert page.evaluate("localStorage.getItem('theme.choice')") is None

    # The theme is there before the app is, so nothing flashes white while it loads.
    page.route("**/assets/index-*.js", lambda route: route.abort())
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    assert page.evaluate(_PAINT) == BLACK
    page.unroute("**/assets/index-*.js")

    page.goto(f"{_base(server)}/#/settings")
    page.reload()
    theme = page.get_by_label("Theme")
    expect(theme).to_have_value("dark")
    theme.select_option("light")
    page.route("**/assets/index-*.js", lambda route: route.abort())
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    assert page.evaluate(_PAINT) != BLACK
    page.unroute("**/assets/index-*.js")
    page.reload()
    page.get_by_label("Theme").select_option("system")
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "light"
    page.emulate_media(color_scheme="dark")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    context.close()


@pytest.mark.parametrize(
    ("stored", "painted", "kept"),
    [
        # What the earlier page wrote by itself, on a computer set to light: not a choice.
        ({"theme": "system"}, "dark", None),
        ({"theme": "light"}, "light", "light"),
        ({"theme": "dark"}, "dark", "dark"),
        ({}, "dark", None),
        # A choice made since is never overruled by what was there before.
        ({"theme": "dark", "theme.choice": "system"}, "light", "system"),
        ({"theme": "system", "theme.choice": "light"}, "light", "light"),
    ],
)
def test_only_a_theme_that_somebody_chose_is_taken_over(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    stored: dict[str, str],
    painted: str,
    kept: str | None,
) -> None:
    context = browser.new_context(color_scheme="light", reduced_motion="reduce")
    writes = "".join(f"localStorage.setItem('{k}', '{v}');" for k, v in stored.items())
    # Once only: a later load finds what the page itself left.
    context.add_init_script(f"if (!sessionStorage.getItem('set')) {{ {writes} }}")
    context.add_init_script("sessionStorage.setItem('set', '1')")
    page = context.new_page()
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(server.url)
    expect(page.get_by_role("main")).to_be_visible()
    for _ in range(2):
        expect(page.locator("html")).to_have_attribute("data-theme", painted)
        assert page.evaluate("localStorage.getItem('theme.choice')") == kept
        page.reload()
        expect(page.get_by_role("main")).to_be_visible()
    context.close()
    assert problems == []


@pytest.mark.parametrize("width", [1280, 390])
def test_four_links_lead_to_every_page_and_old_addresses_still_open(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    width: int,
) -> None:
    page = _open(browser, server, problems, width=width)

    def links() -> list[str]:
        if width < 1000:
            page.get_by_role("button", name=re.compile("^Menu")).click()
        found = page.get_by_role("navigation", name="Pages").get_by_role("link")
        expect(found.first).to_be_visible()  # reading the texts does not wait for the page
        return found.all_inner_texts()

    assert links() == ["Search", "Bots", "Schedules", "Skills", "Settings"]
    pages = page.get_by_role("navigation", name="Pages")
    pages.get_by_role("link", name="Settings").click()
    for name in ("Engines", "Skills", "My sign-ins"):
        page.goto(f"{_base(server)}/#/settings")
        page.get_by_role("link", name=f"Open {name}").click()
        expect(page.get_by_role("heading", level=1, name=name)).to_be_visible()
    page.goto(f"{_base(server)}/#/schedules")
    expect(page.get_by_label("Calendar link")).to_have_value(re.compile(r"/calendar/.+\.ics$"))
    old = {
        "calendar": "Calendar",
        "engines": "Engines",
        "skills": "Skills",
        "signins": "My sign-ins",
    }
    for path, name in old.items():
        page.goto(f"{_base(server)}/#/{path}")
        expect(page.get_by_role("heading", level=1, name=name)).to_be_visible()
    assert problems == []


def test_what_needs_the_person_is_under_needs_you_and_the_count_agrees(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    # Asked before the page was opened, of a task that has not run yet.
    first = _task(server, "Send the weekly report")
    approvals.ask(server.home, first, "send_report", {"to": "office@example.com"})
    second = _task(server, "Tidy the price list")
    page = _open(browser, server, problems, width=390, height=780)
    menu_button = page.get_by_role("button", name=re.compile("^Menu"))
    expect(menu_button).to_contain_text("1 needs you")
    menu = page.get_by_role("dialog", name="Tasks, chats and pages")
    menu_button.click()
    needs = menu.locator("[data-group='needs_you']")
    expect(needs.get_by_role("link", name=re.compile("Send the weekly report"))).to_contain_text(
        "Approve"
    )
    expect(needs.get_by_role("heading")).to_have_text("Needs you 1")
    expect(menu.locator("[data-group='waiting']")).to_contain_text("Tidy the price list")
    page.keyboard.press("Escape")

    # Asked while the page is open.
    approvals.ask(server.home, second, "delete_old_prices", {"older_than_days": 90})
    expect(menu_button).to_contain_text("2 need you", timeout=15_000)

    page.goto(f"{_base(server)}/#/task/{first}")
    page.get_by_role("button", name="Approve send_report?").click()
    sheet = page.get_by_role("dialog", name="Proof, next run and limits")
    front = sheet.locator(".sheet.front")
    expect(front.locator(".approval .big")).to_have_text("Approve send_report?")
    for fact in ("The fake agent", "Send the weekly report", "No service account is named"):
        expect(front.locator(".approval .facts")).to_contain_text(fact)
    expect(front.locator(".approval .facts")).to_contain_text("Open until")
    _check(page, "70-approval-phone")
    front.get_by_role("button", name="Approve exactly this").click()
    expect(menu_button).to_contain_text("1 needs you", timeout=15_000)
    assert problems == []


def _tour(page: Page, base: str, pages: list[tuple[str, str, str]], tag: str) -> None:
    for width, height in ((1280, 800), (390, 780)):
        page.set_viewport_size({"width": width, "height": height})
        for name, path, heading in pages:
            page.goto(f"{base}{path}")
            expect(page.get_by_role("heading", name=heading).first).to_be_visible()
            expect(page.get_by_text(re.compile("^(Loading|Connecting|Finishing)"))).to_have_count(0)
            _check(page, f"71-{name}-{tag}-{width}")


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_the_other_pages_fit_and_can_be_read_on_an_empty_harness(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    scheme: str,
) -> None:
    page = _open(browser, server, problems, scheme=scheme)
    base = _base(server)
    pages = [
        ("settings", "/#/settings", "Settings"),
        ("engines", "/#/engines", "Engines"),
        ("skills", "/#/skills", "Skills"),
        ("signins", "/#/signins", "My sign-ins"),
        ("calendar", "/#/calendar", "Calendar"),
        ("schedules", "/#/schedules", "Schedules"),
        ("bots", "/#/bots", "Bots"),
        ("search", "/#/search", "Search"),
    ]
    _tour(page, base, pages, scheme)
    for width, height in ((1280, 800), (390, 780)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{base}/#/")
        page.reload()  # the form of the width before would still be open
        page.get_by_role("button", name="Make it a task").click()
        page.get_by_role("form", name="Make it a task").get_by_label("Goal").fill("Tidy the shop")
        _check(page, f"71-form-{scheme}-{width}")
    assert problems == []
    # Error states: the browser reports the refused request on its console, which is expected.
    for name, path, words in (
        ("no-task", "/#/task/task_missing", "task"),
        ("no-bot", "/#/bot/bot_missing", "bot"),
        ("no-card", "/connect/card_missing", "Nothing to do here"),
        ("no-sign-in", "/oauth/nobody/callback?state=x&code=y", "Not signed in"),
    ):
        page.goto(f"{base}{path}")
        expect(page.get_by_role("main").get_by_text(re.compile(words, re.I)).first).to_be_visible()
        _check(page, f"71-{name}-{scheme}-390")


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_sign_in_and_people_fit_and_can_be_read_on_a_server(
    browser: Browser,  # noqa: F811
    home: Home,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
    scheme: str,
) -> None:
    with _running(home, {"native": FakeEngine("native")}, tmp_path, hosted=True) as running:
        base = _base(running)
        for name in ("adele", "miro"):
            auth.signup(home, auth.create_invite(home), name, f"{name}-password")
        context = browser.new_context(color_scheme="dark" if scheme == "dark" else "light")
        context.add_init_script("localStorage.setItem('theme.choice', 'system')")
        page = context.new_page()
        page.on("pageerror", lambda e: problems.append(str(e)))
        for width, height in ((1280, 800), (390, 780)):
            page.set_viewport_size({"width": width, "height": height})
            page.goto(f"{base}/")
            expect(page.get_by_role("heading", name="Sign in to TheWorker")).to_be_visible()
            _check(page, f"71-login-{scheme}-{width}")
        page.get_by_label("Name").fill("adele")
        page.get_by_label("Password").fill("wrong-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.get_by_role("alert")).to_be_visible()
        _check(page, f"71-login-wrong-{scheme}-390")
        page.get_by_label("Password").fill("adele-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.get_by_role("heading", name="What should get done?")).to_be_visible()
        pages = [
            ("server-settings", "/#/settings", "Settings"),
            ("people", "/#/people", "People"),
        ]
        _tour(page, base, pages, scheme)
        context.close()
    assert problems == []
