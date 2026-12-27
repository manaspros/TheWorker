"""`worker schedule` (docs/SCHEDULER.md)."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from theworker_harness.core import clock, pauses, schedules, tasks, watches, when
from theworker_harness.home import Home
from theworker_harness.types import Finished, ToolContext

Run = Callable[..., tuple[int, str]]
pytest_plugins = ("cli_fixtures",)
ZONE = "Asia/Kolkata (UTC+05:30)"


def made(out: str) -> str:
    found = re.search(r"Schedule (task_\w{8}) in ", out)
    assert found, out
    return found[1]


def add(cli: Run, *more: str, every: str = "weekday 9am", goal: str = "Sort the inbox") -> str:
    code, out = cli("schedule", "add", goal, "--every", every, *more)
    assert code == 0, out
    return made(out)


def nobody_runs_ticks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "theworker_harness.cli.render.nothing_will_wake_it",
        lambda home: (
            "Nothing on this computer starts due work yet, so this will not continue by itself."
        ),
    )


def test_HP01_add_and_list_name_the_next_exact_times_and_the_zone(cli: Run) -> None:
    code, out = cli("schedule")
    assert code == 0
    assert "No schedules yet" in out
    code, out = cli("schedule", "add", "Sort the inbox", "--every", "day 9am")
    assert code == 0, out
    assert "Scheduled every day at 09:00 (Asia/Kolkata)." in out
    assert len(re.findall(rf"09:00 {re.escape(ZONE)}", out)) >= 3
    code, listed = cli("schedule", "list")
    assert made(out) in listed
    assert "every day at 09:00" in listed
    assert ZONE in listed
    assert "it has not run yet" in listed
    assert "in 7 days: no tokens" in listed


def test_HP01_show_history_edit_pause_resume_run_and_remove(cli: Run, home: Home) -> None:
    name = add(cli, "--file-check", "done.txt", every="day 9am")
    code, out = cli("schedule", "show", name)
    assert code == 0
    assert "done when file done.txt exists" in out
    assert out.count(ZONE) == 5
    code, out = cli("schedule", "edit", name, "--every", "monday 8am")
    assert code == 0
    assert "every Monday at 08:00" in out
    assert f"08:00 {ZONE}" in out
    code, out = cli("schedule", "pause", name)
    assert code == 0
    assert "Paused." in out
    assert "Next when it goes on" in out
    assert ZONE in out
    assert "paused" in cli("schedule")[1]
    assert "paused" in cli("tasks")[1]
    assert "Paused" in cli("next")[1]
    code, out = cli("schedule", "resume", name)
    assert code == 0
    assert "It goes on." in out
    assert f"08:00 {ZONE}" in out
    code, out = cli("schedule", "pause", name, "--until", "in 3h")
    assert code == 0
    assert "starts again by itself" in out
    assert ZONE in out
    code, out = cli("schedule", "run", name)
    assert "Running it once now" in out, out
    assert "Not done" in out, out
    code, history = cli("schedule", "history", name)
    for part in ("You started it.", "You paused it until", "You resumed it.", "Monday at 08:00"):
        assert part in history, history
    code, out = cli("schedule", "remove", name)
    assert code == 0
    assert "will not run again" in out
    assert "No schedules yet" in cli("schedule")[1]
    assert "You started it." in cli("schedule", "history", name)[1]
    code, out = cli("schedule", "show", "zzzz")
    assert code != 0


def test_HP01_do_every_is_the_same_thing_and_next_and_tasks_agree(cli: Run, home: Home) -> None:
    code, out = cli("do", "Sort the inbox", "--every", "weekday 9am", "--file-check", "done.txt")
    assert code == 4, out
    first = made(out)
    second = add(cli, "--file-check", "done.txt")
    rows = [s for s in schedules.list_(home, home.owner)]
    assert {schedules.short(s.task.id) for s in rows} == {first, second}
    one, two = rows
    assert (one.rule.split()[1], one.tz, one.next, one.task.contract) == (
        two.rule.split()[1],
        two.tz,
        two.next,
        two.task.contract,
    )
    wakes = json.loads(cli("next", "--json")[1])
    assert {w["due_at"][:16] for w in wakes} == {f"{one.next[0]:%Y-%m-%d %H:%M}"}
    assert cli("tasks")[1].count("scheduled") == 2


@pytest.mark.parametrize(
    ("start", "words", "offsets"),
    [
        (datetime(2027, 3, 26, 12, tzinfo=UTC), "day 9am", ["+00:00", "+01:00"]),
        (datetime(2027, 10, 29, 12, tzinfo=UTC), "day 9am", ["+01:00", "+00:00"]),
    ],
)
def test_HP01_preview_shows_five_exact_times_across_a_clock_change(
    cli: Run, monkeypatch: pytest.MonkeyPatch, start: datetime, words: str, offsets: list[str]
) -> None:
    monkeypatch.setenv("TZ", "Europe/London")
    with clock.use(lambda: start):
        code, out = cli("schedule", "preview", words)
    assert code == 0, out
    times = re.findall(r"09:00 Europe/London \(UTC([+-]\d\d:\d\d)\)", out)
    assert len(times) == 5
    assert list(dict.fromkeys(times)) == offsets


def test_HP01_preview_reads_monthly_words_and_refuses_unclear_ones(cli: Run) -> None:
    with clock.use(lambda: datetime(2027, 1, 4, tzinfo=UTC)):
        code, out = cli("schedule", "preview", "last friday 5pm")
    assert code == 0, out
    assert "Every last Friday of the month at 17:00" in out, out
    dates = re.findall(r"Fri (\d+) (\w{3}) 2027 17:00", out)
    assert dates == [("29", "Jan"), ("26", "Feb"), ("26", "Mar"), ("30", "Apr"), ("28", "May")]
    code, out = cli("schedule", "preview", "friday at 5")
    assert (code == 2 and "am or pm" in out.lower()) or "morning or evening" in out, out


@pytest.mark.parametrize(
    ("words", "back"),
    [
        ("first monday 9am", "every first Monday of the month at 09:00"),
        ("last day 18:00", "every last day of the month at 18:00"),
    ],
)
def test_monthly_words(words: str, back: str) -> None:
    assert when.describe_rule(when.parse_every(words)) == back


def test_HP05_add_and_the_list_say_first_that_nothing_runs_due_work(
    cli: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    nobody_runs_ticks(monkeypatch)
    for argv in (
        ("schedule", "add", "Sort", "--every", "day 9am"),
        ("do", "Sort", "--every", "day 9am"),
        ("schedule",),
    ):
        code, out = cli(*argv)
        assert code == (4 if argv[0] == "do" else 0), out
        what = "no schedule runs" if argv == ("schedule",) else "this schedule will not run"
        assert out.startswith(f"Nothing on this computer starts due work yet, so {what}"), out
        assert "tick" not in out.lower().replace("worker tick", "")
        assert out.count("Nothing on this computer") == 1


def test_HP01_add_takes_a_watch_and_limits_for_a_day(cli: Run, home: Home, workspace: Path) -> None:
    (workspace / "prices.html").write_text("1", "utf-8")
    name = add(cli, "--if-changed", "prices.html", "--day-tokens", "5000", every="30m")
    (found,) = schedules.list_(home, home.owner)
    assert found.watch
    assert found.watch.text == "the files prices.html"
    assert found.task.limits.day_tokens == 5000
    assert "at most 5,000 tokens" in cli("schedule", "show", name)[1]
    code, out = cli("schedule", "edit", name, "--if-changed", "https://example.org/prices")
    assert code == 0, out
    assert "https://example.org/prices" in out, out


def test_HP01_a_watch_that_is_refused_leaves_no_schedule(cli: Run, home: Home) -> None:
    code, out = cli("schedule", "add", "x", "--every", "1h", "--unless-checks-pass")
    assert code != 0, out
    assert "Only you can check" in out, out
    assert schedules.list_(home, home.owner) == []
    code, out = cli("schedule", "add", "x", "--every", "1h", "--day-tokens", "0")
    assert code == 2, out


def test_HP04_approve_shows_what_was_proposed_and_starts_it(
    cli: Run, home: Home, workspace: Path
) -> None:
    check = f"{Path(sys.executable).as_posix()} -c pass"
    code, out = cli("do", "Look after it", "--at", "tomorrow 9am", "--check", check)
    assert code == 4, out
    (maker,) = tasks.list_(home, home.owner)
    context = ToolContext("run_x", home.owner, workspace, maker.access, task_id=maker.id)
    proposed = schedules.propose(
        home,
        context,
        goal="Check the prices",
        rule=when.parse_every("day 7am"),
        tz="Asia/Kolkata",
        checks=maker.contract,
    )
    name = schedules.short(proposed)
    listed = cli("schedule")[1]
    assert "proposed" in listed
    assert f"worker approve {name}" in listed
    code, out = cli("schedule", "show", name)
    for part in (
        "A new schedule: Check the prices",
        "every day at 07:00",
        "Done when",
        "read only",
    ):
        assert part in out, out
    assert out.count("next: ") == 3
    assert ZONE in out
    code, out = cli("approve", name)
    assert code == 0, out
    assert "Check the prices" in out, out
    assert f"07:00 {ZONE}" in out, out
    assert schedules.get(home, home.owner, proposed).state == "on"
    assert watches.get(home, home.owner, proposed) is None


def test_doctor_shows_the_use_the_cap_and_a_paused_engine(cli: Run, home: Home) -> None:
    code, out = cli("doctor")
    assert "Use in the last 7 days:" in out, out
    assert "No cap for a day. Set one: worker caps --day-tokens N" in out
    code, out = cli("caps", "--day-tokens", "1000", "--day-usd", "2")
    assert code == 0, out
    assert "1,000 tokens and $2.00" in out
    code, out = cli("caps", "--day-usd", "none")
    assert "Cap for a day: 1,000 tokens," in out, out
    assert "No cap for a day" in cli("caps", "--off")[1]
    assert cli("caps", "--day-tokens", "0")[0] == 1

    code, out = cli("retry", "say")
    assert code == 1, out
    assert "say is not paused" in out
    finished = Finished("error", "", error="overloaded", stopped="down")
    with home.db.tx() as tx:
        pauses.refused(tx, home.owner, "say", finished)
    code, out = cli("doctor")
    assert "say does not answer" in out, out
    assert "overloaded" in out
    assert "worker retry say" in out
    code, out = cli("retry", "say")
    assert code == 0, out


def test_limits_takes_a_cap_for_a_day_on_a_schedule(cli: Run, home: Home) -> None:
    name = add(cli, "--file-check", "done.txt")
    code, out = cli("limits", name, "--day-tokens", "700")
    assert code == 0, out
    (found,) = schedules.list_(home, home.owner)
    assert found.task.limits.day_tokens == 700
    assert cli("limits", name, "--day-tokens", "none")[0] == 0
    assert schedules.list_(home, home.owner)[0].task.limits.day_tokens is None


def test_HP07_the_newest_result_comes_first_with_the_number_not_judged(
    cli: Run, home: Home
) -> None:
    name = add(cli, every="day 9am")
    for _ in range(3):
        code, out = cli("schedule", "run", name)
        assert code == 3, out
    listed = cli("schedule")[1]
    assert "it said: All done." in listed, listed
    assert "2 older results were not judged" in listed
    assert "worker confirm" in listed
    assert "stands still" not in listed
    shown = cli("schedule", "show", name)[1]
    assert "Last results, newest first:" in shown
    assert "It said:" in shown
    assert cli("tasks")[1].count("not judged") == 2
    found = json.loads(cli("schedule", "list", "--json")[1])
    assert (found[0]["not_judged"], found[0]["last"]["judgement"]) == (2, "awaited")
    old = json.loads(cli("schedule", "history", name, "--json")[1])[-1]
    assert (old["judgement"], old["result"].strip()) == ("not judged", "All done.")
    assert "Not judged" in cli("show", old["occurrence_id"])[1]
    assert "All done." in cli("log", old["occurrence_id"])[1]


def test_HP01_show_as_json(cli: Run) -> None:
    name = add(cli)
    found = json.loads(cli("schedule", "show", name, "--json")[1])
    assert (found["tz"], found["state"], found["runs"]) == ("Asia/Kolkata", "on", [])
    assert len(found["next"]) == 5


def test_HP01_a_watched_schedule_says_whether_it_also_starts_once_a_day(
    cli: Run, home: Home, workspace: Path
) -> None:
    (workspace / "a.txt").write_text("1", "utf-8")
    code, out = cli("schedule", "add", "x", "--every", "30m", "--if-changed", "a.txt")
    assert "also starts once a day without a change" in out, out
    assert "first on" not in out
    name = made(out)
    code, out = cli("schedule", "edit", name, "--only-on-change")
    assert code == 0, out
    assert "Only a change starts it." in out
    code, out = cli(
        "schedule", "add", "y", "--every", "1h", "--if-changed", "a.txt", "--only-on-change"
    )
    assert "Only a change starts it." in out, out
    assert [s.watch.full_every for s in schedules.list_(home, home.owner) if s.watch] == [None] * 2
    code, out = cli("schedule", "add", "z", "--every", "1h", "--only-on-change")
    assert code == 2, out


def test_HP03_tokens_that_were_not_reported_are_not_shown_as_none(cli: Run, home: Home) -> None:
    name = add(cli, "--file-check", "done.txt", every="day 9am")

    def run_once() -> str:
        out = cli("schedule", "run", name)[1]
        assert "Running it once now" in out, out
        (whole,) = schedules.list_(home, home.owner)
        (newest,) = tasks.list_(home, home.owner, open_only=True, parent_id=whole.task.id)
        assert cli("cancel", newest.id)[0] == 0
        return newest.id

    def unreported(which: str = "") -> None:
        usage = json.dumps({"input_tokens": 0, "output_tokens": 0, "known": False})
        with home.db.tx() as tx:
            tx.execute(
                "UPDATE runs SET usage = ?, cost_microusd = NULL WHERE task_id LIKE ?",
                (usage, f"{which}%"),
            )

    first = run_once()
    unreported()
    assert "in 7 days: tokens not reported" in cli("schedule")[1]
    for words in (cli("schedule", "show", name)[1], cli("schedule", "history", name)[1]):
        assert "tokens not reported" in words, words
        assert "no tokens" not in words, words
    (listed,) = json.loads(cli("schedule", "list", "--json")[1])
    assert (listed["tokens_7d"], listed["microusd_7d"]) == (None, None)
    assert (listed["last"]["tokens"], listed["last"]["microusd"]) == (None, None)
    stored = json.loads(cli("show", first, "--json")[1])["runs"][0]
    assert stored["usage"]["input_tokens"] is None
    assert stored["usage"]["output_tokens"] is None
    assert stored["cost_microusd"] is None
    assert "tokens not reported, cost unknown" in cli("show", first)[1]
    caps, doctor = cli("caps")[1], cli("doctor")[1]
    assert "not reported" in caps, caps
    assert "1 did not report tokens" in caps, caps
    assert "1 runs in 7 days: tokens not reported" in doctor, doctor

    others = [run_once() for _ in range(3)]
    reported = json.dumps({"input_tokens": 1000, "output_tokens": 200, "known": True})
    with home.db.tx() as tx:
        tx.execute("UPDATE runs SET usage = ? WHERE task_id = ?", (reported, first))
    for other in others:
        unreported(other)
    listed = cli("schedule")[1]
    assert "1,200 tokens, and 3 runs that did not report theirs" in listed, listed
    (found,) = json.loads(cli("schedule", "list", "--json")[1])
    assert (found["tokens_7d"], found["unreported_7d"]) == (1200, 3)


def test_HP02_a_job_edit_shows_what_will_run_and_needs_a_yes(
    cli: Run, home: Home, workspace: Path
) -> None:
    (workspace / "one.py").write_text("print('one')\n", encoding="utf-8")
    (workspace / "two.py").write_text("print('two, as shown')\n", encoding="utf-8")
    python = f'"{sys.executable}"'
    code, out = cli("schedule", "add", "Numbers", "--every", "day 9am", "--run", f"{python} one.py")
    assert code == 0, out
    (found,) = schedules.list_(home, home.owner)
    name, before = schedules.short(found.task.id), found.task.contract

    new = ("--run", f"{python} two.py", "--env", "REPORT_TOKEN", "--tell", "always")
    code, out = cli("schedule", "edit", name, *new)
    assert code == 3, out  # no terminal to say yes in
    for said in ("two.py", "print('two, as shown')", "REPORT_TOKEN", "add --yes"):
        assert said in out, said
    assert tasks.get(home, home.owner, found.task.id).contract == before

    code, out = cli("schedule", "edit", name, *new, "--every", "day 10am", "--yes")
    assert code == 0, out
    changed = schedules.get(home, home.owner, found.task.id)
    assert changed.task.contract != before
    assert changed.rule != found.rule
    code, out = cli("schedule", "show", name)
    assert "two.py" in out
    assert "REPORT_TOKEN" in out

    code, out = cli("schedule", "edit", name, "--env", "A=the-value-9141", "--yes")
    assert code != 0
    assert "the-value" not in out


def test_HP14_replaces_notes_what_the_agent_schedule_left(cli: Run, home: Home) -> None:
    name = add(cli, "--file-check", "done.txt", every="day 9am")
    code, out = cli(
        "schedule", "add", "Numbers", "--every", "day 9am", "--replaces", name,
        "--run", f'"{sys.executable}" -c pass',
    )  # fmt: skip
    assert code == 0, out
    noted = home.db.read().execute("SELECT data FROM events WHERE type = 'job.replaces'").fetchall()
    assert len(noted) == 1
    assert json.loads(noted[0]["data"])["of"].startswith(name)
