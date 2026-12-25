"""HT05 in a real browser: what is kept while the provider is down, and taking it back."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from theworker_harness.home import Home

from .kept_kit import Provider
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)


@pytest.fixture
def provider() -> Provider:
    return Provider()


@pytest.fixture
def server(home: Home, tmp_path: Path, provider: Provider) -> Iterator[Running]:
    folder = tmp_path / "report"
    folder.mkdir()
    with _running(home, {"fake": provider}, folder) as running:
        yield running


def say(page: Page, text: str) -> None:
    page.get_by_label("Message", exact=True).fill(text)
    page.get_by_role("button", name="Send", exact=True).click()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_HT05_a_kept_message_shows_why_and_can_be_taken_back_and_is_answered_by_itself(
    browser: Browser,  # noqa: F811
    server: Running,
    provider: Provider,
    problems: list[str],  # noqa: F811
    scheme: str,
) -> None:
    width = 1360 if scheme == "light" else 390
    page = _open(browser, server, problems, width=width, height=800, scheme=scheme)
    say(page, "Sort the inbox.")
    box = page.get_by_role("region", name="Kept messages")
    expect(box).to_be_visible(timeout=15_000)
    expect(box).to_contain_text("does not answer at the moment")
    expect(box).to_contain_text("It is tried again today")
    expect(page.get_by_text("Kept, not answered yet")).to_have_count(1)
    # The reason is said once, and the provider's own words are not shown as a failure.
    expect(page.get_by_text("does not answer at the moment")).to_have_count(1)
    expect(page.get_by_text("no route")).to_have_count(0)
    say(page, "Also the outbox.")
    expect(box.get_by_role("heading", name="2 messages are kept")).to_be_visible(timeout=15_000)
    expect(page.get_by_text("does not answer at the moment")).to_have_count(1)
    _check(page, f"47-kept-{scheme}-{width}")

    box.get_by_role("button", name="Withdraw Also the outbox.").click()
    expect(box.get_by_role("heading", name="Your message is kept")).to_be_visible()
    expect(page.locator(".message").get_by_text("Also the outbox.")).to_have_count(0)

    # The provider is back: the harness tries again, and the answer appears by itself.
    provider.why = None
    with server.home.db.tx() as tx:
        tx.execute("DELETE FROM engine_pauses")
    expect(page.get_by_text("The answer to what you wrote.")).to_be_visible(timeout=30_000)
    expect(box).to_have_count(0)
    expect(page.get_by_text("Kept, not answered yet")).to_have_count(0)

    provider.why = "key"
    with server.home.db.tx() as tx:
        tx.execute("DELETE FROM engine_pauses")
    say(page, "One more.")
    expect(box).to_contain_text("refused the key", timeout=15_000)
    box.get_by_role("button", name="Withdraw it").click()
    expect(box).to_have_count(0)
    expect(page.get_by_text("You withdrew what you had written.").first).to_be_visible()
    assert problems == []
