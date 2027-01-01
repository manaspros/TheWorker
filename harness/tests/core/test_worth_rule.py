"""HV02 and HV03: the rule for saving work, and its simulation (bench/PROTOCOL-SAVED.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench import worth as bench
from theworker_harness.core import worth
from theworker_harness.core.worth import Seen

STORED = Path(bench.__file__).parent / "results" / "saved.json"


def answer(**seen: object) -> str:
    given = {"proven": 10, "coming": None, "tokens": 30_000} | seen
    return worth.judge(Seen(**given)).answer  # type: ignore[arg-type]


def test_HV02_a_job_that_came_back_often_enough_is_worth_a_script() -> None:
    assert answer(proven=0) == "not yet"
    assert answer(proven=1) == "not yet"
    assert answer(proven=10) == "make"
    assert answer(proven=10, tokens=None) == "make"


def test_HV02_it_expects_no_more_than_the_job_has_shown_and_30_days() -> None:
    assert answer(proven=1, coming=30) == "not yet"
    assert answer(proven=10, coming=1) == "no"
    assert answer(proven=10, coming=0) == "no"
    assert answer(proven=10, coming=30) == "make"


def test_HV02_a_cheap_run_must_come_back_more_often_to_pay_for_a_script() -> None:
    assert answer(proven=worth.BREAK_EVEN, tokens=30_000) == "make"
    assert answer(proven=worth.BREAK_EVEN, tokens=500) == "not yet"


def test_HV02_after_failed_tries_it_waits_longer_each_time_and_then_gives_up() -> None:
    first = worth.WAIT
    assert answer(tries=1, since_try=first - 1) == "not yet"
    assert answer(tries=1, since_try=first) == "make"
    assert answer(tries=2, since_try=2 * first - 1) == "not yet"
    assert answer(tries=2, since_try=2 * first) == "make"
    assert answer(tries=worth.GIVE_UP, since_try=10_000) == "no"


@pytest.mark.parametrize("seen", [Seen(0, None, None), Seen(5, 2, 100), Seen(9, None, 9, 3, 0)])
def test_HV02_every_answer_has_a_reason_in_plain_words(seen: Seen) -> None:
    reason = worth.judge(seen).reason
    assert reason
    assert "_" not in reason
    assert reason == reason.strip()


def test_HV03_the_rule_spends_less_than_never_saving_and_than_saving_at_once() -> None:
    for seed in (101, 102, 103):
        spent = bench.run(seed, jobs=1_000)["mix"]
        assert spent["rule"] < spent["never"]
        assert spent["rule"] < spent["at once"]


def test_HV03_the_published_numbers_are_those_of_the_code() -> None:
    stored = json.loads(STORED.read_text("utf-8"))
    assert stored["break_even"] == worth.BREAK_EVEN
    first = stored["test"][0]
    assert bench.run(first["seed"], jobs=stored["jobs"]) == first["spent"]
