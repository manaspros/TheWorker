"""A hosted person gets out of their waits within the operator's limits (HW02). Its own file,
so that each file of browser tests stays short."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, expect

from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.types import Contract, Engine, Limits, PersonCheck
from theworker_harness.web import auth
from theworker_harness.web.hosted import workspace_for

from .test_web_browser import _check, _running, browser, problems
from .test_web_waiting import Desk, Script, _file

__all__ = ["browser", "problems"]  # fixtures of the other browser tests


def test_HW02_a_hosted_person_gets_out_of_their_waits_within_the_operators_limits(
    browser: Browser, tmp_path: Path, problems: list[str]
) -> None:
    home = Home.open(tmp_path / "home")
    engines: dict[str, Engine] = {"native": Script(home, "native")}
    with _running(home, engines, tmp_path, hosted=True) as server:
        page = browser.new_page(viewport={"width": 390, "height": 800})
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.goto(server.url)
        page.get_by_role("button", name="I have an invite code").click()
        page.get_by_label("Invite code").fill(auth.create_invite(home))
        page.get_by_label("Name").fill("asha")
        page.get_by_label("Password").fill("asha-password")
        page.get_by_role("button", name="Create account").click()
        expect(page.get_by_role("heading", name="What should get done?")).to_be_visible()
        row = home.db.read().execute("SELECT id FROM people WHERE name = 'asha'").fetchone()
        desk = Desk(page, server, row["id"])
        folder = workspace_for(home, desk.owner)

        def make(goal: str, **options: Any) -> str:
            options.setdefault("contract", _file(goal.split()[0]))
            return tasks.create(home, desk.owner, goal, folder, engine="native", **options)

        task = make("ask which file")
        desk.show(task, "Which module")
        desk.answer("The first one")
        desk.done(task)

        task = make("mine to judge", contract=Contract(checks=[PersonCheck()]))
        desk.show(task, "Is this done")
        # On a narrow window the buttons are on the sheet, which the line opens.
        page.get_by_role("button", name="Is this done?").click()
        page.get_by_role("button", name="Yes, it is done").click()
        desk.done(task)

        task = make("spent its tokens", limits=Limits(max_tokens=1))
        desk.show(task, "token limit is used up")
        page.get_by_role("button", name=re.compile("token limit is used up")).click()
        expect(desk.box.get_by_text("This server allows at most")).to_be_visible()
        _check(page, "21-hosted-limit-phone")
        # More than the operator allows is not sent: the field itself refuses it.
        desk.set_limit("Token limit", "99000000")
        assert desk.task(task).limits.max_tokens == 1
        desk.set_limit("Token limit", "90000")
        desk.done(task)

        task = make("unknown tokens", limits=Limits(max_tokens=5000))
        desk.show(task, "unknown how many")
        page.get_by_role("button", name=re.compile("unknown how many")).click()
        desk.set_limit("Token limit", "")
        desk.done(task)
        page.close()
    assert problems == []
