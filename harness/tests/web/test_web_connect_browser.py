"""HB15, page side: the whole pop-up story in a real browser, at desktop and phone width, against
a stand-in service on this computer."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, Response, expect

from tests.connect.standin import Standin
from theworker_harness.connect import connections
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.web import auth

from .connect_kit import Agent, forget_sign_in, make_bot, read_tools
from .test_web_browser import (  # noqa: F401  (fixtures)
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)

SIZES = {"desktop": (1360, 860), "phone": (390, 780)}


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


def a_bot_ready(home: Home, service: Standin, mode: str = "per_person") -> tuple[str, str]:
    bot, connection = make_bot(home, LOCAL_OWNER, service, mode=mode)
    read_tools(home, LOCAL_OWNER, connection, service)
    forget_sign_in(home, LOCAL_OWNER)
    return bot, connection


def say(page: Page, bot: str, text: str) -> None:
    page.get_by_label("Bot").select_option(label=bot)
    page.get_by_label("Message").fill(text)
    page.get_by_role("button", name="Send", exact=True).click()


def choose(dialog: Locator, button: str, account: str) -> None:
    """In the window that opens: press a button on the stand-in service's page."""
    with dialog.page.expect_popup() as opened:
        dialog.get_by_role("button", name=button).click()
    popup = opened.value
    expect(popup.get_by_role("heading", name="Stand-in service")).to_be_visible()
    with popup.expect_event("close"):
        popup.get_by_role("button", name=account).click()


@pytest.mark.parametrize("size", SIZES)
def test_HB15_a_call_asks_for_a_sign_in_and_an_approval_then_finishes_by_itself(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
    size: str,
) -> None:
    a_bot_ready(server.home, service)
    width, height = SIZES[size]
    page = _open(browser, server, problems, width=width, height=height)
    say(page, "Release bot", "Post a note that we ship on Friday.")

    dialog = page.get_by_role("dialog", name="Sign in to notes")
    expect(dialog).to_be_visible(timeout=15_000)
    expect(dialog.get_by_text("Release bot")).to_be_visible()
    expect(dialog.get_by_text("Your own account")).to_be_visible()
    expect(dialog.get_by_label("Exact arguments of add_note")).to_contain_text("Ship it on Friday.")
    expect(dialog.get_by_text("read, write")).to_be_visible()
    _check(page, f"22-sign-in-card-{size}")

    choose(dialog, "Sign in at", "Allow as ada")

    approval = page.get_by_role("dialog", name="Approve add_note on notes")
    expect(approval).to_be_visible(timeout=15_000)
    expect(dialog).to_be_hidden()
    expect(approval.get_by_text("ada@service.example")).to_be_visible()
    expect(page.get_by_text("Signed in to notes as ada@service.example.")).to_be_visible()
    assert service.notes == []
    _check(page, f"23-approve-call-{size}")
    approval.get_by_role("button", name="Approve exactly this").click()

    # Nothing is typed: the chat goes on and says what came of it.
    expect(page.get_by_text("The call ended.")).to_be_visible(timeout=20_000)
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert service.notes == [{"account": "ada", "text": "Ship it on Friday."}]
    _check(page, f"24-call-done-{size}")
    assert problems == []


def test_HB15_blocked_closed_declined_and_a_second_tab(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    a_bot_ready(server.home, service)
    page = _open(browser, server, problems)
    missing: list[str] = []  # any window, the opened ones too
    page.context.on("response", lambda r: missing.append(r.url) if r.status == 404 else None)
    say(page, "Release bot", "Who am I there?")
    dialog = page.get_by_role("dialog", name="Sign in to notes")
    expect(dialog).to_be_visible(timeout=15_000)
    second = page.context.new_page()
    second.goto(page.url)
    expect(second.get_by_role("dialog", name="Sign in to notes")).to_be_visible(timeout=15_000)

    page.evaluate("window.realOpen = window.open; window.open = () => null")
    dialog.get_by_role("button", name="Sign in at").click()
    expect(dialog.get_by_text("Your browser blocked the new window.")).to_be_visible()
    link = dialog.get_by_role("link", name="Open the sign-in in a new tab")
    assert (link.get_attribute("href") or "").startswith("/connect/")
    # A function body: Playwright calls whatever function an expression gives, and a bare
    # assignment gives window.open, which opened a stray window at /null.
    page.evaluate("() => { window.open = window.realOpen }")

    with page.expect_popup() as opened:
        dialog.get_by_role("button", name="Open the sign-in again").click()
    half_way = opened.value
    expect(half_way.get_by_role("heading", name="Stand-in service")).to_be_visible()
    half_way.close()
    expect(dialog.get_by_text("closed before it finished")).to_be_visible(timeout=10_000)
    _check(page, "25-sign-in-closed-half-way")

    with page.expect_popup() as opened:
        dialog.get_by_role("button", name="Open the sign-in again").click()
    refusing = opened.value
    refusing.get_by_role("button", name="Do not allow").click()
    expect(refusing.get_by_role("heading", name="Not signed in")).to_be_visible()
    expect(dialog.get_by_role("alert")).to_contain_text("nothing was stored")
    assert "code=" not in refusing.url
    assert "state=" not in refusing.url
    refusing.close()

    choose(dialog, "Open the sign-in again", "Allow as bea")
    # Both tabs close their card by themselves and show the answer.
    for tab in (page, second):
        expect(tab.get_by_role("dialog")).to_have_count(0, timeout=15_000)
        expect(tab.get_by_text("The call ended.")).to_be_visible(timeout=20_000)
    assert [c["account"] for c in service.calls] == ["bea"]
    assert missing == []
    assert problems == []


def test_HB15_the_link_page_on_a_phone_and_a_card_that_has_ended(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    a_bot_ready(server.home, service)
    page = _open(browser, server, problems, width=390, height=780, scheme="dark")
    say(page, "Release bot", "Who am I there?")
    dialog = page.get_by_role("dialog", name="Sign in to notes")
    expect(dialog).to_be_visible(timeout=15_000)
    dialog.get_by_role("button", name="Not now").click()
    expect(dialog).to_be_hidden()
    page.get_by_role("button", name="Sign in to notes").click()
    inline = page.get_by_role("region", name="Sign in to notes")
    expect(inline).to_be_visible()
    _check(page, "26-card-in-chat-phone-dark")

    base = server.url.split("/#")[0].rstrip("/")
    card = page.evaluate("fetch('/api/cards').then((r) => r.json())")[0]["id"]
    page.goto(f"{base}/connect/{card}")
    expect(page.get_by_role("heading", name="Sign in to notes")).to_be_visible()
    _check(page, "27-connect-page-phone-dark")
    page.get_by_role("button", name="Sign in at").click()
    page.get_by_role("button", name="Allow as ada").click()
    expect(page.get_by_role("heading", name="Signed in to notes")).to_be_visible()
    expect(page.get_by_text("As ada@service.example.")).to_be_visible()

    page.goto(f"{base}/connect/{card}")
    expect(page.get_by_role("heading", name="Nothing to do here")).to_be_visible()
    assert all("404" in p or "409" in p for p in problems), problems


def test_HB15_a_task_waits_for_the_sign_in_and_goes_on_by_itself(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    a_bot_ready(server.home, service)
    page = _open(browser, server, problems, width=390, height=780)
    page.get_by_label("Bot").select_option(label="Release bot")
    page.get_by_label("Message").fill("Say who you are over there")
    page.get_by_role("button", name="Make it a task").click()
    page.get_by_label("Check 1").select_option(label="I decide")
    page.locator(".task-form button[type=submit]").click()

    dialog = page.get_by_role("dialog", name="Sign in to notes")
    expect(dialog).to_be_visible(timeout=15_000)
    dialog.get_by_role("button", name="Not now").click()
    expect(page.get_by_text("Waiting for a sign-in or an approval")).to_be_visible()
    page.get_by_role("button", name="Sign in to notes").click()
    inline = page.get_by_role("region", name="Sign in to notes")
    expect(inline).to_be_visible()
    _check(page, "32-task-waits-phone")

    choose(inline, "Sign in at", "Allow as ada")
    expect(inline).to_be_hidden(timeout=15_000)
    expect(page.get_by_text("The call ended.")).to_be_visible(timeout=20_000)
    assert [c["account"] for c in service.calls] == ["ada"]
    _check(page, "33-task-went-on-phone")
    assert problems == []


def test_HB15_a_bot_and_its_connection_are_set_up_on_the_page(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    page = _open(browser, server, problems)
    page.get_by_role("link", name="Bots").click()
    page.get_by_label("Name").fill("Release bot")
    page.get_by_label("Instructions").fill("Keep the release notes.")
    page.get_by_role("button", name="Create the bot").click()
    expect(page.get_by_role("heading", name="Release bot", exact=True)).to_be_visible()
    parts = page.get_by_role("navigation", name="Parts of this bot")
    parts.get_by_role("link", name="People").click()
    expect(page.get_by_text("there is one person")).to_be_visible()
    parts.get_by_role("link", name="Services").click()

    box = page.get_by_role("textbox", name=re.compile("^Add a service"))
    box.fill(service.url)
    box.press("Enter")
    found = page.get_by_role("region", name=re.compile("a service$"))
    found.get_by_role("button", name="See how people sign in").click()
    expect(found.get_by_text("People will sign in at")).to_be_visible()
    expect(found.get_by_label("The bot's account")).to_be_checked()
    found.get_by_label("Name in this bot's list").fill("notes")
    found.get_by_role("button", name="Add it").click()

    card = page.get_by_role("article", name="notes")
    expect(card.get_by_text("The bot's account is not signed in.")).to_be_visible()
    card.get_by_role("button", name="Sign in", exact=True).click()
    dialog = page.get_by_role("dialog", name="Sign in to notes")
    expect(dialog.get_by_text("Everybody who uses this bot")).to_be_visible()
    choose(dialog, "Sign in at", "Allow as team")
    expect(card.get_by_text("Signed in as team@service.example.")).to_be_visible(timeout=15_000)

    # The tools are there without pressing anything.
    card.get_by_text("5 tools").click()
    expect(card.get_by_text("Says it only reads").first).to_be_visible()
    expect(card.get_by_label("Policy for add_note of notes")).to_have_value("ask")
    expect(card.get_by_label("Policy for whoami of notes")).to_have_value("allow")
    _check(page, "28-bot-page-desktop")

    # The service changes a tool: it is off until an admin has looked.
    service.knobs.changed_tool = True
    card.get_by_role("button", name="Read the tools again").click()
    expect(card.get_by_text("off until you have looked: add_note")).to_be_visible()
    expect(card.get_by_label("Policy for add_note of notes")).to_have_value("off")

    card.get_by_role("radio", name="Each person's own account").click()
    confirm = page.get_by_role("dialog", name="Use each person's own account for notes?")
    expect(
        confirm.get_by_text("The bot's sign-in (team@service.example) is revoked")
    ).to_be_visible()
    expect(
        card.get_by_role("radio", name="The bot's account")
    ).to_be_checked()  # nothing changed yet
    _check(page, "29-change-setting")
    confirm.get_by_role("button", name="Change the setting").click()
    expect(card.get_by_role("radio", name="Each person's own account")).to_be_checked()
    expect(card.get_by_text("You are not signed in.")).to_be_visible()

    page.set_viewport_size({"width": 390, "height": 780})
    _check(page, "30-bot-page-phone")
    page.get_by_role("button", name="Menu").click()
    page.get_by_role("link", name="Settings").click()
    page.get_by_role("link", name="My sign-ins").click()
    expect(page.get_by_role("heading", name="My sign-ins")).to_be_visible()
    _check(page, "31-my-sign-ins-phone")
    assert (
        connections.list_(server.home, LOCAL_OWNER, page_bot(server.home))[0].mode == "per_person"
    )
    assert problems == []


def page_bot(home: Home) -> str:
    return str(home.db.read().execute("SELECT id FROM bots").fetchone()[0])


def test_HB06_no_secret_reaches_the_page_its_storage_its_history_or_the_access_log(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    a_bot_ready(server.home, service)
    page = _open(browser, server, problems)
    answers: list[str] = []

    def keep(response: Response) -> None:
        # Our own server's answers, except the live stream, which never ends.
        if response.url.startswith(base) and "/api/events" not in response.url:
            answers.append(json.dumps(response.all_headers()))
            if response.status < 300:
                answers.append(response.text())

    base = server.url.split("/#")[0].rstrip("/")
    page.context.on("response", keep)
    say(page, "Release bot", "Who am I there?")
    dialog = page.get_by_role("dialog", name="Sign in to notes")
    expect(dialog).to_be_visible(timeout=15_000)
    dialog.get_by_role("button", name="Not now").click()

    # The same tab goes to the service and comes back, so its history can be read afterwards.
    [waiting] = page.evaluate("fetch('/api/cards').then((r) => r.json())")
    page.goto(f"{base}/connect/{waiting['id']}")
    page.get_by_role("button", name="Sign in at").click()
    page.get_by_role("button", name="Allow as ada").click()
    expect(page.get_by_role("heading", name="Signed in to notes")).to_be_visible()

    address = page.evaluate("location.href")
    history = page.evaluate("navigation.entries().map((e) => e.url)")
    assert "/oauth/" in address
    assert history
    for url in [address, *history]:
        assert "code=" not in url, url

    page.goto(f"{base}/")
    page.get_by_role("link", name="Who am I there?").first.click()
    expect(page.get_by_text("The call ended.")).to_be_visible(timeout=20_000)
    streamed = page.evaluate(
        """() => new Promise((done) => {
          const got = [];
          const source = new EventSource('/api/events?after=0');
          source.onmessage = (e) => got.push(e.data);
          setTimeout(() => { source.close(); done(got.join(' ')); }, 1500);
        })"""
    )
    stored = page.evaluate(
        """async () => JSON.stringify([
          { ...localStorage }, { ...sessionStorage }, document.cookie,
          (await indexedDB.databases()).map((d) => d.name), await caches.keys(),
        ])"""
    )
    seen = [page.content(), stored, streamed, *answers, *problems, caplog.text]
    for made in ("client", "code", "at", "rt"):
        assert any(s.startswith(f"standin-{made}-") for s in service.issued), made
    for secret in service.issued:
        assert not any(secret in text for text in seen), secret.rsplit("-", 1)[0]
    assert "notes" in streamed
    assert any("ada@service.example" in text for text in answers)  # the answers were read
    assert not [r for r in caplog.records if r.name == "uvicorn.access"]


def test_HB12_the_servers_admin_disables_an_account_on_the_people_page(
    browser: Browser,  # noqa: F811
    home: Home,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    with _running(home, {"native": Agent(home, "native")}, tmp_path, hosted=True) as running:
        base = running.url.split("/#")[0].rstrip("/")
        for name in ("adele", "miro"):
            auth.signup(home, auth.create_invite(home), name, f"{name}-password")
        page = browser.new_page(viewport={"width": 390, "height": 780})
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.goto(f"{base}/")
        page.get_by_label("Name").fill("adele")
        page.get_by_label("Password").fill("adele-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        page.get_by_role("button", name="Menu").click()
        page.get_by_role("link", name="Settings").click()
        page.get_by_role("link", name="People").click()
        page.get_by_role("button", name="Disable miro").click()
        confirm = page.get_by_role("dialog", name="Disable miro?")
        expect(confirm.get_by_text("cannot undo it")).to_be_visible()
        _check(page, "34-disable-account-phone")
        confirm.get_by_role("button", name="Disable the account").click()
        expect(page.get_by_text("(disabled)")).to_be_visible()
        assert auth.authenticate(home, "miro", "miro-password") is None
        _check(page, "35-people-phone")
        assert problems == []


def test_HB13_a_yes_on_an_old_page_is_not_for_the_account_signed_in_since(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    _, connection = make_bot(server.home, LOCAL_OWNER, service, mode="shared")
    read_tools(server.home, LOCAL_OWNER, connection, service)
    old = _open(browser, server, problems)
    say(old, "Release bot", "Post a note that we ship on Friday.")
    card = old.get_by_role("dialog", name="Approve add_note on notes")
    expect(card.get_by_text("team@service.example")).to_be_visible(timeout=15_000)

    # This tab stops hearing about cards, as one that was left alone or lost its connection.
    cards = re.compile(r"/api/cards(\?.*)?$")
    stale = old.evaluate("fetch('/api/cards').then((r) => r.text())")
    old.route(cards, lambda route: route.fulfill(body=stale, content_type="application/json"))

    other = old.context.new_page()
    other.on("pageerror", lambda e: problems.append(str(e)))
    base = server.url.split("/#")[0].rstrip("/")
    other.goto(f"{base}/#/bots")
    other.get_by_role("dialog").get_by_role("button", name="Not now").click()
    other.get_by_role("link", name="Release bot").click()
    notes = other.get_by_role("article", name="notes")
    notes.get_by_role("button", name="Sign in again").click()
    asking = other.get_by_role("dialog", name="Sign in to notes")
    with other.expect_popup() as opened:
        asking.get_by_role("button", name="Sign in at").click()
    popup = opened.value
    popup.get_by_role("button", name="Allow as ada").click()

    # Another account than before: both names, and nothing changes until it is confirmed.
    expect(popup.get_by_role("heading", name="Use another account for notes?")).to_be_visible()
    expect(popup.get_by_text("team@service.example").first).to_be_visible()
    expect(popup.get_by_text("ada@service.example").first).to_be_visible()
    assert connections.list_(server.home, LOCAL_OWNER, page_bot(server.home))[0].account == (
        "team@service.example"
    )
    _check(popup, "36-another-account")
    with popup.expect_event("close"):
        popup.get_by_role("button", name="Use ada@service.example").click()
    expect(notes.get_by_text("Signed in as ada@service.example.")).to_be_visible(timeout=15_000)

    card.get_by_role("button", name="Approve exactly this").click()
    expect(card.get_by_text("The account for this call is another one now")).to_be_visible()
    assert service.notes == []

    old.unroute(cards)
    expect(card.get_by_text("not team@service.example")).to_be_visible(timeout=10_000)
    expect(card.get_by_role("button", name="Approve exactly this")).to_have_count(0)
    _check(old, "37-account-changed")
    card.get_by_role("button", name="Look at it again").click()
    assert service.notes == []  # the first yes is never repeated by itself
    card.get_by_role("button", name="Approve exactly this").click()
    expect(old.get_by_text("The call ended.")).to_be_visible(timeout=20_000)
    assert service.notes == [{"account": "ada", "text": "Ship it on Friday."}]
    assert all("409" in p for p in problems), problems
