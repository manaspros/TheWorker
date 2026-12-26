"""`--class`, and `worker models`: which model does what here, and trying a cheaper one first."""

from __future__ import annotations

import pytest
from cli_support import Run

from theworker_harness.core import tasks, tick
from theworker_harness.home import Home

pytest_plugins = ("cli_fixtures",)


def classes(home: Home) -> list[str]:
    return [t.task_class for t in tasks.list_(home, home.owner)]


def test_a_task_and_a_schedule_get_a_class(cli: Run, home: Home) -> None:
    code, out = cli("do", "Fix it", "--class", "Code", "--detach")
    assert code in (0, 4), out
    assert "kind of work: code" in out
    code, out = cli("schedule", "add", "Sort it", "--every", "day 9am", "--class", "code")
    assert code == 0, out
    assert classes(home) == ["code", "code"]
    cli("do", "Something", "--detach")
    assert classes(home)[0] == "general"


async def test_each_time_of_a_schedule_has_its_class(cli: Run, home: Home) -> None:
    cli("schedule", "add", "Sort it", "--every", "day 9am", "--class", "code")
    (plan,) = tasks.list_(home, home.owner)
    tasks.wake_now(home, home.owner, plan.id)
    tick.claim_next(home, {}, "w", set())
    assert classes(home) == ["code", "code"]


@pytest.mark.parametrize("name", ["", "two\nlines", "x" * 41, "<b>"])
def test_a_class_is_a_short_name(cli: Run, home: Home, name: str) -> None:
    code, out = cli("do", "Fix it", "--class", name, "--detach")
    assert code != 0
    assert "kind of work" in out
    assert classes(home) == []


def test_a_job_has_no_class(cli: Run, home: Home) -> None:
    code, out = cli("do", "Copy it", "--run", "python -V", "--class", "code")
    assert code == 2
    assert "--class does not go with --run" in out
