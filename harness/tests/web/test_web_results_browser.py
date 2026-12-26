"""HD07 in a real browser: a result is shown as proven only when its checks proved this run."""

from __future__ import annotations

import asyncio
import re
import sys
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playwright.sync_api import Browser, Page, expect

from theworker_harness.core import schedules, tasks, tick
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.types import (
    Check,
    CommandCheck,
    Contract,
    Engine,
    EngineEvent,
    FileCheck,
    RunRequest,
)

from .conftest import FakeEngine
from .test_web_browser import (  # noqa: F401  (fixtures)
    _open,
    _running,
    browser,
    problems,
)
from .test_web_setup_browser import picture

UNPROVEN = (
    "Done, but not checked: its checks passed before this run too, so they do not show what it did."
)
STALE = "Not checked: answer.txt is still the one from an earlier run. This run did not write it."
QUESTION = "The check itself passes. Does the result count?"


class _Cook(FakeEngine):
    """Writes the answer, or only says that it is done."""

    def __init__(self) -> None:
        super().__init__("fake", reply="I am done.")
        self.writes = True

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        if self.writes:
            (request.cwd / "answer.txt").write_text("dinner: soup\n", "utf-8")
        async for event in super().run(request):
            yield event


def _tick(home: Home, engine: Engine) -> None:
    # Playwright's sync API has a running loop in this thread.
    with ThreadPoolExecutor(1) as other:
        other.submit(asyncio.run, tick.tick(home, {"fake": engine})).result(timeout=60)


def _schedule(home: Home, folder: Path, goal: str, check: Check) -> str:
    folder.mkdir()
    return tasks.create(
        home,
        LOCAL_OWNER,
        goal,
        folder,
        contract=Contract(checks=[check]),
        access="workspace_write",
        engine="fake",
        rule="FREQ=DAILY;BYHOUR=9",
    )


def _run(home: Home, schedule_id: str, engine: _Cook, *, writes: bool) -> str:
    engine.writes = writes
    made = schedules.run_once(home, LOCAL_OWNER, schedule_id)
    _tick(home, engine)
    return made


def _reads_the_answer() -> CommandCheck:
    code = "raise SystemExit('dinner' not in open('answer.txt').read())"
    return CommandCheck(argv=[sys.executable, "-c", code])


def _history(page: Page, url: str, goal: str) -> None:
    page.goto(f"{url.split('#')[0]}#/schedules")
    page.get_by_role("listitem", name=goal).get_by_role("button").click()
    page.get_by_role("region", name=goal).get_by_role("button", name="History").click()


def _show_task(page: Page, url: str, task_id: str) -> None:
    page.goto(f"{url.split('#')[0]}#/task/{task_id}")


def test_HD07_only_a_proven_run_is_green(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    home = Home.open(tmp_path / "home")
    cook = _Cook()
    proven = _schedule(
        home, tmp_path / "soup", "Plan the soup", FileCheck(path="answer.txt", contains="dinner")
    )
    always = CommandCheck(argv=[sys.executable, "-c", "pass"])
    empty = _schedule(home, tmp_path / "pantry", "Tidy the pantry list", always)
    good = _run(home, proven, cook, writes=True)
    hollow = _run(home, empty, cook, writes=False)
    with _running(home, {"fake": cook}, tmp_path / "soup") as server:
        page = _open(browser, server, problems)
        row = page.locator("aside a.row", has_text="Tidy the pantry list").filter(
            has_text="Not checked"
        )
        expect(row).to_have_attribute("title", re.compile(re.escape(UNPROVEN[:-1])))
        done = page.locator('aside section[data-group="done"] a.row')
        colour = "el => getComputedStyle(el.querySelector('.row-meta')).color"
        green = done.filter(has_text="Plan the soup").evaluate(colour)
        assert done.filter(has_text="Tidy the pantry list").evaluate(colour) != green

        _show_task(page, server.url, hollow)
        head = page.locator("header.head")
        expect(head).to_contain_text("Done, but not checked")
        expect(head).not_to_contain_text("Proven")
        line = page.get_by_role("region", name="Task activity")
        expect(line.get_by_text(UNPROVEN)).to_be_visible()
        expect(line.get_by_text("Checks passed.", exact=True)).to_have_count(0)
        proof = page.locator(".proof-panel")
        expect(proof.get_by_text(UNPROVEN)).to_be_visible()
        expect(proof.locator('.checks [data-status="unchecked"]')).to_contain_text("Not checked")
        expect(proof.locator('.checks [data-status="pass"]')).to_have_count(0)
        expect(proof).not_to_contain_text("Passed,")
        picture(page, "110-done-but-not-checked-desktop")

        _history(page, server.url, "Tidy the pantry list")
        history = page.get_by_role("list", name="History")
        expect(history.get_by_text(UNPROVEN)).to_be_visible()
        expect(history.get_by_text("Not checked", exact=True)).to_be_visible()
        expect(history.locator(".tag.pass")).to_have_count(0)
        picture(page, "111-history-not-checked-desktop")

        _show_task(page, server.url, good)
        expect(page.locator("header.head")).to_contain_text("Proven done")
        expect(page.locator('.proof-panel .checks [data-status="pass"]')).to_contain_text("Passed")
        _history(page, server.url, "Plan the soup")
        expect(page.get_by_role("list", name="History").locator(".tag.pass")).to_have_count(1)
    assert problems == []


def test_HD07_an_answer_left_from_an_earlier_run_is_said_to_be_old(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    home = Home.open(tmp_path / "home")
    cook = _Cook()
    every_day = _schedule(
        home, tmp_path / "soup", "Plan the soup", FileCheck(path="answer.txt", contains="dinner")
    )
    _run(home, every_day, cook, writes=True)
    second = _run(home, every_day, cook, writes=False)
    with _running(home, {"fake": cook}, tmp_path / "soup") as server:
        page = _open(browser, server, problems, width=390, height=844, scheme="dark")
        _show_task(page, server.url, second)
        expect(page.locator("header.head")).to_contain_text("Not checked, it will try again")
        line = page.get_by_role("region", name="Task activity")
        expect(line.get_by_text(STALE)).to_be_visible()
        picture(page, "112-old-answer-line-phone-dark")
        page.get_by_role("button", name="Proof and limits").click()
        proof = page.locator(".proof-panel")
        expect(proof.get_by_text(STALE).first).to_be_visible()
        expect(proof.locator('.checks [data-status="unchecked"]')).to_contain_text("Not checked")
        expect(proof.locator('.checks [data-status="pass"]')).to_have_count(0)
        picture(page, "113-old-answer-proof-phone-dark")

        _history(page, server.url, "Plan the soup")
        history = page.get_by_role("list", name="History")
        expect(history.get_by_text(STALE)).to_be_visible()
        expect(history.locator(".tag.pass")).to_have_count(1)  # the first run only
        picture(page, "114-old-answer-history-phone-dark")
    assert problems == []


def test_HD07_the_person_says_whether_an_old_result_counts(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    home = Home.open(tmp_path / "home")
    cook = _Cook()
    waiting: dict[str, str] = {}
    for answer, folder, goal in (
        ("yes", "soup", "Plan the soup"),
        ("no", "bread", "Plan the bread"),
    ):
        every_day = _schedule(home, tmp_path / folder, goal, _reads_the_answer())
        _run(home, every_day, cook, writes=True)
        waiting[answer] = _run(home, every_day, cook, writes=False)
    with _running(home, {"fake": cook}, tmp_path / "soup") as server:
        page = _open(browser, server, problems)
        asked = f"{STALE} {QUESTION}"
        _show_task(page, server.url, waiting["yes"])
        decide = page.locator(".confirm")
        expect(decide.get_by_text(asked)).to_be_visible()
        expect(decide.get_by_role("button", name="No, it does not count")).to_be_visible()
        picture(page, "115-does-it-count-desktop")
        decide.get_by_role("button", name="Yes, it counts").click()
        expect(decide).to_have_count(0)
        _tick(home, cook)
        expect(page.locator("header.head")).to_contain_text("Proven done", timeout=20_000)

        _show_task(page, server.url, waiting["no"])
        decide = page.locator(".confirm")
        decide.get_by_role("button", name="No, it does not count").click()
        expect(decide).to_have_count(0)
        expect(page.locator("header.head")).not_to_contain_text("Proven")
    assert cook.requests
    yes = tasks.get(home, LOCAL_OWNER, waiting["yes"])
    no = tasks.get(home, LOCAL_OWNER, waiting["no"])
    assert yes.status == "done"
    assert no.status != "done"
    assert problems == []


def test_HD07_a_task_that_was_not_a_repeat_is_not_proven_by_what_passed_before(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    home = Home.open(tmp_path / "home")
    folder = tmp_path / "shed"
    folder.mkdir()
    once = tasks.create(
        home,
        LOCAL_OWNER,
        "Label the seed jars",
        folder,
        contract=Contract(checks=[CommandCheck(argv=[sys.executable, "-c", "pass"])]),
        access="workspace_write",
        engine="fake",
    )
    cook = _Cook()
    cook.writes = False
    _tick(home, cook)
    with _running(home, {"fake": cook}, folder) as server:
        page = _open(browser, server, problems)
        _show_task(page, server.url, once)
        expect(page.locator("header.head")).to_contain_text("Done, but not checked")
        proof = page.locator(".proof-panel")
        expect(proof.get_by_text(UNPROVEN)).to_be_visible()
        expect(proof.locator('.checks [data-status="pass"]')).to_have_count(0)
        expect(page.locator("aside a.row")).to_contain_text("Not checked")
    assert problems == []
