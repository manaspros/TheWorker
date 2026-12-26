"""`--class`, and `worker models`: which model does what here, and trying a cheaper one first."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.cli import models as command
from theworker_harness.core import choices, models, tasks, tick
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
    assert "yes: 0 of 4 ended tasks" in out
    assert "no: 4, because a command or a file did not decide alone" in out
    shown = json.loads(cli("models", "--json")[1])
    assert [x["tried"] for x in shown["lines"]] == [3, 1]


# --- A cheaper model first ------------------------------------------------------------------------


@pytest.fixture
def claude(cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    home.config_file.write_text('[engines.claude]\nmodel = "opus"\n', "utf-8")
    monkeypatch.setattr(command, "ready", lambda home: ["claude"])


def states(home: Home) -> list[str]:
    return [c.status for c in choices.all_(home.db.read(), home.owner)]


FIRST = ("models", "first", "claude/haiku", "--class", "code")


@pytest.mark.usefixtures("claude")
def test_HF03_the_command_shows_all_of_it_before_it_begins(
    cli: Run, home: Home, workspace: Path
) -> None:
    code, out = cli(*FIRST, "--max-usd", "0.5")
    assert code == 3
    for part in ("claude/haiku", "claude/opus", "'code'", str(workspace), "$0.50", "sign-in"):
        assert part in out
    assert "Nothing was changed" in out
    assert states(home) == []
    code, out = cli(*FIRST, "--max-usd", "0.5", "--yes")
    assert (code, states(home)) == (0, ["yes"])
    short = re.search(r"worker models stop (\w+)", out)
    assert short is not None
    code, out = cli("models")
    assert "claude/haiku tries first, before claude/opus" in out
    assert "not enough yet" in out
    code, out = cli("models", "stop", short[1])
    assert (code, states(home)) == (0, ["stopped"])
    assert "does this work again" in out
    assert "does not try first any more" in cli("models")[1]


@pytest.mark.usefixtures("claude")
def test_HF03_a_run_cannot_begin_it(cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    code, out = cli(*FIRST, "--max-usd", "1", "--yes")
    assert (code, states(home)) == (1, [])
    assert "Only a person" in out


@pytest.mark.usefixtures("claude")
def test_the_command_says_what_is_missing(cli: Run) -> None:
    assert "Say how much it may lose" in cli(*FIRST)[1]
    assert "for example claude/haiku" in cli("models", "first", "haiku")[1]
    for wrong in ("0", "-1", "nan", "inf"):
        assert cli(*FIRST, "--max-usd", wrong)[0] == 2
    assert cli("models", "stop", "nothing")[0] == 1


@pytest.mark.usefixtures("claude")
def test_a_suggestion_is_shown_with_its_yes_and_no(cli: Run, home: Home, workspace: Path) -> None:
    terms = choices.terms(
        home, "local", "claude", "haiku", "code", workspace, ["claude"], choices.Limit("tries", 3)
    )
    for word, after in (("no", "no"), ("yes", "yes")):
        with home.db.tx() as tx:
            made = choices.add(tx, home, "local", terms, "suggested", "This is no proof.")
        short = made.removeprefix("choice_")[:6]
        _, out = cli("models")
        assert "claude/haiku could try first" in out
        assert "This is no proof." in out
        assert f"worker models yes {short}" in out
        if word == "yes":
            assert cli("models", "yes", short)[0] == 3
            assert states(home)[0] == "suggested"
        code, out = cli("models", word, short, *(["--yes"] if word == "yes" else []))
        assert (code, states(home)[0]) == (0, after)


@pytest.mark.usefixtures("claude")
def test_the_list_of_models_that_may_be_suggested(cli: Run, home: Home) -> None:
    code, out = cli("models", "add", "claude/haiku", "--price", "1", "0.1", "5")
    assert code == 0
    assert "does not start by itself" in out
    assert [m.label for m in models.listed(home)] == ["claude/haiku"]
    assert models.price(home, models.listed(home)[0]) == models.Price(1, 0.1, 5)
    assert "never suggested" in cli("models", "add", "codex/mini")[1]
    assert "Add it there" in cli("models", "add", "native/x")[1]
    assert cli("models", "add", "claude/x", "--price", "1", "-1", "5")[0] == 2
    assert cli("models", "forget", "claude/haiku")[0] == 0
    assert cli("models", "forget", "claude/haiku")[0] == 1
    assert models.listed(home) == []
