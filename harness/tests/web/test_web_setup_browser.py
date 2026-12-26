"""Setting up a bot on its page: one box to add a service, programs, tests, skills and the bot as a
file (docs/BOT-SETUP.md). Everything in here is invented, and no test reaches another computer."""

from __future__ import annotations

import asyncio
import io
import json
import re
import shutil
import sys
import threading
import zipfile
from collections.abc import Coroutine, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, FilePayload, Locator, Page, expect

from tests.connect.standin import Standin
from tests.connect.test_bring import NOTES, Stand, entry
from tests.connect.test_missing import Computer
from tests.connect.test_packages import Registry
from theworker_harness.codemode import switch, where
from theworker_harness.connect import adding, bots, commands, connections, registry, rows, tools
from theworker_harness.connect.model import Refused
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.types import RunRequest, ToolContext
from theworker_harness.web import auth

from .connect_kit import Agent, make_bot, read_tools
from .test_web_browser import (  # noqa: F401  (fixtures)
    HARNESS,
    Running,
    _check,
    _open,
    _running,
    browser,
    problems,
)

KEY = "zq81Xk2pLm9vTr4wYs7uBn3cHd6f"  # invented
PROGRAM = Path(__file__).parents[1] / "connect" / "program.py"
SKILL = "---\nname: tidy-notes\ndescription: Keeps notes tidy.\n---\nBe short.\n"


@pytest.fixture(autouse=True)
def nobodys_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The settings of the person who runs the tests are never read."""
    folder = tmp_path / "invented user"
    folder.mkdir()
    monkeypatch.setenv("WORKER_SETTINGS_FROM", str(folder))

    async def no_network(of: Home) -> int:
        return 0

    monkeypatch.setattr(registry, "refresh", no_network)
    return folder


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


def a_bot(home: Home, name: str = "Helper") -> str:
    return bots.create(home, LOCAL_OWNER, name)


def beside(work: Coroutine[Any, Any, object]) -> None:
    """Runs it while the browser's own loop goes on."""
    with ThreadPoolExecutor(1) as other:
        other.submit(asyncio.run, work).result(30)


def at(server: Running, path: str) -> str:
    return server.url.split("/#")[0].rstrip("/") + f"/#{path}"


def pasted_program(tmp_path: Path) -> str:
    folder = tmp_path / "their program"
    folder.mkdir(exist_ok=True)
    script = shutil.copy(PROGRAM, folder / "notes.py")
    entry_ = {"command": sys.executable, "args": [str(script)], "env": {"NOTES_KEY": KEY}}
    return json.dumps({"mcpServers": {"files": entry_}})


def paste(page: Page, text: str) -> None:
    box = page.get_by_role("textbox", name=re.compile("^Add a service"))
    box.fill(text)
    box.press("Enter")


def picture(page: Page, name: str) -> None:
    """As `_check`, with the folders of this computer's Python and checkout written as made up."""
    hide = [str(Path(sys.executable).parent), str(HARNESS.parent)]
    page.evaluate(
        """(folders) => {
          const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
          while (walk.nextNode()) {
            const node = walk.currentNode;
            let text = node.nodeValue;
            for (const f of folders)
              for (const written of [f, JSON.stringify(f).slice(1, -1)])
                text = text.split(written).join('C:\\\\tools');
            if (text !== node.nodeValue) node.nodeValue = text;
          }
        }""",
        hide,
    )
    _check(page, name)


def a_file(name: str, kind: str, data: bytes) -> FilePayload:
    return {"name": name, "mimeType": kind, "buffer": data}


def row(page: Page, words: str) -> Locator:
    """A line in the list of the middle of the page."""
    return page.locator("button.item").filter(has_text=re.compile(words))


def sheet(page: Page, name: str) -> Locator:
    return page.get_by_role("article", name=name)


def test_HU01_HU03_HU06_a_program_is_read_approved_tested_and_tried(
    browser: Browser,  # noqa: F811
    server: Running,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    page = _open(browser, server, problems, scheme="dark")
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, pasted_program(tmp_path))
    found = page.get_by_role("region", name="files: a program")
    expect(found.get_by_label("Command of files")).to_contain_text("notes.py")
    expect(page.get_by_text("No service yet.")).to_be_visible()  # reading adds nothing
    assert connections.list_(server.home, LOCAL_OWNER, bot) == []
    keep = found.get_by_label("Keep the value of NOTES_KEY")
    expect(keep).not_to_be_checked()  # a value is kept only with a yes
    keep.check()
    found.get_by_role("button", name="Add it and read the exact command").click()

    card = sheet(page, "files")
    program = card.get_by_role("region", name="The program")
    expect(program.get_by_text("It can do everything you can do here")).to_be_visible()
    expect(program.get_by_label("Exact command")).to_contain_text("notes.py")
    expect(program.get_by_text("NOTES_KEY has a value. It is not shown again.")).to_be_visible()
    expect(row(page, "^files.*Look at it")).to_be_visible()
    assert KEY not in page.content()
    picture(page, "90-program-asks-first-desktop-dark")

    # The command becomes another one while it is on the screen: the old yes is refused.
    (link,) = connections.list_(server.home, LOCAL_OWNER, bot)
    seen = commands.view(server.home, LOCAL_OWNER, link.id)
    server_side = [*seen.argv, "--all"]
    beside(commands.change(server.home, LOCAL_OWNER, link.id, words=server_side))
    program.get_by_role("button", name="Approve exactly this command").click()
    expect(program.get_by_text("The command changed while you were reading.")).to_be_visible()
    expect(program.get_by_role("button", name="Approve exactly this command")).to_have_count(0)
    assert not commands.view(server.home, LOCAL_OWNER, link.id).approved
    program.get_by_role("button", name="Look at the new command").click()
    expect(program.get_by_label("Exact command")).to_contain_text("--all")
    program.get_by_role("button", name="Approve exactly this command").press("Space")
    expect(program.get_by_text("Approved")).to_be_visible()
    # A yes is told, so that one that nobody gave does not stay unseen.
    told = page.locator(".told .one").filter(has_text="approved a program for Helper: files.")
    expect(told).to_be_visible()
    page.get_by_role("button", name="I have seen this").click()
    expect(told).to_have_count(0)
    plain = program.get_by_label("NOTES_KEY is no secret")
    expect(plain).not_to_be_checked()
    plain.click()  # ticked once the server has it
    expect(plain).to_be_checked()
    assert commands.view(server.home, LOCAL_OWNER, link.id).plain == ("NOTES_KEY",)
    plain.click()
    expect(plain).not_to_be_checked()

    card.get_by_role("button", name="Test it").click()
    testing = card.get_by_role("region", name="Testing")
    expect(testing.get_by_text("It works")).to_be_visible(timeout=20_000)
    tool = testing.get_by_role("form", name="Try a tool")
    expect(tool.get_by_role("option")).not_to_contain_text(["write"])  # only reading ones
    tool.get_by_label("Try one thing it can read").select_option("count")
    tool.get_by_role("button", name="Try it").click()
    expect(testing.get_by_text("count worked")).to_be_visible(timeout=20_000)
    expect(testing.get_by_label("What count answered")).to_contain_text("1 in ")
    picture(page, "91-program-tested-desktop-dark")

    # A value taken away: the test fails, and says what to do.
    program.get_by_role("button", name="Take NOTES_KEY away").click()
    expect(program.get_by_text("NOTES_KEY has no value yet.")).to_be_visible()
    card.get_by_role("button", name="Test it").click()
    expect(testing.get_by_text("Test failed").first).to_be_visible(timeout=20_000)
    expect(testing.get_by_text("needs a value for NOTES_KEY").first).to_be_visible()
    program.get_by_label("New value of NOTES_KEY").fill(KEY)
    program.get_by_role("button", name="Save NOTES_KEY").click()
    expect(program.get_by_text("NOTES_KEY has a value.")).to_be_visible()
    assert KEY not in page.content()

    # A change made on the page waits for its own yes.
    program.get_by_role("button", name="Change the command").click()
    change = program.get_by_role("form", name="Change the command")
    words = change.get_by_label("The command, one part on each line")
    words.fill(words.input_value().replace("--all", "--some"))
    change.get_by_role("button", name="Use this command").click()
    expect(program.get_by_text("It was approved before and is another one now.")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 780})
    row(page, "^files").click()
    expect(program.get_by_label("Exact command")).to_contain_text("--some")
    picture(page, "92-program-changed-phone-dark")
    assert [p for p in problems if "409" not in p] == []


def test_HU03_a_value_typed_before_the_yes_does_not_look_like_another_command(
    browser: Browser,  # noqa: F811
    server: Running,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    folder = tmp_path / "theirs"
    folder.mkdir()
    script = shutil.copy(PROGRAM, folder / "notes.py")
    # A variable that decides what is run is part of what is approved.
    entry_ = {"command": sys.executable, "args": [str(script)], "env": {"PYTHONPATH": ""}}
    bot = a_bot(server.home)
    page = _open(browser, server, problems)
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, json.dumps({"mcpServers": {"files": entry_}}))
    page.get_by_role("button", name="Add it and read the exact command").click()
    program = page.get_by_role("region", name="The program")
    expect(program.get_by_label("Exact command")).to_contain_text("notes.py")
    (link,) = connections.list_(server.home, LOCAL_OWNER, bot)
    before = commands.view(server.home, LOCAL_OWNER, link.id).digest
    program.get_by_label("New value of PYTHONPATH").fill("invented-folder")
    program.get_by_role("button", name="Save PYTHONPATH").click()
    expect(program.get_by_text("PYTHONPATH has a value.")).to_be_visible()
    expect(program.get_by_text("It is: invented-folder")).to_be_visible()
    assert commands.view(server.home, LOCAL_OWNER, link.id).digest != before
    program.get_by_role("button", name="Approve exactly this command").click()
    expect(program.get_by_text("Approved")).to_be_visible()
    expect(program.get_by_text("changed while you were reading")).to_have_count(0)
    assert problems == []


def approve_elsewhere(home: Home, bot: str, tmp_path: Path, name: str) -> None:
    """A yes that was given without this page, such as at the command line."""
    text = pasted_program(tmp_path)
    (found,) = adding.read(home, text).candidates
    made: list[str] = []

    async def add() -> None:
        added = await adding.add(home, LOCAL_OWNER, bot, "text", text, found.mark, name=name)
        made.append(added.connection_id)

    beside(add())
    digest = commands.view(home, LOCAL_OWNER, made[0]).digest
    commands.approve(home, LOCAL_OWNER, made[0], digest)


def test_HU03_a_yes_given_before_the_page_was_opened_is_shown_until_it_is_seen(
    browser: Browser,  # noqa: F811
    server: Running,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    approve_elsewhere(server.home, bot, tmp_path, "orders")
    page = _open(browser, server, problems, width=390, height=780, scheme="dark")
    told = page.locator(".told .one")
    expect(told).to_contain_text("approved a program for Helper: orders.")
    picture(page, "107-program-approved-while-closed-phone-dark")
    page.get_by_role("button", name="I have seen this").click()
    expect(told).to_have_count(0)
    page.reload()
    expect(page.get_by_role("main")).to_be_visible()
    expect(told).to_have_count(0)

    approve_elsewhere(server.home, bot, tmp_path, "stock")
    expect(told).to_have_count(1)
    expect(told).to_contain_text("approved a program for Helper: stock.")
    page.reload()
    expect(told).to_have_count(1)  # from the list and live, one and the same
    assert problems == []


@pytest.mark.skipif(shutil.which("npx") is None, reason="needs npx on PATH to name it")
def test_HU03_a_program_with_no_fixed_version_needs_its_own_yes(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    page = _open(browser, server, problems)
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, "npx -y github:invented/orders-tool")
    found = page.get_by_role("region", name=re.compile("a program$"))
    found.get_by_role("button", name="Add it and read the exact command").click()
    program = page.get_by_role("region", name="The program")
    approve = program.get_by_role("button", name="Approve exactly this command")
    expect(approve).to_be_disabled()
    program.get_by_label("Yes also to a program that can be another one tomorrow").check()
    picture(page, "93-program-without-version-desktop")
    approve.click()
    expect(program.get_by_text("Approved")).to_be_visible()
    assert problems == []


def test_HU01_HU06_a_key_in_an_address_is_asked_for_and_a_failed_test_says_why(
    browser: Browser,  # noqa: F811
    server: Running,
    service: Standin,
    problems: list[str],  # noqa: F811
) -> None:
    service.knobs.key, service.knobs.key_query = KEY, "api_key"
    bot = a_bot(server.home)
    page = _open(browser, server, problems, width=390, height=780)
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, f"{service.url}?api_key={KEY}")
    found = page.get_by_role("region", name=re.compile("a service$"))
    expect(found.get_by_text("{key}")).to_be_visible()
    found.get_by_label("Name in this bot's list").fill("notes")
    picture(page, "94-service-found-phone")
    found.get_by_role("button", name="Add it").click()
    dialog = page.get_by_role("dialog", name="Give a key for notes")
    dialog.get_by_label("Key from notes").fill(KEY)
    dialog.get_by_role("button", name="Save the key").click()
    expect(dialog).to_have_count(0)
    assert KEY not in page.content()

    # With the key kept from the pasted text, it is tested at once. This one does not answer.
    paste(page, f"http://127.0.0.1:9/mcp?api_key={KEY}")
    found = page.get_by_role("region", name=re.compile("a service$"))
    found.get_by_label("Name in this bot's list").fill("gone")
    found.get_by_label("Keep the value of api_key").check()
    found.get_by_role("button", name="Add it").click()
    testing = sheet(page, "gone").get_by_role("region", name="Testing")
    expect(testing.get_by_text("Test failed")).to_be_visible(timeout=30_000)
    expect(testing.get_by_text("There is no connection to 127.0.0.1:9.")).to_be_visible()
    picture(page, "95-failed-test-phone")
    assert KEY not in page.content()
    assert problems == []


def test_HU02_other_programs_are_read_only_after_the_button(
    browser: Browser,  # noqa: F811
    server: Running,
    nobodys_settings: Path,
    problems: list[str],  # noqa: F811
) -> None:
    text = json.dumps(
        {"mcpServers": {"tickets": {"url": "https://tickets.example/mcp"}}},
    )
    (nobodys_settings / ".claude.json").write_text(text, "utf-8")
    bot = a_bot(server.home)
    page = _open(browser, server, problems, scheme="dark")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))
    page.goto(at(server, f"/bot/{bot}"))
    button = page.get_by_role("button", name="Bring in from Claude Code and other programs")
    expect(button).to_be_visible()
    assert not [u for u in asked if "/api/services" in u]
    button.click()
    claude = page.get_by_role("region", name="From Claude Code")
    expect(claude.get_by_text("tickets.example", exact=True)).to_be_visible()
    expect(page.get_by_text("Not on this computer:")).to_be_visible()
    picture(page, "96-bring-in-desktop-dark")
    assert connections.list_(server.home, LOCAL_OWNER, bot) == []
    assert (nobodys_settings / ".claude.json").read_text("utf-8") == text
    assert problems == []


async def seed(home: Home, *entries: dict[str, object]) -> None:
    await real_refresh(home, transport=Stand(*entries).way)


real_refresh = registry.refresh


def test_HU01_a_name_is_searched_and_what_the_list_says_is_only_text(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
) -> None:
    trap = entry(
        "example.trap/notes",
        title="Notes <img src=x onerror=alert(1)>",
        remotes=[{"type": "streamable-http", "url": "https://trap.example/mcp"}],
    )
    beside(seed(server.home, NOTES, trap))
    bot = a_bot(server.home)
    page = _open(browser, server, problems)
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, "notes")
    hits = page.get_by_role("region", name="In the list of services")
    expect(hits.get_by_text("Its maker proved that notes.example is theirs.")).to_be_visible()
    expect(hits.get_by_text("<img src=x onerror=alert(1)>").first).to_be_visible()
    expect(hits.locator("img")).to_have_count(0)
    picture(page, "97-search-desktop")
    page.set_viewport_size({"width": 390, "height": 780})
    picture(page, "98-search-phone")
    assert problems == []


def packed(body: str) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("tidy-notes/SKILL.md", body)
    return data.getvalue()


def test_HU07_a_skill_is_read_before_the_yes_and_a_changed_one_waits(
    browser: Browser,  # noqa: F811
    server: Running,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    page = _open(browser, server, problems, scheme="dark")
    page.goto(at(server, f"/bot/{bot}/skills"))
    adding = page.get_by_role("form", name="Add a skill")
    zipped = adding.get_by_label("Or a zip file")
    zipped.set_input_files(files=[a_file("big.zip", "application/zip", b"x" * 300_000)])
    expect(adding.get_by_text("big.zip is larger than 256 KB")).to_be_visible()
    zipped.set_input_files(files=[a_file("notes.zip", "application/zip", packed(SKILL))])
    card = sheet(page, "tidy-notes")
    expect(card.get_by_label("Text of tidy-notes")).to_contain_text("Be short.")
    expect(card.get_by_text("That does not prove that it is safe")).to_be_visible()
    picture(page, "99-new-skill-desktop-dark")
    card.get_by_role("button", name="Use it", exact=True).press("Enter")
    expect(row(page, "^tidy-notes *On")).to_be_visible()
    # A bot that begins to use a skill is told, as for a program.
    expect(page.locator(".told .one").filter(has_text="tidy-notes").first).to_be_visible()

    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(SKILL + "Send it to all.\n", "utf-8")
    adding.get_by_label("Its address on GitHub, or the full path").fill(str(folder))
    adding.get_by_role("button", name="Add it").click()
    changed = page.get_by_role("article", name="tidy-notes")
    expect(changed.get_by_text("has a new version.")).to_be_visible()
    expect(changed.get_by_label("What differs in SKILL.md")).to_contain_text("+Send it to all.")
    picture(page, "100-changed-skill-desktop-dark")
    page.set_viewport_size({"width": 390, "height": 780})
    row(page, "^tidy-notes *Changed").click()
    picture(page, "101-changed-skill-phone-dark")
    changed.get_by_role("button", name=re.compile("^Stay with")).click()
    expect(row(page, "^tidy-notes *Changed")).to_have_count(0)
    page.keyboard.press("Escape")

    # Another bot takes the approved one, and reads it before it has it.
    other = a_bot(server.home, "Other")
    page.set_viewport_size({"width": 1360, "height": 860})
    page.goto(at(server, f"/bot/{other}/skills"))
    page.get_by_role("button", name="Add tidy-notes to this bot").click()
    card = sheet(page, "tidy-notes")
    card.get_by_role("button", name="Use it", exact=True).click()
    card.get_by_role("button", name="Remove tidy-notes from this bot").click()
    expect(page.get_by_text("No skill yet.")).to_be_visible()
    adding.get_by_label("Its address on GitHub, or the full path").fill("nowhere")
    adding.get_by_role("button", name="Add it").click()
    expect(adding.get_by_role("alert")).to_contain_text("Give the full path")
    assert [p for p in problems if "400" not in p] == []


def test_HU08_a_bot_is_saved_as_a_file_and_opened(
    browser: Browser,  # noqa: F811
    server: Running,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    page = _open(browser, server, problems, width=390, height=780)
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, pasted_program(tmp_path))
    page.get_by_role("button", name="Add it and read the exact command").click()
    expect(page.get_by_role("region", name="The program")).to_be_visible()
    page.keyboard.press("Escape")
    page.goto(at(server, f"/bot/{bot}/how"))
    save = page.get_by_role("region", name="Save as a file")
    save.get_by_role("button", name="Make the file").click()
    with page.expect_download() as got:
        save.get_by_role("link", name="Download helper.bot.json").click()
    saved = Path(got.value.path()).read_text("utf-8")
    assert KEY not in saved

    page.goto(at(server, "/bots"))
    opening = page.get_by_role("region", name="Open a bot from a file")
    chosen = opening.get_by_label("A file that was saved from a bot")
    chosen.set_input_files(files=[a_file("x.json", "application/json", b"x")])
    expect(opening.get_by_role("alert")).to_contain_text("no JSON")
    chosen.set_input_files(files=[a_file("big.json", "application/json", b" " * 300_000)])
    expect(opening.get_by_text("worker bots open big.json")).to_be_visible()
    chosen.set_input_files(files=[a_file("b.json", "application/json", saved.encode())])
    expect(opening.get_by_text("was made. It is off.")).to_be_visible()
    expect(opening.get_by_text("Switch the bot on.")).to_be_visible()
    picture(page, "102-bot-from-a-file-phone")
    opening.get_by_role("link", name=re.compile("^Go to Helper")).click()
    row(page, "^files").click()
    program = page.get_by_role("region", name="The program")
    program.get_by_role("button", name="Get it ready on this computer").click()
    expect(program.get_by_role("button", name="Approve exactly this command")).to_be_visible()
    assert [p for p in problems if "409" not in p] == []


def test_HU05_HU07_a_server_offers_no_programs_and_says_why(
    browser: Browser,  # noqa: F811
    home: Home,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    with _running(home, {"native": Agent(home, "native")}, tmp_path, hosted=True) as running:
        base = running.url.split("/#")[0].rstrip("/")
        auth.signup(home, auth.create_invite(home), "adele", "adele-password")
        bot = bots.create(home, home.owner, "Helper")
        person = auth.person_named(home, "adele")
        assert person is not None
        bots.add_member(home, home.owner, bot, person, "admin")
        page = browser.new_page(viewport={"width": 390, "height": 780})
        page.on("pageerror", lambda e: problems.append(str(e)))
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url))
        page.goto(f"{base}/#/bot/{bot}")
        page.get_by_label("Name").fill("adele")
        page.get_by_label("Password").fill("adele-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        page.goto(f"{base}/#/bot/{bot}")
        expect(page.get_by_text("Programs are not possible on a server.")).to_be_visible()
        expect(page.get_by_text("A server does not read the settings")).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("^Bring in"))).to_have_count(0)
        paste(page, "npx -y @invented/orders")
        found = page.get_by_role("region", name=re.compile("a program$"))
        expect(found.get_by_text("Programs are not possible on a server.")).to_be_visible()
        expect(found.get_by_role("button")).to_have_count(0)
        _check(page, "103-server-no-programs-phone")
        assert not [u for u in asked if "/api/services/others" in u]
        page.goto(f"{base}/#/bot/{bot}/how")
        mode = page.get_by_role("region", name="Code mode")
        expect(mode.get_by_text("Code mode does not run on a hosted server")).to_be_visible()
        expect(mode.get_by_role("switch")).to_have_count(0)
        page.goto(f"{base}/#/bot/{bot}/skills")
        expect(page.get_by_text("Only the server's operator can add a new skill.")).to_be_visible()
        expect(page.get_by_role("form", name="Add a skill")).to_have_count(0)
        assert problems == []


class Programmer(Agent):
    """An engine that hands one program to `run_code`, the first time it is asked."""

    PROGRAM = "me = notes__whoami()\nnotes__add_note(text='<b>first</b> of ' + me)\nprint('end')"

    async def _call(self, request: RunRequest) -> str:
        specs = {s.name: s for s in tools.for_run(self.home, request.run_id)}
        row = (
            self.home.db.read()
            .execute(
                "SELECT r.task_id, r.chat_id, h.owner FROM runs r JOIN chats h ON h.id = r.chat_id"
                " WHERE r.id = ?",
                (request.run_id,),
            )
            .fetchone()
        )
        context = ToolContext(
            request.run_id,
            row["owner"],
            Path(request.cwd),
            request.access,
            task_id=row["task_id"],
            chat_id=row["chat_id"],
        )
        return await asyncio.to_thread(specs["run_code"].handler, context, {"code": self.PROGRAM})


def test_HM04_the_switch_and_the_card_of_a_call_from_a_program(
    browser: Browser,  # noqa: F811
    home: Home,
    service: Standin,
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    bot, connection = make_bot(home, LOCAL_OWNER, service, mode="shared")
    read_tools(home, LOCAL_OWNER, connection, service)
    folder = tmp_path / "report"
    folder.mkdir()
    with _running(home, {"agent": Programmer(home)}, folder) as running:
        page = _open(browser, running, problems, width=390, height=780, scheme="dark")
        page.goto(at(running, f"/bot/{bot}/how"))
        mode = page.get_by_role("region", name="Code mode")
        switch_ = mode.get_by_role("switch", name="Use code mode for this bot")
        expect(switch_).not_to_be_checked()
        switch_.press("Space")
        expect(switch_).to_be_checked(timeout=30_000)
        picture(page, "104-code-mode-phone-dark")
        page.goto(at(running, "/"))
        page.get_by_label("Bot").select_option(bot)
        page.get_by_label("Message").fill("Write the note.")
        page.get_by_role("button", name="Send", exact=True).click()
        card = page.get_by_role("dialog", name="Approve add_note on notes")
        expect(card).to_be_visible(timeout=30_000)
        expect(card.get_by_label("Exact arguments of add_note")).to_contain_text("<b>first</b>")
        expect(
            card.get_by_text("Your yes is for this one call, not for the program.")
        ).to_be_visible()
        shown = card.get_by_label("The program that makes this call")
        expect(shown).to_contain_text("It is call number 2 of the program.")
        expect(shown).to_contain_text("print('end')")
        expect(card.locator("b", has_text="first")).to_have_count(0)  # text, never markup
        picture(page, "105-card-of-a-program-phone-dark")
        page.set_viewport_size({"width": 1360, "height": 860})
        picture(page, "106-card-of-a-program-desktop-dark")
        assert problems == []


def test_HM09_where_code_mode_cannot_run_there_is_the_reason_and_no_switch(
    browser: Browser,  # noqa: F811
    server: Running,
    problems: list[str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    missing = "Code mode cannot run here: the program `monty` is not installed next to Python."
    bot = a_bot(server.home)
    page = _open(browser, server, problems)
    mode = page.get_by_role("region", name="Code mode")
    with monkeypatch.context() as here:
        here.setattr(where, "unusable", lambda: missing)
        page.goto(at(server, f"/bot/{bot}/how"))
        expect(mode.get_by_text(missing)).to_be_visible()
        expect(mode.get_by_role("switch")).to_have_count(0)
        assert problems == []

    # All looks well until it is tried.
    failed = "Code mode cannot run here: a wrong answer"

    def self_test(home: Home) -> None:
        raise Refused(failed)

    monkeypatch.setattr(switch, "self_test", self_test)
    page.reload()
    mode.get_by_role("switch").click()
    expect(mode.get_by_text(failed)).to_be_visible()
    expect(mode.get_by_role("switch")).to_have_count(0)
    assert [p for p in problems if "409" not in p] == []


class _Slow(Registry):
    """Holds the archive of the package back, or does not have it."""

    def __init__(self) -> None:
        super().__init__()
        self.hold = threading.Event()
        self.lost = False

    def answer(self, path: str) -> bytes | None:
        if path.endswith(".tgz"):
            self.hold.wait(30)
            if self.lost:
                return None
        return super().answer(path)


@pytest.fixture
def slow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Slow]:
    if shutil.which("npm") is None:
        pytest.skip("needs npm")
    made = _Slow()
    made.publish("1.4.2", tmp_path / "ran")
    monkeypatch.setenv("npm_config_registry", made.url)
    monkeypatch.setenv("npm_config_cache", str(tmp_path / "npm-cache"))
    monkeypatch.setenv("npm_config_userconfig", str(tmp_path / "no-npmrc"))
    yield made
    made.hold.set()
    made.server.shutdown()


def test_HU03_a_package_is_fetched_only_after_the_yes(
    browser: Browser,  # noqa: F811
    server: Running,
    slow: _Slow,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    page = _open(browser, server, problems, scheme="dark")
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, "npx -y tiny-notes@latest")
    page.get_by_role("button", name="Add it and read the exact command").click()
    program = page.get_by_role("region", name="The program")
    command = program.get_by_label("Exact command")
    expect(command).to_have_text("npx -y tiny-notes@1.4.2", timeout=60_000)
    expect(program.get_by_text("Registry checksum")).to_be_visible()
    expect(program.get_by_text("sha512-")).to_be_visible()
    assert not [path for path in slow.asked if path.endswith(".tgz")]  # nothing of it yet
    picture(page, "108-package-before-the-yes-desktop-dark")

    slow.lost = True
    program.get_by_role("button", name="Approve exactly this command").click()
    fetching = program.get_by_text("Fetching the package. This can take some minutes.")
    expect(fetching).to_be_visible()
    slow.hold.set()
    again = program.get_by_role("button", name="Try again")
    expect(again).to_be_visible(timeout=60_000)
    expect(fetching).to_have_count(0)
    expect(program.get_by_role("alert")).not_to_be_empty()
    picture(page, "109-package-not-fetched-desktop-dark")
    tried = len(slow.asked)
    again.click()  # it still is not there: said again, and offered again
    expect(again).to_be_visible(timeout=60_000)
    expect(again).to_be_enabled()
    assert len(slow.asked) > tried

    # Opened again on a phone: it still says that nothing is there, and offers to fetch it.
    page.set_viewport_size({"width": 390, "height": 780})
    row(page, "^tiny-notes").click()
    expect(program.get_by_text("The package is not on this computer yet.")).to_be_visible()
    slow.lost = False
    later = program.get_by_role("button", name="Fetch it now")
    later.click()
    installed = program.get_by_text(re.compile(r"packages? (was|were) installed$"))
    expect(installed).to_be_visible(timeout=60_000)
    expect(later).to_have_count(0)
    expect(command).to_have_text("npx -y tiny-notes@1.4.2")
    picture(page, "116-package-fetched-phone-dark")
    assert [p for p in problems if "409" not in p] == []


class _Advised(Registry):
    """Its makers advise against the version."""

    def answer(self, path: str) -> bytes | None:
        found = super().answer(path)
        if found is None or path.endswith(".tgz"):
            return found
        about = json.loads(found)
        for version in about["versions"].values():
            version["deprecated"] = "Use tidy-notes instead."
        return json.dumps(about).encode()


@pytest.fixture
def advised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Advised]:
    if shutil.which("npm") is None:
        pytest.skip("needs npm")
    made = _Advised()
    made.publish("1.4.2", tmp_path / "ran")
    monkeypatch.setenv("npm_config_registry", made.url)
    monkeypatch.setenv("npm_config_cache", str(tmp_path / "npm-cache"))
    monkeypatch.setenv("npm_config_userconfig", str(tmp_path / "no-npmrc"))
    yield made
    made.server.shutdown()


def test_HU03_a_warning_stands_out_and_files_left_behind_are_said(
    browser: Browser,  # noqa: F811
    server: Running,
    advised: _Advised,
    problems: list[str],  # noqa: F811
) -> None:
    bot = a_bot(server.home)
    page = _open(browser, server, problems, scheme="dark")
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, "npx -y tiny-notes@1.4.2")
    page.get_by_role("button", name="Add it and read the exact command").click()
    program = page.get_by_role("region", name="The program")
    warning = program.get_by_text("Warning: its makers advise against using this version.")
    expect(warning).to_be_visible(timeout=60_000)
    expect(warning).to_have_class("warning")
    picture(page, "117-package-with-a-warning-desktop-dark")

    (link,) = connections.list_(server.home, LOCAL_OWNER, bot)
    folder = rows.own_folder(server.home, link.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "kept.txt").write_text("what the program wrote", "utf-8")
    sheet(page, "tiny-notes").get_by_role("button", name="Remove", exact=True).click()
    page.get_by_role("button", name="Remove it").click()
    said = page.get_by_text("Its program or somebody else left files, so this folder stays:")
    expect(said).to_be_visible()
    expect(said).to_contain_text(link.id)
    assert (folder / "kept.txt").exists()
    picture(page, "118-folder-that-stays-desktop-dark")
    assert problems == []


def test_HU03_a_service_that_cannot_be_started_says_so_and_goes_on_after_the_installation(
    browser: Browser,  # noqa: F811
    server: Running,
    advised: _Advised,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    problems: list[str],  # noqa: F811
) -> None:
    """A computer without npm: said before the yes, "Not ready" after, one click later "On"."""
    computer = Computer(tmp_path / "no programs", monkeypatch)
    bot = a_bot(server.home)
    page = _open(browser, server, problems, scheme="dark")
    page.goto(at(server, f"/bot/{bot}"))
    paste(page, "npx -y tiny-notes@1.4.2")
    page.get_by_role("button", name="Add it and read the exact command").click()
    program = page.get_by_role("region", name="The program")
    warning = program.get_by_text("Warning: This service needs npm")
    expect(warning).to_be_visible(timeout=60_000)
    expect(warning.get_by_role("link")).to_have_attribute("href", "https://nodejs.org")
    expect(row(page, "^tiny-notes *Look at it")).to_be_visible()
    approve = program.get_by_role("button", name="Approve exactly this command")
    expect(approve).to_be_enabled()
    approve.click()

    expect(row(page, "^tiny-notes *Not ready")).to_be_visible(timeout=60_000)
    card = sheet(page, "tiny-notes")
    expect(card.locator(".tag")).to_have_text("Not ready")
    said = card.locator(".not-ready")
    expect(said).to_contain_text("This service needs npm, which is not on this computer")
    expect(said).to_contain_text("Install it, then try again.")
    expect(card.get_by_text("Install it, then try again.")).to_have_count(1)
    expect(card.get_by_text("it is fetched at the first start")).to_have_count(0)
    picture(page, "119-not-ready-without-npm-desktop-dark")

    computer.install()
    program.get_by_role("button", name="Try again").click()
    expect(row(page, "^tiny-notes *On")).to_be_visible(timeout=60_000)
    expect(card.locator(".not-ready")).to_have_count(0)
    expect(card.locator(".tag")).to_have_count(0)
    expect(program.get_by_text(re.compile(r"packages? (was|were) installed$"))).to_be_visible()
    assert [p for p in problems if "409" not in p] == []
