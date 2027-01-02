"""Saved work as a person sees it: what waits, what is shown, and the yes."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect

from theworker_harness.core import saved
from theworker_harness.home import Home

from .conftest import FakeEngine
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)
from .test_web_saved import waiting


@pytest.fixture
def server(home: Home, tmp_path: Path) -> Iterator[Running]:
    folder = tmp_path / "shop"
    folder.mkdir()
    (folder / "report.py").write_text("import socket\nprint('from the folder')\n", "utf-8")
    waiting(home, folder, [[sys.executable, "report.py"]])
    with _running(home, {"fake": FakeEngine()}, folder) as running:
        yield running


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_HV25_a_person_reads_the_script_and_lets_it_run(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    scheme: str,
) -> None:
    page = _open(browser, server, problems, scheme=scheme)
    page.get_by_role("link", name="Schedules").click()
    work = page.get_by_role("region", name="Saved work")
    work.get_by_role("button", name="Look at the script").click()
    expect(work.get_by_label("Text of a.py")).to_contain_text("print(1)")
    expect(work.get_by_label("Text of report.py")).to_contain_text("from the folder")
    expect(work).to_contain_text("sha256")
    expect(work).to_contain_text("It uses the network")
    expect(work).to_contain_text("This is a weak check")
    expect(work).to_contain_text("only that the file done.txt exists")
    work.scroll_into_view_if_needed()
    _check(page, f"90-saved-work-{scheme}")
    work.get_by_role("button", name="Let it run").click()
    expect(work.get_by_role("button", name="Stop using it")).to_be_visible()
    assert [e.state for e in saved.listing(server.home)] == ["saved"]
    assert problems == []
