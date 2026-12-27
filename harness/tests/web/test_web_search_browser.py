"""HF07 in a real browser: the search page. It says who said it and when, and it says why when it
finds nothing."""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import Browser, Locator, Page, expect

from theworker_harness.core import chat, notes
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.store.db import now

from .connect_kit import Agent
from .test_web_browser import (  # noqa: F401  (fixtures)
    _open,
    _running,
    browser,
    problems,
)
from .test_web_setup_browser import picture

SAID = [
    ("person", "Lunch is at noon."),
    ("person", "The billing port is 4117 from today."),
    ("agent", "Noted, billing listens on <b>4117</b> now."),
]


def _links(page: Page) -> list[Locator]:
    return page.get_by_role("navigation", name="Pages").get_by_role("link").all()


def test_HF07_what_was_said_is_found_on_the_page(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    home = Home.open(tmp_path / "home")
    talk = chat.create_chat(home, LOCAL_OWNER, tmp_path, title="Ports")
    with home.db.tx() as tx:
        for n, (role, text) in enumerate(SAID):
            tx.execute(
                "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,?,?,?)",
                (f"m{n}", talk, role, text, now()),
            )
    with _running(home, {"agent": Agent(home)}, tmp_path) as server:
        page = _open(browser, server, problems, scheme="dark")
        page.get_by_role("link", name="Search", exact=True).click()
        rows = {link["y"] for a in _links(page) if (link := a.bounding_box())}
        assert len(rows) == 1, "the pages stand in one line"
        box, search = page.get_by_label("Words"), page.get_by_role("button", name="Search")
        expect(search).to_be_disabled()
        box.fill("billing port")
        page.keyboard.press("Enter")
        found = page.get_by_role("list", name="What was said").get_by_role("listitem")
        expect(found).to_have_count(2)
        yours = found.filter(has_text="is 4117 from today")
        expect(yours).to_contain_text("You, today")
        expect(found.filter(has_text="An agent, today")).to_contain_text("<b>4117</b>")
        picture(page, "130-search-desktop-dark")

        page.set_viewport_size({"width": 390, "height": 844})
        picture(page, "131-search-phone-dark")
        box.fill("heron")
        search.click()
        expect(page.get_by_text("Nothing was said with these words.")).to_be_visible()
        expect(found).to_have_count(0)

        notes.remember(home, LOCAL_OWNER, tmp_path, "The heron sleeps at noon")
        box.fill("heron noon")
        search.click()
        expect(found.first).to_contain_text("You wrote down, today")

        box.fill("billing port")
        search.click()
        yours.get_by_role("link", name="Ports").click()
        expect(page.get_by_text("Lunch is at noon.")).to_be_visible()
    assert problems == []
