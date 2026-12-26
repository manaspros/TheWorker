"""What a finding says about itself: code checked the quotes, and nobody checked the answer."""

from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.cli.chat import Printer
from theworker_harness.context.findings import Findings
from theworker_harness.context.tools import context_tools
from theworker_harness.core import life, prompts
from theworker_harness.home import Home
from theworker_harness.types import (
    Finding,
    Note,
    ToolContext,
    ToolFinished,
    ToolStarted,
)

READING = "the answer is a model's reading of them, which nobody checked"


@pytest.fixture
def printer(workspace: Path) -> Path:
    (workspace / "printer.ini").write_text("name = old\nport = 81\n", "utf-8")
    return workspace


def false_answer(home: Home, folder: Path, task_id: str | None = None) -> Finding:
    return Findings(home.db).report(
        ToolContext("r1", home.owner, folder, "read_only", task_id=task_id),
        "Which port does the printer use?",
        {
            "status": "found",
            "answer": "The port is 9999",
            "evidence": [{"path": "printer.ini", "line": 2, "quote": "port = 81"}],
        },
        ["text 'port'"],
    )


def says_it_is_only_read(text: str) -> bool:
    """The answer is there, with what it is, and no word gives it more."""
    plain = " ".join(text.split())
    before = plain.partition("The port is 9999")[0]
    return (
        READING in before
        and "code checked" not in plain
        and not any(word in plain for word in ("prove", "verified", "confirmed"))
    )


def test_HF10_a_false_answer_with_a_true_quote_is_not_shown_as_checked(
    home: Home, printer: Path
) -> None:
    from theworker_harness.core import tasks

    task_id = tasks.create(home, home.owner, "Fix the printer", printer)
    made = false_answer(home, printer, task_id)

    task = life.load(home.db.read(), task_id)
    _, prompt = prompts.build(home, task, reason="", tools=True)
    known = prompt.partition("Already found out about this folder")[2]
    assert "port = 81" in known
    assert says_it_is_only_read(known)

    ctx = ToolContext("r2", home.owner, printer, "read_only", task_id=task_id)
    tools = {t.name: t for t in context_tools(home)}
    assert says_it_is_only_read(tools["recall"].handler(ctx, {"id": made.id}))
    assert says_it_is_only_read(tools["recall"].handler(ctx, {}))
    again = tools["find"].handler(ctx, {"question": made.question})
    assert says_it_is_only_read(again)


def test_HF10_the_find_tool_does_not_promise_a_proof(home: Home) -> None:
    find = next(t for t in context_tools(home) if t.name == "find")
    assert "prove" not in find.description
    assert "not that the answer follows from them" in find.description


def test_HF10_the_command_line_does_not_call_a_search_checked(
    home: Home, printer: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    made = false_answer(home, printer)
    shown = Printer()
    shown.show(ToolStarted("1", "find", {"question": made.question}))
    shown.show(ToolFinished("1", True, "a finding"))
    shown.show(Note("cut", {"tokens_removed": 900, "finding_ids": [made.id]}))
    out = capsys.readouterr().out
    assert made.question in out
    assert not any(word in out for word in ("check", "prove", "verified", "9999"))
