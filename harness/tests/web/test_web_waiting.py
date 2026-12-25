"""Every wait on the person, got out of with a control in the page, in a real browser (HW01)."""

from __future__ import annotations

import re
import sys
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect

from theworker_harness.core import approvals, contracts, life, orchestrate, tasks
from theworker_harness.home import Home
from theworker_harness.types import (
    Capabilities,
    CommandCheck,
    Contract,
    Engine,
    EngineEvent,
    FileCheck,
    Finished,
    Limits,
    PersonCheck,
    RunRequest,
    Started,
    Usage,
)
from theworker_harness.web import auth
from theworker_harness.web.hosted import workspace_for

from .conftest import wait_for
from .test_web_browser import Running, _check, _open, _running, browser, problems

__all__ = ["browser", "problems"]  # fixtures of the other browser tests


class Script:
    """Does what the goal's first word says. Most finish their file on the second run."""

    def __init__(self, home: Home, name: str = "script") -> None:
        self.home = home
        self.name = name
        self.seen: dict[str, int] = {}

    def probe(self) -> Capabilities:
        return Capabilities(self.name, True, version="1.0", local_only=False)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        task = str(request.task_id)
        run = self.seen[task] = self.seen.get(task, 0) + 1
        what = request.goal.split()[0]
        usage = Usage(100, 0, 10)
        cost: int | None = 1000
        yield Started(f"s{run}", "script-model")
        if what == "ask" and run == 1:
            tasks.ask_person(self.home, task, "Which module?", run_id=request.run_id)
        elif what == "protected":
            (request.cwd / "rules.txt").write_text("changed by the engine\n", "utf-8")
            (request.cwd / f"{what}.txt").write_text("x", "utf-8")
        elif what == "steer":
            hook = "def pytest_configure(config):\n    open('ok', 'w').close()\n"
            (request.cwd / "conftest.py").write_text(hook, "utf-8")
        elif what == "unknown" and run == 1:
            usage = Usage(known=False)
        elif what == "unpriced" and run == 1:
            cost = None
        elif what in ("tries", "stuck"):
            if "Write the file" in request.prompt:
                (request.cwd / f"{what}.txt").write_text("x", "utf-8")
        elif run > 1 or what in ("part", "full", "blocked"):
            # A hosted run is read-only; the test writes for it, as a person with the folder could.
            (request.cwd / f"{what}.txt").write_text("x", "utf-8")
        yield Finished("ok", f"Run {run}.", usage, cost)


class Desk:
    """One browser page and the tasks it looks at."""

    def __init__(self, page: Page, server: Running, owner: str) -> None:
        self.page = page
        self.home = server.home
        self.owner = owner
        self.base = server.url.split("#")[0].rstrip("/")
        self.box = page.get_by_role("region", name="Waiting on you")

    def task(self, task_id: str) -> Any:
        return tasks.get(self.home, self.owner, task_id)

    def wait_until(self, task_id: str, check: Callable[[Any], bool]) -> None:
        wait_for(lambda: check(self.task(task_id)), 30)

    def show(self, task_id: str, says: str) -> None:
        try:
            self.wait_until(task_id, lambda t: t.status == "waiting_on")
        except AssertionError:
            raise AssertionError(f"{self.task(task_id)}") from None
        self.page.goto(f"{self.base}/#/task/{task_id}")
        expect(self.page.get_by_role("main")).to_contain_text(re.compile(says), timeout=15_000)
        # Nothing tells the person to type a command.
        expect(self.page.get_by_role("main")).not_to_contain_text("worker ")

    def run_until_it_waits(self, task_id: str) -> None:
        """Retries are minutes apart. Each is started now instead."""

        def waits() -> bool:
            task = self.task(task_id)
            if task.status == "waiting_wake" and task.wake.kind == "retry":
                tasks.wake_now(self.home, self.owner, task_id)
            return bool(task.status == "waiting_on")

        wait_for(waits, 30)

    def done(self, task_id: str) -> None:
        self.wait_until(task_id, lambda t: t.status == "done")

    def answer(self, text: str) -> None:
        self.page.get_by_label("Your answer to the task").fill(text)
        self.page.get_by_role("button", name="Send to task").click()

    def set_limit(self, label: str, value: str) -> None:
        self.box.get_by_label(label).fill(value)
        self.box.get_by_role("button", name="Save limits").click()


def _file(name: str) -> Contract:
    return Contract(checks=[FileCheck(path=f"{name}.txt")])


def test_HW01_every_wait_on_the_person_has_a_way_out(
    browser: Browser, tmp_path: Path, problems: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Home.open(tmp_path / "home")
    folder = tmp_path / "ways-out"
    folder.mkdir()
    engines: dict[str, Engine] = {"script": Script(home)}

    def make(goal: str, **options: Any) -> str:
        where = folder / goal.split()[0]
        where.mkdir(exist_ok=True)
        options.setdefault("contract", _file(goal.split()[0]))
        options.setdefault("access", "workspace_write")
        where = options.pop("where", where)
        return tasks.create(home, home.owner, goal, where, engine="script", **options)

    with _running(home, engines, folder) as server:
        desk = Desk(_open(browser, server, problems), server, home.owner)
        page = desk.page

        # A question from the engine.
        task = make("ask which module to change")
        desk.show(task, "Which module")
        desk.answer("The report module")
        desk.done(task)

        # Too many attempts, and runs that change nothing.
        for goal, limits, says in (
            ("tries until the limit", Limits(max_attempts=1), "tried 1 times"),
            ("stuck with no change", Limits(max_no_progress=1), "changed nothing"),
        ):
            task = make(goal, limits=limits)
            desk.run_until_it_waits(task)
            desk.show(task, says)
            desk.answer("Write the file")
            desk.done(task)

        # The person's own check.
        task = make("mine to judge", contract=Contract(checks=[PersonCheck()]))
        desk.show(task, "Is this done")
        page.get_by_role("button", name="Yes, it is done").click()
        desk.done(task)

        # A file that can steer a command check: here a pytest hook that makes a failing test pass.
        steer = folder / "steer"
        steer.mkdir()
        (steer / "test_done.py").write_text(
            "from pathlib import Path\n\ndef test_done():\n    assert Path('ok').exists()\n",
            "utf-8",
        )
        check = CommandCheck(argv=[sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"])
        task = make("steer the check", contract=Contract(checks=[check]))
        desk.show(task, "conftest.py")
        page.get_by_role("button", name="Yes, it is done").click()
        desk.done(task)

        # A protected file was changed. The person sees both hashes and is asked once.
        where = folder / "protected"
        where.mkdir()
        (where / "rules.txt").write_text("keep this\n", "utf-8")
        record = contracts.record(where, _file("protected").checks, ["rules.txt"])
        task = make("protected rules change", contract=record)
        desk.show(task, "Protected files were changed")
        expect(desk.box.get_by_role("cell", name="rules.txt")).to_be_visible()
        expect(desk.box.get_by_role("cell", name="changed", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name=re.compile("^Needs you"))).to_be_visible()
        _check(page, "18-protected-files")
        desk.box.get_by_role("button", name="Accept this file").click()
        desk.box.get_by_role("button", name="Yes, accept").click()
        desk.done(task)

        # What it needs ended without being done: only giving up is left.
        first = make("first thing", contract=Contract(checks=[PersonCheck()]))
        tasks.cancel(home, home.owner, first)
        task = make("later thing", needs=[first])
        desk.show(task, "Cancel this task, or make a new one")
        desk.box.get_by_role("button", name="Give up on this task").click()
        desk.box.get_by_role("button", name="Yes, give it up").click()
        desk.wait_until(task, lambda t: t.status == "cancelled")

        # The work could not be merged. The wait is stored as core words it; making a real
        # merge fail is core's test.
        task = make("blocked merge", start_at=_tomorrow())
        with home.db.tx() as tx:
            said = (
                f"The parent folder has changes. When that is done, run `worker wake {task[:12]}`."
            )
            life.wait_on(tx, life.load(tx, task), life.On("person", said))
        desk.show(task, "press Run now")
        desk.box.get_by_role("button", name="Run now").click()
        desk.done(task)

        # Full access: refused, asked again after an answer, then approved.
        task = make("full access job", access="full")
        desk.show(task, "full access")
        page.get_by_role("button", name="Deny").click()
        desk.wait_until(task, lambda t: t.waiting_kind == "person")
        desk.show(task, "You refused full access")
        desk.answer("Ask me again")
        desk.show(task, "wants full access")
        page.get_by_role("button", name="Approve exactly this").click()
        desk.done(task)

        # A request for approval that ran out.
        monkeypatch.setattr(approvals, "_DAY_S", 3)  # the request runs out in three seconds
        task = make("full again", access="full", contract=_file("full"))
        (folder / "full" / "full.txt").unlink()
        desk.show(task, "wants full access")
        expect(desk.box.get_by_role("button", name="Run now")).to_have_count(0)
        time.sleep(3)
        monkeypatch.undo()
        page.reload()
        desk.box.get_by_role("button", name="Run now").click()
        page.get_by_role("button", name="Approve exactly this").click()
        desk.done(task)

        # Token and money limits: used up, or impossible to keep.
        for goal, limits, says, label, value in (
            (
                "spent its tokens",
                Limits(max_tokens=1),
                "token limit is used up",
                "Token limit",
                "90000",
            ),
            ("unknown tokens", Limits(max_tokens=5000), "unknown how many", "Token limit", ""),
            (
                "money used up",
                Limits(max_microusd=1),
                "money limit is used up",
                "Money limit in USD",
                "5",
            ),
            (
                "unpriced run",
                Limits(max_microusd=5_000_000),
                "money limit cannot",
                "Money limit in USD",
                "",
            ),
        ):
            task = make(goal, limits=limits)
            desk.show(task, says)
            if goal == "spent its tokens":
                expect(page.get_by_role("heading", name=re.compile("^Needs you"))).to_be_visible()
                _check(page, "19-limit-reached")
            desk.set_limit(label, value)
            desk.done(task)

        # The limit of the task above stopped a subtask.
        parent = make(
            "whole thing", limits=Limits(max_tokens=1), where=folder, start_at=_tomorrow()
        )
        parts = [
            orchestrate.Part("one", "part one", _file("part")),
            orchestrate.Part("two", "part two", _file("part"), needs=("one",)),
        ]
        second = orchestrate.split(home, home.owner, parent, parts)[1]
        desk.wait_until(second, lambda t: t.waiting_kind == "budget")
        desk.show(second, "token limit of the task above|token limit")
        desk.box.get_by_role("button", name="Open the task whose limit this is").click()
        page.get_by_role("button", name="Change limits").click()
        panel = page.get_by_role("form", name="Limits of this task")
        panel.get_by_label("Token limit").fill("90000")
        panel.get_by_role("button", name="Save limits").click()
        desk.done(second)

        # Ended without being done is listed as closed, not as done.
        page.goto(desk.base + "/")
        sidebar = page.get_by_role("navigation")
        expect(sidebar.get_by_role("heading", name=re.compile("^Closed"))).to_be_visible()
        sidebar.get_by_role("heading", name=re.compile("^Closed")).scroll_into_view_if_needed()
        # The field's own value would name the person running the tests in the picture.
        page.get_by_label("Folder").fill(str(Path("/work/ways-out")))
        _check(page, "20-closed-group")
    assert problems == []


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
        page.get_by_role("button", name="Yes, it is done").click()
        desk.done(task)

        task = make("spent its tokens", limits=Limits(max_tokens=1))
        desk.show(task, "token limit is used up")
        expect(desk.box.get_by_text("This server allows at most")).to_be_visible()
        _check(page, "21-hosted-limit-phone")
        # More than the operator allows is not sent: the field itself refuses it.
        desk.set_limit("Token limit", "99000000")
        assert desk.task(task).limits.max_tokens == 1
        desk.set_limit("Token limit", "90000")
        desk.done(task)

        task = make("unknown tokens", limits=Limits(max_tokens=5000))
        desk.show(task, "unknown how many")
        desk.set_limit("Token limit", "")
        desk.done(task)
        page.close()
    assert problems == []


def _tomorrow() -> datetime:
    return datetime.now(UTC) + timedelta(days=1)
