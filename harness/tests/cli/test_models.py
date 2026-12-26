"""`--class`, and `worker models`: which model does what here, and trying a cheaper one first."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import Capabilities, Finished, Started, Usage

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


# --- worker models --------------------------------------------------------------------------------


def done_by(home: Home, folder: Path, said: str | None, passed: bool, cost: int | None) -> str:
    """A first try as the harness stores it."""
    task_id = tasks.create(home, home.owner, "Do it", folder, task_class="code")
    claim = tick.claim_next(home, {"say": Capabilities("say", True)}, "w", set())
    assert claim is not None
    tick._note_start(home, claim, Started("s", said))
    tick.finish(home, claim, Finished("ok", "", Usage(1000, 0, 100), cost), None)
    tasks.confirm_done(home, home.owner, task_id, passed)
    if not passed:
        tasks.cancel(home, home.owner, task_id)
    return task_id


def test_an_empty_table_says_what_fills_it(cli: Run) -> None:
    code, out = cli("models")
    assert code == 0
    assert "Nothing is counted yet" in out


def test_HF06_the_table_has_the_failed_tries_and_says_when_it_is_too_early(
    cli: Run, home: Home, workspace: Path
) -> None:
    for passed in (True, True, False):
        done_by(home, workspace, "big-1", passed, 300_000)
    done_by(home, workspace, "odd-1", True, None)
    code, out = cli("models")
    assert code == 0
    assert "Kind of work: code" in out
    assert str(workspace) in out
    big, odd = (
        next(x for x in out.splitlines() if x.startswith(f"say/{n}")) for n in ("big", "odd")
    )
    assert re.split(r"\s{2,}", big) == ["say/big-1", "2 of 3", "none", "$0.45", "$0.30"]
    assert re.split(r"\s{2,}", odd) == ["say/odd-1", "1 of 1", "none", "unknown", "$0.00"]
    assert "Under 20 first tries nothing can be concluded" in out
    shown = json.loads(cli("models", "--json")[1])
    assert [x["tried"] for x in shown["lines"]] == [3, 1]
