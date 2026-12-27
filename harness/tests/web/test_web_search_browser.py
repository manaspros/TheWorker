"""HF07 in a real browser: the search page. It says who said it and when, and it says why when it
finds nothing."""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import Browser, Locator, Page, expect

from theworker_harness.context.names import Names
from theworker_harness.core import chat, names, notes
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.store.db import now
from theworker_harness.types import ToolContext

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


def test_HF20_names_that_mean_the_same_on_the_page(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    """HF19 too: a hit by a stored name says so."""
    home = Home.open(tmp_path / "home")
    folder = tmp_path / "work"
    folder.mkdir()
    talk = chat.create_chat(home, LOCAL_OWNER, folder, title="Ports")
    with home.db.tx() as tx:
        for n, (role, text) in enumerate(SAID):
            tx.execute(
                "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES (?,?,?,?,?)",
                (f"m{n}", talk, role, text, now()),
            )
    with _running(home, {"agent": Agent(home)}, folder) as server:
        page = _open(browser, server, problems, scheme="dark")
        page.get_by_role("link", name="Search", exact=True).click()
        box, search = page.get_by_label("Words"), page.get_by_role("button", name="Search")
        found = page.get_by_role("list", name="What was said").get_by_role("listitem")
        pairs = page.get_by_role("region", name="Names that mean the same")
        box.fill("invoices")
        search.click()
        expect(page.get_by_text("No text found has “invoices”")).to_be_visible()
        expect(found).to_have_count(0)

        # An agent proposes a pair. It counts after the yes.
        ctx = ToolContext("r", LOCAL_OWNER, folder, "read_only", chat_id=talk)
        Names(home.db).propose(ctx, "invoices", "billing")
        expect(pairs).to_contain_text("an agent proposes")
        told = page.get_by_role("status").filter(has_text="An agent proposes")
        expect(told).to_contain_text("'invoices' is also called 'billing'")
        expect(told).to_contain_text("See the Search page. Folder: ")
        expect(told).to_contain_text(str(folder))
        expect(told).not_to_contain_text("worker names")
        expect(found).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 844})
        picture(page, "132-names-phone-dark")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        pairs.get_by_role("button", name="Yes, invoices is billing").click()
        expect(found.filter(has_text="found as billing")).to_have_count(2)
        page.set_viewport_size({"width": 1280, "height": 900})
        picture(page, "133-names-desktop-dark")
        pairs.get_by_role("button", name="Take back").click()
        expect(found).to_have_count(0)
        expect(pairs).to_contain_text("you said no")
        assert "said no" in Names(home.db).propose(ctx, "billing", "invoices")
        pairs.get_by_role("button", name="Forget the no").click()
        expect(pairs.get_by_role("listitem")).to_have_count(0)

        # The person stores one.
        pairs.get_by_label("One name").fill("invoices")
        pairs.get_by_label("The other name").fill("the")
        pairs.get_by_role("button", name="Store").click()
        expect(pairs.get_by_role("alert")).to_contain_text("no name to search for")
        pairs.get_by_label("The other name").fill("billing")
        pairs.get_by_role("button", name="Store").click()
        expect(pairs.get_by_role("listitem")).to_contain_text("invoices = billing")
        expect(found).to_have_count(2)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        names.add(home, LOCAL_OWNER, elsewhere, "billing", "invoices")
        expect(pairs.get_by_role("listitem")).to_have_count(2)
        here = pairs.get_by_role("listitem").filter(has_text=str(folder))
        here.get_by_role("button", name="Take back").click()
        expect(pairs.get_by_role("status")).to_contain_text(f"still mean the same in {elsewhere}")
    # The browser itself notes the refused name.
    assert [p for p in problems if "409" not in p] == []
