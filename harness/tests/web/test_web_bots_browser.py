"""HB13 and HB15 on the bot's page: what a service changed, too many tools, a service that names
no account, and changing where a connection goes."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect

from tests.connect.standin import Standin
from theworker_harness.connect import connections
from theworker_harness.home import LOCAL_OWNER, Home

from .connect_kit import Agent, make_bot, read_tools
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)


@pytest.fixture
def service() -> Iterator[Standin]:
    started = Standin().start()
    yield started
    started.stop()


@pytest.fixture
def server(home: Home, tmp_path: Path) -> Iterator[Running]:
    folder = tmp_path / "report"
    folder.mkdir()
    with _running(home, {"agent": Agent(home)}, folder) as running:
        yield running


def bot_page(server: Running, bot: str) -> str:
    return server.url.split("/#")[0].rstrip("/") + f"/#/bot/{bot}"


def test_HB13_a_changed_tool_is_named_as_changed_and_the_address_and_scopes_can_be_edited(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    bot, connection = make_bot(server.home, LOCAL_OWNER, service, mode="shared")
    read_tools(server.home, LOCAL_OWNER, connection, service)
    page = _open(browser, server, problems)
    page.goto(bot_page(server, bot))
    card = page.get_by_role("article", name="notes")
    service.knobs.changed_tool = True
    card.get_by_role("button", name="Read the tools again").click()
    expect(card.get_by_text("1 changed by the service")).to_be_visible()
    expect(card.get_by_text("Changed by the service", exact=True)).to_have_count(1)
    _check(page, "48-changed-tool-desktop")
    page.set_viewport_size({"width": 390, "height": 780})
    _check(page, "49-changed-tool-phone")
    page.get_by_role("button", name=re.compile("^notes")).click()
    card.get_by_label("Policy for add_note of notes").select_option("off")
    expect(card.get_by_text("Changed by the service", exact=True)).to_have_count(0)

    card.get_by_role("button", name="Change address or permissions").click()
    form = card.get_by_role("form", name="Change notes")
    form.get_by_label("Permissions to ask for").fill("read")
    _check(page, "50-edit-connection-phone")
    form.get_by_role("button", name="Save").click()
    expect(form).to_have_count(0)
    expect(card.get_by_text("The bot's account is not signed in.")).to_be_visible()
    found = connections.get(server.home, LOCAL_OWNER, connection)
    assert found.scopes == ("read",)

    card.get_by_role("button", name="Change address or permissions").click()
    form.get_by_label("Address of the service").fill(f"{service.url}?v=2")
    form.get_by_role("button", name="Check the address").click()
    expect(form.get_by_text("People will sign in at")).to_be_visible()
    form.get_by_role("button", name="Save").click()
    expect(form).to_have_count(0)
    expect(card.get_by_text("No tools known yet.")).to_be_visible()
    assert connections.get(server.home, LOCAL_OWNER, connection).url.endswith("?v=2")
    assert problems == []


def test_HB15_a_service_that_names_no_account_and_more_tools_than_an_engine_gets(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    service.knobs.anonymous = True
    service.knobs.extra_tools = 130
    bot, connection = make_bot(server.home, LOCAL_OWNER, service, mode="shared")
    read_tools(server.home, LOCAL_OWNER, connection, service)
    page = _open(browser, server, problems, width=390, height=780, scheme="dark")
    page.goto(bot_page(server, bot))
    page.get_by_role("button", name=re.compile("^notes")).click()
    card = page.get_by_role("article", name="notes")
    expect(card.get_by_text("The service does not tell which account this is.")).to_be_visible()
    expect(card.get_by_text("7 tools of notes are not given to the bot.")).to_be_visible()
    expect(card.get_by_text("135 tools")).to_be_visible()
    _check(page, "51-no-name-and-too-many-phone-dark")
    page.set_viewport_size({"width": 1360, "height": 860})
    _check(page, "52-no-name-and-too-many-desktop-dark")
    assert problems == []
