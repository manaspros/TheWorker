"""The benchmark: judging, counting, the spending cap, and the rounds as recorded."""

from __future__ import annotations

import inspect
import json
import re
from itertools import pairwise
from pathlib import Path

import pytest

from bench import round2, round3, round4
from bench.compare import choose, load
from bench.corpus import ABSENT, build
from bench.run import (
    HERE,
    CapReached,
    Purse,
    Row,
    answer_of,
    rupees,
    same,
    table,
)
from theworker_harness.context.messages import (
    Message,
    ToolCall,
    ToolResult,
    message_tokens,
    to_json,
)
from theworker_harness.native.engine import NativeEngine
from theworker_harness.types import Usage


def test_HX08_the_table_has_the_raw_counts_of_every_arm() -> None:
    recorded = load(HERE / "results" / "live.jsonl")
    shown = table(recorded)
    arms = ("keep", "clear", "find", "cut")
    for name in {r.task for r in recorded}:
        for arm in arms:
            some = [r for r in recorded if (r.task, r.arm) == (name, arm)]
            (line,) = [n for n in shown.splitlines() if n.startswith(f"| {name} | {arm} |")]
            cells = [cell.strip() for cell in line.split("|")[3:-1]]
            # Where an arm loses is in the table like all else.
            assert cells[0] == f"{sum(r.correct for r in some)}/{len(some)}"
            assert cells[2] == f"{sum(r.input_tokens for r in some):,}"
            assert cells[-1] == f"{sum(r.rs for r in some):.3f}"
    assert "| **all** | clear | 74/96 |" in shown


def test_answers_are_judged_by_their_last_line() -> None:
    assert answer_of("ANSWER: 4\nno wait\nANSWER: `12`.") == "`12`."
    assert same("`12`.", "12")
    assert same("1,234", "1234")
    assert same("not present", ABSENT)
    assert not same("", "")
    assert not same("12 or 13", "12")
    assert answer_of("It is 12.") == ""


def test_the_same_seed_makes_the_same_repository(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    tasks = build(tmp_path / "a", 5)
    assert tasks == build(tmp_path / "b", 5)
    for stage in (stage for task in tasks for stage in task.stages):
        if stage.path:
            assert stage.quote in (tmp_path / "a" / stage.path).read_text("utf-8")


def test_the_purse_refuses_what_could_pass_the_cap(tmp_path: Path) -> None:
    file = tmp_path / "spend.jsonl"
    purse = Purse(file, cap_rs=1.0)
    held = purse.hold(50_000, 1_000)
    with pytest.raises(CapReached):
        purse.hold(50_000, 1_000)  # the first call has not come back yet
    purse.settle(held, Usage(1_000, 400, 10), "a")
    assert purse.spent == pytest.approx(rupees(Usage(1_000, 400, 10)))
    held = purse.hold(50_000, 1_000)
    purse.settle(held, None, "b")  # failed: counted at the most it could have cost
    assert purse.spent > 0.5
    assert Purse(file, cap_rs=1.0).spent == pytest.approx(purse.spent)
    assert [json.loads(line)["label"] for line in file.read_text().splitlines()] == ["a", "b"]


def test_the_default_is_what_the_newest_recorded_round_supports() -> None:
    default = inspect.signature(NativeEngine).parameters["search"].default
    assert round4.judge(round4.load(round4.ROWS)).default == default == "auto"


def test_the_older_rounds_still_read_as_published() -> None:
    assert round2.judge(load(round2.ROWS)).default == "keep"
    assert round3.judge(load(round3.ROWS)).default == "keep"
    recorded = load(HERE / "results" / "live.jsonl")
    assert choose(recorded) == "cut"
    right = {
        arm: sum(r.correct for r in recorded if r.arm == arm)
        for arm in ("keep", "clear", "find", "cut")
    }
    assert right == {"keep": 90, "clear": 74, "find": 94, "cut": 91}


def rows(task: str, arm: str, seeds: int, right: int, asked: int, cost: float) -> list[Row]:
    """`right` of all `asked` questions correct, spread over conversations of equal cost."""
    each = asked // seeds
    return [
        Row(seed, arm, task, stage, "", "", seed * each + stage < right, "ok", 1, 0, 0, 0,
            cost / asked, 0, 0, 0, 0, 0, 0, 0.0, None)
        for seed in range(seeds)
        for stage in range(each)
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("short", "long", "default"),
    [
        ((117, 1.10), (94, 0.9), "cut"),  # at the edge of every condition
        ((116, 1.00), (96, 0.5), "keep"),  # too many short answers lost
        ((120, 1.11), (96, 0.5), "keep"),  # short conversations too dear
        ((120, 1.00), (93, 0.5), "keep"),  # too many long answers lost
        ((120, 1.00), (96, 1.0), "keep"),  # long sessions no cheaper
    ],
)
def test_the_rule_of_round_two(
    short: tuple[int, float], long: tuple[int, float], default: str
) -> None:
    given = [
        *rows("one-setting", "keep", 6, 120, 120, 1.0),
        *rows("one-setting", "cut", 6, short[0], 120, short[1]),
        *rows("long-session", "keep", 8, 96, 96, 1.0),
        *rows("long-session", "cut", 8, long[0], 96, long[1]),
    ]
    assert round2.judge(given).default == default


def test_one_cheap_long_session_does_not_decide_round_two() -> None:
    """Round 1 rested on one session. Here the total is lower, but only 5 of 8 are cheaper."""
    given = [
        *rows("one-setting", "keep", 6, 120, 120, 1.0),
        *rows("one-setting", "cut", 6, 120, 120, 1.0),
        *rows("long-session", "keep", 8, 96, 96, 8.0),
        *rows("long-session", "cut", 8, 96, 96, 8.0),
    ]
    for row in given:
        if row.task == "long-session" and row.arm == "cut":
            row.rs *= 0.1 if row.repeat < 5 else 1.01
    verdict = round2.judge(given)
    assert "cheaper in 5 of 8" in verdict.lines[1]
    assert verdict.default == "keep"


def test_what_a_cut_saves_is_counted_from_the_ledger() -> None:
    def message(role: str, text: str = "", **more: object) -> str:
        return json.dumps({"type": "message", "message": to_json(Message(role, text, **more))})  # type: ignore[arg-type]

    look = (ToolCall("a", "read_file", {"path": "a.py"}),)
    seen = (ToolResult("a", "a line of code\n" * 400),)
    found = (ToolCall("call_f", "recall", {"id": "f"}),)
    answer = (ToolResult("call_f", "It is 4."),)
    lines = [
        message("person", "How many?"),
        message("agent", calls=look),
        message("tools", results=seen),
        json.dumps({"type": "cut", "to": 1, "findings": ["f"]}),
        message("agent", calls=found),
        message("tools", results=answer),
        message("agent", "4"),
        message("person", "Are you sure?"),
        message("agent", "Yes"),
    ]
    before = sum(
        map(message_tokens, (Message("agent", calls=look), Message("tools", results=seen)))
    )
    after = sum(
        map(message_tokens, (Message("agent", calls=found), Message("tools", results=answer)))
    )
    effect = round2.effect(lines)
    # What a cut took out counts once for each call that the model made after it.
    assert (effect.cuts, effect.avoided) == (1, 2 * (before - after))
    kept = round2.effect([line for line in lines if '"cut"' not in line and "call_f" not in line])
    assert (kept.cuts, kept.avoided, kept.read) == (0, 0, effect.read)


def test_round_two_asks_for_the_page_size_plainly(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    old, new = build(tmp_path / "a", 101), build(tmp_path / "b", 101, plain=True)
    assert [[s.answer for s in t.stages] for t in old] == [
        [s.answer for s in t.stages] for t in new
    ]
    assert "How large is a page" in str(old)
    assert "large is a page" not in str(new)
    assert "What page size is configured for" in str(new)


@pytest.mark.parametrize(
    ("short", "long", "dependent", "default"),
    [
        ((117, 9.0), (94, 0.99), (94, 0.99), "after"),  # at the edge of every condition
        ((116, 0.5), (96, 0.50), (96, 0.50), "keep"),  # too many short answers lost
        ((120, 0.5), (93, 0.50), (96, 0.50), "keep"),  # too many long answers lost
        ((120, 0.5), (96, 0.50), (93, 0.50), "keep"),  # too many dependent answers lost
        ((120, 0.5), (96, 1.00), (96, 0.50), "keep"),  # long sessions no cheaper
        ((120, 0.5), (96, 0.50), (96, 1.00), "keep"),  # dependent sessions no cheaper
    ],
)
def test_the_rule_of_round_three(
    short: tuple[int, float], long: tuple[int, float], dependent: tuple[int, float], default: str
) -> None:
    given: list[Row] = []
    for task, seeds, asked, (right, cost) in (
        ("one-setting", 6, 120, short),
        ("long-session", 8, 96, long),
        ("long-dependent", 8, 96, dependent),
    ):
        given += rows(task, "keep", seeds, asked, asked, 1.0)
        given += rows(task, "after", seeds, right, asked, cost)
    assert round3.judge(given).default == default
    few = [r for r in given if r.task != "long-dependent" or r.repeat < 5]
    assert round3.judge(few).default == "keep"  # five sessions are too few to decide


def test_the_dependent_questions_are_answered_by_the_files(tmp_path: Path) -> None:
    for seed in range(8):
        old, new = tmp_path / f"old{seed}", tmp_path / f"new{seed}"
        before, (*same, task) = build(old, seed), build(new, seed, dependent=True)
        assert same == before
        for path in old.rglob("*.*"):
            assert path.read_bytes() == (new / path.relative_to(old)).read_bytes()
        assert task.name == round3.DEPENDENT
        assert len(task.stages) == 12
        for stage in task.stages:
            if stage.path:
                text = (new / stage.path).read_text("utf-8")
                assert text.count(stage.quote) >= 1, stage
        # The chain is what the settings say: each service reads what the one before it writes.
        names = [task.stages[n].answer for n in (0, 3, 7)]
        settings = [(new / "services" / n / "config.py").read_text("utf-8") for n in names]
        for writes, reads in pairwise(settings):
            queue = re.findall(r'PUBLISH_TO = "(.+)"', writes)[0]
            assert f'CONSUME_FROM = "{queue}"' in reads
        waits = [int(re.findall(r"PARTNER_DEADLINE = (\d+)", s)[0]) for s in settings]
        assert task.stages[10].answer == names[waits.index(max(waits))]
        tries = int(re.findall(r"MAX_TRIES = (\d+)", settings[0])[0])
        batch = int(re.findall(r"CONSUME_BATCH = (\d+)", settings[2])[0])
        assert task.stages[11].answer == str(tries * batch)
