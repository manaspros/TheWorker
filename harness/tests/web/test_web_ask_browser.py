"""HF16 in a real browser: a question on a task's page. A quote that code did not find is not shown
as one, and an answer without a quote says so first."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

from playwright.sync_api import Browser, expect

from theworker_harness.core import asking, asks, clock, notices, tasks
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Price, Scripted

from .test_web_ask import GOAL, honest
from .test_web_browser import (  # noqa: F401  (fixtures)
    _open,
    _running,
    browser,
    problems,
)
from .test_web_results_browser import _show_task
from .test_web_setup_browser import picture


def test_HF16_a_question_on_the_page_shows_what_was_found_and_what_was_not_said(
    browser: Browser,  # noqa: F811
    tmp_path: Path,
    problems: list[str],  # noqa: F811
) -> None:
    home = Home.open(tmp_path / "home")
    made_up = json.dumps(
        {
            "status": "answered",
            "answer": "It wanted port 4117.",
            "quotes": [{"step": 0, "text": "we settled on port 4117"}],
        }
    )
    model = Scripted([honest, made_up, honest], name="small", price=Price(0.1, 0.01, 0.4))
    later = clock.now() + timedelta(days=1)
    task = tasks.create(home, LOCAL_OWNER, GOAL, tmp_path, engine="native", start_at=later)
    with _running(home, {"native": NativeEngine(home, model)}, tmp_path) as server:
        page = _open(browser, server, problems, scheme="dark")
        _show_task(page, server.url, task)
        part = page.get_by_role("region", name="Ask about this task")
        answers = part.get_by_role("list", name="Earlier questions").get_by_role("listitem")
        ask = part.get_by_role("button", name="Ask", exact=True)
        expect(ask).to_be_disabled()
        part.get_by_label("Your question").fill("Why does it matter?")
        page.keyboard.press("Enter")
        first = answers.first
        expect(first).to_contain_text("For the board.", timeout=20_000)
        expect(first.locator("blockquote")).to_contain_text(GOAL)
        expect(first).to_contain_text("A cheap model read its record · step 0")
        expect(first).to_contain_text("cost less than $0.0001")
        expect(part.get_by_label("Your question")).to_have_value("")

        part.get_by_label("Your question").fill("Which port did it want?")
        ask.click()
        expect(answers).to_have_count(2)
        expect(first).to_contain_text(
            "It did not say this in its record."
            "What the model that read it says. Nobody checked it:It wanted port 4117.",
            timeout=20_000,
        )
        expect(first.locator("blockquote")).to_have_count(0)
        expect(first).to_contain_text("Quotes left out, because they are not in its record: 1")
        part.scroll_into_view_if_needed()
        picture(page, "120-ask-desktop-dark")

        with home.db.tx() as tx:  # as if Codex had worked on it, so OpenAI has its words
            tx.execute(
                "INSERT INTO runs(id, task_id, fence, engine, status, started_at)"
                " VALUES ('r', ?, 1, 'codex', 'ok', ?)",
                (task, clock.stamp()),
            )
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("button", name="Proof and limits").click()
        part.get_by_label("Your question").fill("And now?")
        ask.click()
        expect(first).to_contain_text("would go from openai to native small", timeout=20_000)
        part.scroll_into_view_if_needed()
        picture(page, "121-ask-needs-a-yes-phone-dark")
        assert asks.pairs(home, LOCAL_OWNER) == []
        first.get_by_role("button", name="Allow it and ask again").click()
        expect(answers).to_have_count(4)
        expect(first).to_contain_text("For the board.", timeout=20_000)
        assert asks.pairs(home, LOCAL_OWNER) == [("openai", "native small")]

        words = asking.apart("Port 4117 is taken.")
        with home.db.tx() as tx:
            notices.tell(tx, LOCAL_OWNER, "ask", f"It must know:\n{words}", theirs=words)
        page.reload()
        expect(page.get_by_text("Port 4117 is taken.")).to_be_visible()
    assert problems == []
