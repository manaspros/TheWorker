"""What a new run is told of earlier findings: true ones, inside a limit."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from theworker_harness.context import findings
from theworker_harness.context import workspace as files
from theworker_harness.context.findings import RECALLED, Findings
from theworker_harness.context.messages import tokens
from theworker_harness.context.tools import context_tools
from theworker_harness.core import life, prompts, tasks
from theworker_harness.home import Home
from theworker_harness.types import Finding, ToolContext

LIMIT = 1_200


def keep(
    home: Home, folder: Path, name: str, answer: str = "", quotes: int = 1, question: str = ""
) -> Finding:
    lines = [f"{name} line {n} " + "x" * 300 for n in range(1, quotes + 1)]
    (folder / f"{name}.txt").write_text("\n".join(lines) + "\n", "utf-8")
    return Findings(home.db).report(
        ToolContext("r1", home.owner, folder, "read_only", task_id="t1"),
        question or f"What is in {name}?",
        {
            "status": "found",
            "answer": answer or f"answer of {name}",
            "evidence": [
                {"path": f"{name}.txt", "line": n, "quote": line}
                for n, line in enumerate(lines, start=1)
            ],
        },
        [f"text {name}"],
    )


def told(home: Home, folder: Path, *, tools: bool = True) -> str:
    """The part of a new run's prompt about earlier findings, with its marks."""
    task_id = tasks.create(home, home.owner, "Go on", folder)
    task = life.load(home.db.read(), task_id)
    _, prompt = prompts.build(home, task, reason="", tools=tools)
    found = re.search(r"Already found out about this folder:\n<(data-\w+)>.*?</\1>", prompt, re.S)
    return found[0] if found else ""


def test_ten_large_findings_stay_inside_the_limit(home: Home, workspace: Path) -> None:
    made = [keep(home, workspace, f"f{n}", "A long answer. " * 130, quotes=12) for n in range(10)]
    block = told(home, workspace)
    assert 0 < tokens(block) <= LIMIT
    shown = [f for f in made if f.id in block]
    assert shown
    assert all(f.answer in block for f in shown), "an answer is whole or not there"
    left = len(made) - len(shown)
    assert f"{left} more did not fit" in block
    assert "without an id" in block


def test_a_finding_is_told_with_two_short_quotes_and_its_id(home: Home, workspace: Path) -> None:
    made = keep(home, workspace, "f1", quotes=5)
    block = told(home, workspace)
    assert made.id in block
    assert "answer of f1" in block
    assert block.count("  | ") == 2
    assert max(map(len, block.splitlines())) < 260
    assert "3 more quotes" in block
    assert "did not fit" not in block


@pytest.mark.parametrize("text", ["पहली पंक्ति ", "🖨"])
def test_one_long_answer_cannot_break_the_limit(home: Home, workspace: Path, text: str) -> None:
    keep(home, workspace, "short")
    long = keep(home, workspace, "long", (text * 2_000)[:2_000])
    keep(home, workspace, "asked", question="Why? " * 3_000)
    block = told(home, workspace)
    assert tokens(block) <= LIMIT
    assert long.id not in block
    assert "answer of short" in block, "a smaller one after it still fits"
    assert "answer of asked" in block, "a long question is cut"
    assert "1 more did not fit" in block


def test_findings_beyond_the_newest_ones_are_counted(home: Home, workspace: Path) -> None:
    for n in range(45):
        keep(home, workspace, f"f{n}")
    keep(home, workspace, "f44")  # the same question once more is not one more
    (workspace / "f0.txt").write_text("changed\n", "utf-8")  # no longer true
    block = told(home, workspace)
    shown = block.count("Answer: answer of f")
    assert 0 < shown <= 10
    assert f"{44 - shown} more did not fit. recall without an id lists the newest" in block

    ctx = ToolContext("r2", home.owner, workspace, "read_only", task_id="t2")
    (recall,) = (t for t in context_tools(home) if t.name == "recall")
    listed = str(recall.handler(ctx, {}))
    assert listed.count(" -> answer of f") == RECALLED
    assert f"{44 - RECALLED} more not listed here." in listed


def test_the_count_says_when_it_is_not_the_whole(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for n in range(14):
        keep(home, workspace, f"f{n}")
    monkeypatch.setattr(findings, "_MOST_ROWS", 12)
    assert re.search(r"At least \d+ more did not fit", told(home, workspace))


def test_an_engine_without_tools_is_not_sent_to_recall(home: Home, workspace: Path) -> None:
    for n in range(10):
        keep(home, workspace, f"f{n}", "A long answer. " * 130, quotes=12)
    block = told(home, workspace, tools=False)
    assert "more did not fit" in block
    assert "recall" not in block


def test_nothing_found_adds_nothing(home: Home, workspace: Path) -> None:
    assert told(home, workspace) == ""


def test_newer_stale_findings_do_not_hide_good_ones(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = [keep(home, workspace, f"good{n}") for n in range(10)]
    for n in range(60):
        keep(home, workspace, "busy", question=f"What does busy say, {n}?")
    (workspace / "busy.txt").write_text("changed\n", "utf-8")
    reads: list[str] = []
    real = files._read

    def counted(folder: Path, given: str) -> tuple[str, bytes]:
        reads.append(given)
        return real(folder, given)

    monkeypatch.setattr(files, "_read", counted)
    now = Findings(home.db).current(home.owner, workspace)
    assert {f.id for f in now} == {f.id for f in good}
    assert reads.count("busy.txt") == 1, "one file is read once, however many findings name it"


def test_the_look_for_good_findings_ends(home: Home, workspace: Path) -> None:
    """500 rows are looked at, not all that there ever were."""
    keep(home, workspace, "old")
    with home.db.tx() as tx:
        row = dict(tx.execute("SELECT * FROM findings").fetchone())
        row["evidence"] = row["evidence"].replace("old.txt", "gone.txt")
        for n in range(500):
            row |= {"id": f"f_{n:020}", "question": f"q{n}", "created_at": f"2999-01-01T{n:06}"}
            marks = ",".join("?" * len(row))
            tx.execute(f"INSERT INTO findings VALUES ({marks})", tuple(row.values()))
    assert Findings(home.db).current(home.owner, workspace) == []
