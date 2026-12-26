"""Settings, Models in a real browser: the counts, a suggestion with its yes, and the way back."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect

from theworker_harness.core import choices, models
from theworker_harness.core.choices import Limit
from theworker_harness.home import Home

from .conftest import FakeEngine
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _go_to,
    _open,
    _running,
    browser,
    problems,
)
from .test_web_models import did


@pytest.fixture
def running(home: Home, workspace: Path) -> Iterator[Running]:
    home.config_file.write_text('[engines.claude]\nmodel = "opus"\n', "utf-8")
    # Enough that the suggestion holds: the clockwork takes one back that is out of date.
    models.add(home, "claude", "haiku", models.Price(1, 0.1, 5))
    for passed in (True, True, True, True, True, False):
        did(home, workspace, "claude-opus-5-6", passed, 300_000)
    did(home, workspace, "claude-sonnet-5-6", True, None)
    seen = choices.terms(
        home, "local", "claude", "haiku", "code", workspace, ["claude"], Limit("money", 900_000)
    )
    with home.db.tx() as tx:
        choices.add(tx, home, "local", seen, "suggested", "This is a price and no proof.")
    with _running(home, {"claude": FakeEngine("claude")}, workspace) as server:
        yield server


@pytest.mark.parametrize(("width", "scheme"), [(1360, "dark"), (360, "light")])
def test_HF03_the_page_asks_first_and_leads_back(
    browser: Browser,  # noqa: F811
    running: Running,
    problems: list[str],  # noqa: F811
    width: int,
    scheme: str,
) -> None:
    page = _open(browser, running, problems, width=width, scheme=scheme)
    if width > 1000:
        _go_to(page, page.locator("aside"), "Models")
    else:
        page.goto(page.url.split("#")[0] + "#/models")
    expect(page.get_by_role("heading", level=1, name="Models")).to_be_visible()
    row = page.get_by_role("row", name="claude/claude-opus-5-6")
    expect(row).to_contain_text("5 of 6")
    expect(row).to_contain_text("not enough yet")
    expect(page.get_by_role("row", name="claude/claude-sonnet-5-6")).to_contain_text("unknown")
    # Every column fits, on a phone too.
    counts = page.get_by_role("region", name="What each model did here").last
    assert counts.evaluate("e => e.scrollWidth - e.clientWidth") <= 0
    trial = page.get_by_role("region", name="claude/haiku could try first")
    expect(trial).to_contain_text("This is a price and no proof.")
    expect(trial).to_contain_text("It can read this whole folder.")
    _check(page, f"60-models-suggested-{scheme}")
    trial.get_by_role("button", name="Yes, let it try first").click()
    begun = page.get_by_role("region", name="claude/haiku tries first")
    expect(begun).to_contain_text("not enough yet")
    _check(page, f"61-models-running-{scheme}")
    begun.get_by_role("button", name="Go back to claude/opus").click()
    expect(
        page.get_by_role("region", name="claude/haiku does not try first any more")
    ).to_contain_text("You stopped it.")
    assert problems == []
