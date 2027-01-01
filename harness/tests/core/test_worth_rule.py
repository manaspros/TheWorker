"""HV02 and HV03: the rule for saving work, and its simulation (bench/PROTOCOL-SAVED-3.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench import worth as bench
from theworker_harness.core import worth
from theworker_harness.core.worth import Seen

STORED = Path(bench.__file__).parent / "results" / "saved.json"
NUMBERS = (worth.OFTEN, worth.WAIT, worth.GIVE_UP)


def answer(**seen: object) -> str:
    given = {"proven": 10, "coming": None, "tokens": 30_000} | seen
    return worth.judge(Seen(**given)).answer  # type: ignore[arg-type]


def test_HV02_a_one_off_job_is_worth_a_script_once_it_has_come_back() -> None:
    assert answer(proven=0) == "not yet"
    assert answer(proven=1) == "make"
    assert answer(proven=10, tokens=None) == "make"


def test_HV02_a_schedule_is_asked_at_its_first_run_as_it_is_known_to_come_back() -> None:
    assert answer(proven=0, coming=30, tokens=None) == "make"
    assert answer(proven=10, coming=0) == "no"
    assert answer(proven=0, coming=1, tokens=500) == "no"


def test_HV02_a_cheap_run_must_come_back_more_often_to_pay_for_a_script() -> None:
    often = worth.LEAST_TO_MAKE // 500 * worth.OFTEN
    assert answer(proven=0, coming=often - 1, tokens=500) == "no"
    assert answer(proven=0, coming=often, tokens=500) == "make"
    assert answer(proven=1, tokens=500) == "not yet"


def test_HV02_after_failed_tries_it_waits_longer_each_time_and_then_gives_up() -> None:
    for tries in range(1, worth.GIVE_UP):
        wait = worth.WAIT * 2 ** (tries - 1)
        assert answer(tries=tries, since_try=wait - 1) == "not yet"
        assert answer(tries=tries, since_try=wait) == "make"
        assert answer(tries=tries, since_try=wait, coming=30) == "make"
    assert answer(tries=worth.GIVE_UP, since_try=10_000) == "no"
    assert answer(tries=worth.GIVE_UP, since_try=10_000, coming=30) == "no"


@pytest.mark.parametrize("seen", [Seen(0, None, None), Seen(5, 2, 100), Seen(9, None, 9, 3, 0)])
def test_HV02_every_answer_has_a_reason_in_plain_words(seen: Seen) -> None:
    reason = worth.judge(seen).reason
    assert reason
    assert "_" not in reason
    assert reason == reason.strip()


def test_HV03_the_simulation_counts_the_runs_since_a_try_as_the_code_does() -> None:
    """The run that tried is not one of the runs waited for: tries at the 2nd and 4th time."""
    job = bench.Job(30_000, None, ((1.0, False, False),) * 4)
    assert bench.spend(job, "rule", (1, 1, 5)) == 4 * 30_000 + 2 * 30_000


def test_HV03_a_job_done_once_costs_no_script_under_the_rule() -> None:
    once = bench.Job(30_000, None, ((1.0, True, False),))
    assert bench.spend(once, "rule", NUMBERS) == 30_000
    assert bench.spend(once, "at once, limited", NUMBERS) == 60_000


def test_HV03_the_published_results_are_those_of_the_code() -> None:
    stored = json.loads(STORED.read_text("utf-8"))
    numbers = {"often": worth.OFTEN, "wait": worth.WAIT, "give_up": worth.GIVE_UP}
    assert stored["numbers"] == numbers
    first = stored["test"][0]
    assert bench.run(first["seed"], NUMBERS, jobs=stored["jobs"]) == first["spent"]
    assert bench.verdict(stored["test"])["use_rule"] is stored["use_rule"] is True
