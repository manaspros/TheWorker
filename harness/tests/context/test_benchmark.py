"""The benchmark's plumbing, with a scripted model: judging, counting, the spending cap."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from bench.compare import choose, load
from bench.corpus import ABSENT, Stage, build
from bench.run import ARMS, HERE, CapReached, Purse, answer_of, bench, rupees, same, scripted, table
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import ChatModel
from theworker_harness.types import Usage

SOME = ("chain-error", "one-hindi")


async def test_HX08_every_arm_reports_raw_counts() -> None:
    rows, stopped = await bench([1], scripted, None, only=SOME)
    assert stopped is None
    assert len(rows) == len(ARMS) * 6
    assert all(r.correct for r in rows)
    totals = {arm: sum(r.input_tokens for r in rows if r.arm == arm) for arm in ARMS}
    assert totals["cut"] < totals["keep"]
    assert totals["find"] < totals["keep"]
    assert sum(r.cuts for r in rows if r.arm == "cut") >= 4
    assert sum(r.cuts for r in rows if r.arm != "cut") == 0
    # The scout's calls are in the count: four calls a question, two of them the scout's.
    assert all(r.calls == 4 for r in rows if r.arm == "find")

    shown = table(rows)
    for name in (*SOME, "**all**"):
        for arm in ARMS:
            assert f"| {name} | {arm} |" in shown
    # Where an arm loses it is in the table too: one short question costs more with a scout.
    one = {r.arm: r.input_tokens for r in rows if r.task == "one-hindi"}
    assert one["find"] > one["keep"]
    assert f"{one['find']:,}" in shown


async def test_HX08_a_wrong_answer_counts_as_wrong() -> None:
    def wrong(arm: str, _stage: Stage) -> ChatModel:
        return scripted(arm, Stage("q", "banana"))

    rows, _ = await bench([1], wrong, None, arms=["keep"], only=["one-hindi"])
    assert [r.correct for r in rows] == [False]
    assert "| 0/1 |" in table(rows)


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


def test_the_default_is_what_the_recorded_live_run_supports() -> None:
    default = inspect.signature(NativeEngine).parameters["search"].default
    assert choose(load(HERE / "results" / "live.jsonl")) == default
