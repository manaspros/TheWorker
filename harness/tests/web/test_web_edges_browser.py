"""The name of a page stands on the same left edge as what is under it, at every width, with the
panel beside it and without."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from theworker_harness.core import tasks
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.types import Contract, PersonCheck

from .conftest import FakeEngine
from .test_web_browser import (  # noqa: F401  (fixtures)
    _open,
    _running,
    browser,
    problems,
)
from .test_web_setup_browser import a_bot, at, paste, pasted_program

# Where the words of the page's name begin, and where what is under it begins. A timeline keeps its
# times and dots to the left of its words, so there the words are compared.
EDGES = """() => {
  const main = document.querySelector('main');
  const words = (e) => e.getBoundingClientRect().left + parseFloat(getComputedStyle(e).paddingLeft);
  const name = main.querySelector('h1:not(.sr-only)');
  const shown = (e) => e && e.getBoundingClientRect().width > 1;
  const under = main.querySelector('.page')
    ? [...main.querySelector('.page').children].filter((e) => !e.contains(name)).find(shown)
    : main.querySelector('.view.listing')
      ? [...main.querySelectorAll('.listing .column > *')].find(shown)
      : [...main.querySelectorAll('.column .e > .b')].find(shown);
  return [words(name), under.getBoundingClientRect().left];
}"""


def _same(page: Page, where: str, wrong: list[str]) -> None:
    expect(page.locator("main h1").first).to_be_visible()
    expect(page.locator("main").get_by_text("Loading", exact=False)).to_have_count(0)
    name, under = page.evaluate(EDGES)
    if abs(name - under) > 1:
        wrong.append(f"{where}: the name begins at {name:.0f}, what is under it at {under:.0f}")


@pytest.mark.parametrize("width", [1360, 1000, 390])
def test_HW01_the_name_of_a_page_is_on_the_left_edge_of_its_content(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
    width: int,
) -> None:
    home = Home.open(tmp_path / "home")
    folder = tmp_path / "garden"
    folder.mkdir()
    task = tasks.create(
        home,
        LOCAL_OWNER,
        "Plan the herb bed",
        folder,
        contract=Contract(checks=[PersonCheck(question="Is it planned?")]),
    )
    empty, full = a_bot(home, "Gardener"), a_bot(home, "Cook")
    wrong: list[str] = []
    # With the scrollbars that a person sees: they move a centred column.
    seen = browser.browser_type.launch(ignore_default_args=["--hide-scrollbars"])
    with _running(home, {"fake": FakeEngine()}, folder) as server:
        page = _open(seen, server, problems, width=width, height=420)

        def see(path: str, where: str) -> None:
            page.goto(at(server, path))
            page.wait_for_function("p => location.hash === '#' + p", arg=path)
            _same(page, where, wrong)

        # Without the panel: nothing to show in it yet.
        for part in ("", "/skills", "/how", "/people"):
            see(f"/bot/{empty}{part}", f"bot{part or '/services'} without a panel")
        see("/schedules", "schedules without a panel")
        see("/signins", "sign-ins")
        for path in ("/bots", "/settings", "/engines", "/skills", "/calendar"):
            see(path, path)
        see(f"/task/{task}", "a task")

        # With the panel.
        page.goto(at(server, f"/bot/{full}"))
        paste(page, pasted_program(tmp_path))
        page.get_by_role("button", name="Add it and read the exact command").click()
        expect(page.get_by_role("region", name="The program")).to_be_visible(timeout=60_000)
        see(f"/bot/{full}", "bot/services with a panel")
        tasks.create(
            home,
            LOCAL_OWNER,
            "Water the herbs",
            folder,
            contract=Contract(checks=[PersonCheck(question="Done?")]),
            rule="FREQ=DAILY;BYHOUR=9",
        )
        see("/schedules", "schedules with a panel")

        page.goto(at(server, "/"))
        page.get_by_label("Message").fill("What grows in shade?")
        page.get_by_label("Message").press("Enter")
        expect(page.locator("main .column .e > .b").first).to_be_visible()
        _same(page, "a chat", wrong)
        seen.close()
    assert not wrong, "\n".join(wrong)
    assert problems == []
