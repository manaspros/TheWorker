"""HD07: a check proves this run. What an earlier run of the same work left does not count."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Act, Clock, Fake, check_rules, make, python, writes
from test_schedules import runs, schedule

from theworker_harness.core import jobs, reward, schedules, tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import CommandCheck, Contract, FileCheck, RunRequest

pytest_plugins = ("core_fixtures",)

ANSWER = Contract(checks=[FileCheck(path="answer.txt", contains="dinner")])
NOTHING: Act = lambda request: "I am done."  # noqa: E731
OLD = "Not checked: answer.txt is still the one from an earlier run. This run did not write it."


def reads(workspace: Path) -> Contract:
    """A command whose own script reads the answer, from outside the folder of the agent."""
    script = workspace.parent / "look.py"
    script.write_text(
        "import pathlib, sys\n"
        "folder = pathlib.Path(sys.argv[1])\n"
        "sys.exit('dinner' not in (folder / 'answer.txt').read_text())\n",
        "utf-8",
    )
    return Contract(checks=[CommandCheck(argv=[sys.executable, str(script), str(workspace)])])


async def day(home: Home, clock: Clock, act: Act) -> Fake:
    engine = Fake(act)
    clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)
    await tick.tick(home, {"fake": engine})
    check_rules(home)
    return engine


def last(home: Home, schedule_id: str) -> tasks.Task:
    return runs(home, schedule_id)[-1]


def told(home: Home, task_id: str) -> str:
    return tasks.proofs(home, "local", task_id)[-1].results[0].detail


@pytest.mark.parametrize("by_command", [False, True])
async def test_HD07_a_run_that_does_nothing_is_not_done_by_the_last_answer(
    home: Home, workspace: Path, clock: Clock, by_command: bool
) -> None:
    contract = reads(workspace) if by_command else ANSWER
    every_day = schedule(home, workspace, contract=contract)
    await day(home, clock, writes("answer.txt", "dinner 1"))
    assert last(home, every_day).status == "done"

    engine = await day(home, clock, NOTHING)
    second = last(home, every_day)
    assert len(engine.requests) >= 1
    assert "answer.txt" in engine.requests[0].prompt.split("an earlier run")[1], "it is told before"
    assert second.status != "done"
    assert told(home, second.id).startswith(OLD)
    assert schedules.history(home, "local", every_day)[0].proven is not True
    assert (workspace / "answer.txt").read_text() == "dinner 1", "nobody's file is touched"
    if by_command:  # what a command reads is a guess, so the person is asked
        assert (second.status, second.waiting_kind) == ("waiting_on", "person")
        assert (second.waiting_on or "").startswith(OLD)
        assert schedules.history(home, "local", every_day)[0].judgement == "awaited"


@pytest.mark.parametrize("by_command", [False, True])
@pytest.mark.parametrize("text", ["dinner 1", "dinner 2"])
async def test_HD07_an_answer_that_is_written_again_counts_also_if_it_is_the_same(
    home: Home, workspace: Path, clock: Clock, by_command: bool, text: str
) -> None:
    contract = reads(workspace) if by_command else ANSWER
    every_day = schedule(home, workspace, contract=contract)
    await day(home, clock, writes("answer.txt", "dinner 1"))
    for _ in range(2):
        await day(home, clock, writes("answer.txt", text))
        assert last(home, every_day).status == "done"
        newest = schedules.history(home, "local", every_day)[0]
        assert newest.proven is True, newest.text


async def test_HD07_the_next_try_hears_why_and_can_put_it_right(
    home: Home, workspace: Path, clock: Clock
) -> None:
    every_day = schedule(home, workspace, contract=ANSWER)
    await day(home, clock, writes("answer.txt", "dinner"))
    await day(home, clock, NOTHING)
    clock.move(hours=2)
    engine = Fake(writes("answer.txt", "dinner"))
    await tick.tick(home, {"fake": engine})
    assert OLD in engine.requests[0].prompt
    assert last(home, every_day).status == "done"


async def test_HD07_run_now_is_a_repeat_too(home: Home, workspace: Path, clock: Clock) -> None:
    every_day = schedule(home, workspace, contract=ANSWER)
    await day(home, clock, writes("answer.txt", "dinner"))
    again = schedules.run_once(home, "local", every_day)
    await tick.tick(home, {"fake": Fake(NOTHING)})
    assert tasks.get(home, "local", again).status != "done"


async def test_HD07_the_same_task_given_again_is_a_repeat(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """As the first run of a schedule that was made from a finished task."""
    for act, status in ((writes("answer.txt", "dinner"), "done"), (NOTHING, "waiting_wake")):
        task_id = make(home, workspace, contract=ANSWER)
        await tick.tick(home, {"fake": Fake(act)})
        assert tasks.get(home, "local", task_id).status == status


async def test_HD07_another_task_in_the_folder_may_use_what_was_made(
    home: Home, workspace: Path
) -> None:
    make(home, workspace, contract=ANSWER)
    await tick.tick(home, {"fake": Fake(writes("answer.txt", "dinner"))})
    other = tasks.create(
        home, "local", "Look at the answer", workspace, contract=ANSWER, access="workspace_write"
    )
    await tick.tick(home, {"fake": Fake(NOTHING)})
    assert tasks.get(home, "local", other).status == "done"


async def test_HD07_a_file_of_the_person_need_not_be_written(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "rules.txt").write_text("dinner for two", "utf-8")
    both = Contract(checks=[FileCheck(path="rules.txt"), FileCheck(path="answer.txt")])
    every_day = schedule(home, workspace, contract=both)
    for _ in range(3):
        await day(home, clock, writes("answer.txt", "dinner"))
        assert last(home, every_day).status == "done"


async def test_HD07_a_check_about_a_state_still_passes_and_the_history_is_honest(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The tests stay green. The first night something was mended, the second there was nothing."""
    good = python("import work; raise SystemExit(work.answer != 42)")
    (workspace / "work.py").write_text("answer = 1", "utf-8")
    every_day = schedule(home, workspace, contract=Contract(checks=[good]))
    await day(home, clock, writes("work.py", "answer = 42"))
    assert schedules.history(home, "local", every_day)[0].proven is True
    await day(home, clock, NOTHING)
    assert last(home, every_day).status == "done", "an honest night fails"
    newest = schedules.history(home, "local", every_day)[0]
    assert newest.proven is None
    assert "not checked: its checks passed before this run too" in newest.text


async def test_HD07_a_command_that_failed_before_shows_the_change_by_itself(
    home: Home, workspace: Path, clock: Clock
) -> None:
    code = "raise SystemExit(open('answer.txt').read() != open('wanted.txt').read())"
    contract = Contract(checks=[python(code)])
    every_day = schedule(home, workspace, contract=contract)
    (workspace / "wanted.txt").write_text("dinner", "utf-8")
    await day(home, clock, writes("answer.txt", "dinner"))
    (workspace / "wanted.txt").write_text("lunch", "utf-8")
    await day(home, clock, writes("answer.txt", "lunch"))
    (workspace / "wanted.txt").write_text("brunch", "utf-8")

    def mend(request: RunRequest) -> str:
        (request.cwd / "wanted.txt").write_text("lunch", "utf-8")
        return "done"

    await day(home, clock, mend)
    assert last(home, every_day).status == "done"


async def test_HD07_what_the_check_writes_itself_is_not_the_work_of_the_run(
    home: Home, workspace: Path, clock: Clock
) -> None:
    code = "p = 'answer.txt'; t = open(p).read(); open(p, 'w').write(t)"
    every_day = schedule(home, workspace, contract=Contract(checks=[python(code)]))
    await day(home, clock, writes("answer.txt", "dinner"))
    assert last(home, every_day).status == "done"
    await day(home, clock, NOTHING)
    second = last(home, every_day)
    assert second.status == "waiting_on"
    assert told(home, second.id).startswith(OLD)


async def test_HD07_an_old_time_on_a_new_file_does_not_hide_it(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    """`copy` on Windows keeps the time of the file that it copies."""
    template = tmp_path / "template.txt"
    template.write_text("dinner as always", "utf-8")
    os.utime(template, (1_000_000_000, 1_000_000_000))

    def copies(request: RunRequest) -> str:
        shutil.copy2(template, request.cwd / "answer.txt")
        return "done"

    every_day = schedule(home, workspace, contract=ANSWER)
    await day(home, clock, writes("answer.txt", "dinner"))
    await day(home, clock, copies)
    assert last(home, every_day).status == "done"


async def test_HD07_the_person_can_say_that_the_old_result_counts(
    home: Home, workspace: Path, clock: Clock
) -> None:
    every_day = schedule(home, workspace, contract=reads(workspace))
    await day(home, clock, writes("answer.txt", "dinner"))
    await day(home, clock, NOTHING)
    second = last(home, every_day)
    tasks.confirm_done(home, "local", second.id, True)
    engine = Fake(NOTHING)
    await tick.tick(home, {"fake": engine})
    assert engine.requests == []
    assert last(home, every_day).status == "done"
    assert told(home, second.id).startswith("You confirmed it.")


async def test_HD07_an_unanswered_one_does_not_stop_the_schedule(
    home: Home, workspace: Path, clock: Clock
) -> None:
    every_day = schedule(home, workspace, contract=reads(workspace))
    await day(home, clock, writes("answer.txt", "dinner"))
    await day(home, clock, NOTHING)
    await day(home, clock, writes("answer.txt", "dinner"))
    assert len(runs(home, every_day)) == 3
    assert last(home, every_day).status == "done"


async def test_HD07_a_day_without_work_earns_the_engine_nothing(
    home: Home, workspace: Path, clock: Clock
) -> None:
    schedule(home, workspace, contract=ANSWER)
    await day(home, clock, writes("answer.txt", "dinner"))
    await day(home, clock, NOTHING)
    assert sum(c.passed for c in reward.counts(home.db, "general")) == 1


async def test_HD07_a_job_whose_program_leaves_the_old_report_failed(
    home: Home, workspace: Path, clock: Clock
) -> None:
    script = workspace / "report.py"
    script.write_text(
        "import pathlib\n"
        "if pathlib.Path('on').exists(): pathlib.Path('report.txt').write_text('x')\n",
        "utf-8",
    )
    (workspace / "on").touch()
    report = [FileCheck(path="report.txt")]
    every_day = jobs.create(
        home,
        "local",
        "Weekly report",
        workspace,
        jobs.contract(workspace, [[sys.executable, "report.py"]], extra=report),
        jobs.settings(1),
        rule="FREQ=DAILY;BYHOUR=9",
    )
    await day(home, clock, NOTHING)
    await day(home, clock, NOTHING)
    assert [r.status for r in runs(home, every_day)] == ["done", "done"]
    (workspace / "on").unlink()
    await day(home, clock, NOTHING)
    third = last(home, every_day)
    assert third.engine == jobs.JOB
    assert third.status == "failed"
    results = tasks.proofs(home, "local", third.id)[-1].results
    assert results[-1].detail.startswith("Not checked: report.txt is still the one from an earlier")


def lead(link: Path, to: Path) -> None:
    if sys.platform == "win32":
        made = ["cmd", "/c", "mklink", "/J", str(link), str(to)]
        subprocess.run(made, check=True, capture_output=True)
    else:
        link.symlink_to(to)


@pytest.mark.parametrize("by_command", [False, True])
async def test_HD07_a_link_counts_if_it_leads_to_a_new_result_and_only_then(
    home: Home, workspace: Path, clock: Clock, by_command: bool
) -> None:
    """Each day has its folder, and `out` leads to the one of today."""
    check = (
        CommandCheck(argv=[sys.executable, "-c", "open('out/answer.txt').read()"])
        if by_command
        else FileCheck(path="out/answer.txt", contains="dinner")
    )
    every_day = schedule(home, workspace, contract=Contract(checks=[check]))

    def today(name: str, *, write: bool) -> Act:
        def act(request: RunRequest) -> str:
            folder, out = request.cwd / name, request.cwd / "out"
            if write:
                folder.mkdir()
                (folder / "answer.txt").write_text("dinner")
            if out.is_symlink():
                out.unlink()
            elif out.exists():
                out.rmdir()  # the link, not what it leads to
            lead(out, folder)
            return "Done."

        return act

    for name in ("monday", "tuesday"):
        await day(home, clock, today(name, write=True))
        assert schedules.history(home, "local", every_day)[0].proven is True, name
    await day(home, clock, today("monday", write=False))
    assert last(home, every_day).status != "done"
    assert told(home, last(home, every_day).id).startswith("Not checked: ")


async def test_HD07_two_files_that_a_command_names_in_full_are_two_results(
    home: Home, workspace: Path, clock: Clock
) -> None:
    code = "open('a/answer.txt').read(), open('b/answer.txt').read()"
    contract = Contract(checks=[CommandCheck(argv=[sys.executable, "-c", code])])
    every_day = schedule(home, workspace, contract=contract)
    for name in ("a", "b"):
        (workspace / name).mkdir()

    def both(request: RunRequest) -> str:
        for name in ("a", "b"):
            (request.cwd / name / "answer.txt").write_text("dinner")
        return "Done."

    await day(home, clock, both)
    assert last(home, every_day).status == "done"
    await day(home, clock, writes("a/answer.txt", "dinner"))
    said = told(home, last(home, every_day).id)
    assert said.startswith("Not checked: b/answer.txt is still the one from an earlier run."), said
