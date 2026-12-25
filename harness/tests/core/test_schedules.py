"""The scheduler (docs/SCHEDULER.md): what the command and the tool `schedule` share."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from core_support import DONE, PERSON, Clock, Fake, check_rules, make, writes

from theworker_harness.core import approvals, chat, notices, schedules, tasks, tick, watches
from theworker_harness.core.controls import EngineControls
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.toolbox import control_tools, without_change
from theworker_harness.types import (
    Contract,
    FilesLook,
    Limits,
    RunRequest,
    ToolContext,
    ToolError,
)

pytest_plugins = ("core_fixtures",)

DAILY = "FREQ=DAILY;BYHOUR=9"


def at(day: int, hour: int = 9, minute: int = 0) -> datetime:
    return datetime(2027, 1, day, hour, minute, tzinfo=UTC)


def schedule(home: Home, workspace: Path, **options: object) -> str:
    return make(home, workspace, **{"rule": DAILY, "access": "workspace_write", **options})


def runs(home: Home, task_id: str) -> list[tasks.Task]:
    return list(reversed(tasks.list_(home, "local", parent_id=task_id)))


async def days(home: Home, clock: Clock, engine: Fake, count: int) -> None:
    for _ in range(count):
        clock.now = clock.now.replace(hour=9, minute=1) + timedelta(days=1)
        await tick.tick(home, {"fake": engine})


def inside(home: Home, workspace: Path, task_id: str, **options: object) -> ToolContext:
    task = tasks.get(home, "local", task_id)
    return ToolContext("run_x", "local", workspace, task.access, task_id=task_id)


def use_tool(home: Home, context: ToolContext, **args: object) -> str:
    (tool,) = [t for t in control_tools(EngineControls(home)) if t.name == "schedule"]
    return tool.handler(context, args)


def asked(home: Home) -> list[approvals.Approval]:
    return [a for a in approvals.pending(home, "local") if a.action in schedules.ACTIONS]


# --- HP02: pause, resume, edit -------------------------------------------------------------------


async def test_HP02_a_paused_schedule_keeps_one_wake_and_starts_nothing(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake(writes("done.txt"))
    task_id = schedule(home, workspace)
    schedules.pause(home, "local", task_id)
    check_rules(home)
    await days(home, clock, engine, 40)  # past the reminder after 30 days
    check_rules(home)
    assert runs(home, task_id) == []
    assert engine.requests == []
    assert schedules.get(home, "local", task_id).state == "paused"
    assert schedules.resume(home, "local", task_id) == clock.now.replace(minute=0) + timedelta(1)
    await days(home, clock, engine, 1)
    assert len(runs(home, task_id)) == 1


async def test_HP02_a_pause_with_an_end_goes_on_at_the_right_time(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake(writes("done.txt"))
    task_id = schedule(home, workspace)
    schedules.pause(home, "local", task_id, until=at(7))  # exactly a time of the rule
    for day in (5, 6):
        clock.now = at(day, 9, 1)
        await tick.tick(home, {"fake": engine})
    assert runs(home, task_id) == []
    clock.now = at(7, 9, 1)
    await tick.tick(home, {"fake": engine})
    await tick.tick(home, {"fake": engine})
    assert schedules.get(home, "local", task_id).state == "on"
    assert len(runs(home, task_id)) == 1
    check_rules(home)


async def test_HP02_an_edit_keeps_the_history_and_applies_from_the_next_time(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake(writes("done.txt"))
    task_id = schedule(home, workspace)
    await days(home, clock, engine, 1)
    before = runs(home, task_id)
    schedules.edit(home, "local", task_id, rule="FREQ=DAILY;BYHOUR=18")
    assert runs(home, task_id) == before
    assert schedules.get(home, "local", task_id).next[0] == clock.now.replace(hour=18, minute=0)
    texts = [e.text for e in schedules.history(home, "local", task_id)]
    assert "every day at 18:00" in texts[0]
    assert "Proven done" in texts[1]
    check_rules(home)


# --- HP03: the history ----------------------------------------------------------------------------


async def test_HP03_the_history_explains_every_time(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake()  # never writes done.txt, so the first run stays open
    task_id = schedule(home, workspace, limits=Limits(max_attempts=5, min_wait_s=999_999))
    await days(home, clock, engine, 2)
    schedules.pause(home, "local", task_id)
    schedules.resume(home, "local", task_id)
    clock.now = at(20, 12)  # nothing ran due work for two weeks
    await tick.tick(home, {"fake": engine})
    entries = list(reversed(schedules.history(home, "local", task_id)))
    assert [e.kind for e in entries] == [
        "run",
        "skipped",
        "paused",
        "resumed",
        "missed",
        "skipped",
    ]
    first = entries[0]
    assert first.occurrence_id
    used = tasks.runs(home, "local", first.occurrence_id)
    assert (first.tokens, first.microusd) == (110 * len(used), 1000 * len(used))
    assert first.proven is None
    assert "Its scheduled time came." in first.text
    assert "Not proven" in first.text
    assert "still open" in entries[1].text
    assert "13 more times passed" in entries[4].text


async def test_HP03_a_look_that_starts_nothing_is_said_once_not_every_time(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "prices.txt").write_text("1", "utf-8")
    engine = Fake(writes("done.txt"))
    task_id = schedule(home, workspace, rule="FREQ=HOURLY;BYMINUTE=30")
    watches.set_watch(home, "local", task_id, FilesLook(patterns=["prices.txt"]))

    async def hours(count: int) -> None:
        for _ in range(count):
            clock.move(hours=1)
            await tick.tick(home, {"fake": engine})

    await hours(4)
    entries = schedules.history(home, "local", task_id)
    assert [e.kind for e in entries] == ["quiet", "run"]
    assert "Looked 3 times and nothing had changed" in entries[0].text
    (workspace / "prices.txt").write_text("2", "utf-8")
    await hours(1)
    newest = schedules.history(home, "local", task_id)[0]
    assert newest.kind == "run"
    assert "prices.txt" in newest.text


async def test_HP03_each_quiet_stretch_keeps_its_own_number_of_looks(
    home: Home, workspace: Path, clock: Clock
) -> None:
    prices = workspace / "prices.txt"
    prices.write_text("1", "utf-8")
    engine = Fake(writes("done.txt"))
    task_id = schedule(home, workspace, rule="FREQ=HOURLY;BYMINUTE=30")
    watches.set_watch(home, "local", task_id, FilesLook(patterns=["prices.txt"]))
    said: list[list[tuple[datetime, str]]] = []

    async def hours(count: int) -> datetime:
        for _ in range(count):
            clock.move(hours=1)
            await tick.tick(home, {"fake": engine})
        return clock.now

    def quiet() -> list[str]:
        """Newest first. What was said before about a stretch that has ended stays as it was."""
        found = [e for e in schedules.history(home, "local", task_id) if e.kind == "quiet"]
        now = [(e.at, e.text) for e in reversed(found)]
        for before in said:
            assert now[: len(before) - 1] == before[:-1]
        said.append(now)
        return [text for _, text in reversed(now)]

    def looked(count: int, last: datetime) -> str:
        when = schedules._when(last, "UTC")
        return (
            f"Looked {count} times and nothing had changed, so no engine started."
            f" The last of those looks: {when}."
        )

    once = "Looked: nothing had changed, so no engine started."
    await hours(1)  # the first look starts a run
    await hours(1)
    assert quiet() == [once]
    prices.write_text("2", "utf-8")
    await hours(1)
    assert quiet() == [once]
    second = await hours(2)
    assert quiet() == [looked(2, second), once]
    second = await hours(2)
    assert quiet() == [looked(4, second), once]
    prices.write_text("3", "utf-8")
    await hours(1)
    assert quiet() == [looked(4, second), once]
    third = await hours(3)
    assert quiet() == [looked(3, third), looked(4, second), once]
    # Another thing to watch starts the count of looks again. What was said stays.
    watches.set_watch(home, "local", task_id, FilesLook(patterns=["prices.*"]))
    assert quiet() == [looked(3, third), looked(4, second), once]
    await hours(3)
    assert quiet()[-3:] == [looked(3, third), looked(4, second), once]
    watches.remove_watch(home, "local", task_id)
    assert quiet()[-3:] == [looked(3, third), looked(4, second), once]
    assert len([e for e in schedules.history(home, "local", task_id) if e.kind == "run"]) >= 3
    check_rules(home)


async def test_HP04_only_a_run_of_a_schedule_is_offered_change(
    home: Home, workspace: Path, clock: Clock
) -> None:
    tools = control_tools(EngineControls(home))

    def actions(task_id: str) -> list[str]:
        context = inside(home, workspace, task_id)
        offered = tools if schedules.in_schedule(home, context) else without_change(tools)
        (tool,) = [t for t in offered if t.name == "schedule"]
        return list(tool.schema["properties"]["action"]["enum"])

    run_id = schedules.run_once(home, "local", schedule(home, workspace, contract=PERSON))
    assert actions(run_id) == ["propose", "list", "change"]
    assert actions(make(home, workspace, contract=PERSON)) == ["propose", "list"]


# --- HP01: run once and remove --------------------------------------------------------------------


async def test_HP01_run_once_leaves_the_plan_and_remove_ends_it(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = schedule(home, workspace)
    planned = schedules.get(home, "local", task_id).next
    run_id = schedules.run_once(home, "local", task_id)
    assert schedules.get(home, "local", task_id).next == planned
    with pytest.raises(Refused, match="still open"):
        schedules.run_once(home, "local", task_id)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, "local", run_id).status == "done"
    schedules.remove(home, "local", task_id)
    assert schedules.list_(home, "local") == []
    assert [e.kind for e in schedules.history(home, "local", task_id)] == ["run"]
    with pytest.raises(Refused):
        schedules.pause(home, "local", task_id)


# --- HP04: what an agent proposes ----------------------------------------------------------------


async def test_HP04_a_proposal_starts_nothing_until_the_yes(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake(writes("done.txt"))
    maker = make(home, workspace, contract=PERSON, limits=Limits(max_attempts=3))
    said = use_tool(
        home,
        inside(home, workspace, maker),
        action="propose",
        goal="Check the prices",
        when="day 9am",
        checks=["file:done.txt"],
    )
    assert "Nothing runs until" in said
    (request,) = asked(home)
    proposed = request.task_id
    shown = "\n".join(schedules.describe_proposal(request.action, request.payload))
    for part in ("Check the prices", "every day at 09:00", "Access: workspace write"):
        assert part in shown
    assert shown.count("next: ") == 3
    assert "file done.txt exists" in shown
    task = tasks.get(home, "local", proposed)
    assert (task.access, task.limits) == ("workspace_write", Limits(max_attempts=3))
    with pytest.raises(Refused, match="allowed"):
        tasks.wake_now(home, "local", proposed)
    for change in (schedules.pause, schedules.resume):
        with pytest.raises(Refused):
            change(home, "local", proposed)
    clock.now = at(6, 9, 1)
    await tick.tick(home, {"fake": engine})
    assert runs(home, proposed) == []
    check_rules(home)

    (request,) = asked(home)
    approvals.decide(home, "local", request.id, True)
    assert schedules.get(home, "local", proposed).state == "on"
    clock.now = at(7, 9, 1)
    await tick.tick(home, {"fake": engine})
    assert [r.status for r in runs(home, proposed)] == ["done"]
    check_rules(home)


async def test_HP04_no_answer_in_seven_days_or_a_no_ends_the_proposal(
    home: Home, workspace: Path, clock: Clock
) -> None:
    context = inside(home, workspace, make(home, workspace, contract=PERSON))
    for goal in ("first", "second"):
        use_tool(home, context, action="propose", goal=goal, when="1h")
    first, second = asked(home)
    approvals.decide(home, "local", first.id, False)
    assert tasks.get(home, "local", first.task_id).status == "cancelled"
    clock.now += timedelta(days=7, hours=1)
    engine = Fake()
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", second.task_id).status == "expired"
    assert runs(home, second.task_id) == []


async def test_HP04_at_most_three_proposals_are_open(
    home: Home, workspace: Path, clock: Clock
) -> None:
    context = inside(home, workspace, make(home, workspace, contract=PERSON))
    for number in range(3):
        use_tool(home, context, action="propose", goal=f"job {number}", when="day 9am")
    with pytest.raises(ToolError, match="3 proposals already wait"):
        use_tool(home, context, action="propose", goal="one more", when="day 9am")
    listed = use_tool(home, context, action="list")
    assert listed.count("waits for the person's yes") == 3
    approvals.decide(home, "local", asked(home)[0].id, False)
    use_tool(home, context, action="propose", goal="one more", when="day 9am")


async def test_HP04_a_change_holds_the_old_time_until_the_yes(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "inbox").mkdir()
    task_id = schedule(home, workspace, contract=PERSON)
    other = schedule(home, workspace, contract=PERSON)
    run_id = schedules.run_once(home, "local", task_id)
    context = inside(home, workspace, run_id)
    listed = use_tool(home, context, action="list")
    assert schedules.short(task_id) in listed
    assert schedules.short(other) not in listed
    said = use_tool(home, context, action="change", when="day 18:00", if_changed=["inbox/*"])
    assert "old one holds" in said
    assert schedules.get(home, "local", task_id).next[0] == at(5)
    (request,) = asked(home)
    shown = "\n".join(schedules.describe_proposal(request.action, request.payload))
    assert "every day at 18:00" in shown
    assert "inbox/*" in shown
    approvals.decide(home, "local", request.id, True)
    changed = schedules.get(home, "local", task_id)
    assert changed.next[0] == at(4, 18)
    assert changed.watch is not None
    check_rules(home)


def test_HP04_a_chat_can_propose_with_what_the_chat_has(
    home: Home, workspace: Path, clock: Clock
) -> None:
    chat_id = chat.create_chat(home, "local", workspace)
    context = ToolContext("run_x", "local", workspace, "read_only", chat_id=chat_id)
    use_tool(home, context, action="propose", goal="Look at the news", when="day 8am")
    (request,) = asked(home)
    task = tasks.get(home, "local", request.task_id)
    assert (task.access, task.status, task.limits) == ("read_only", "waiting_on", Limits())
    assert "waits for the person's yes" in use_tool(home, context, action="list")


def test_HP04_the_tool_needs_a_schedule_to_change_and_words_it_can_read(
    home: Home, workspace: Path, clock: Clock
) -> None:
    context = inside(home, workspace, make(home, workspace, contract=Contract()))
    with pytest.raises(ToolError, match="does not belong to a schedule"):
        use_tool(home, context, action="change", when="day 9am")
    with pytest.raises(ToolError, match="understand"):
        use_tool(home, context, action="propose", goal="x", when="now and then")
    with pytest.raises(ToolError, match="goal"):
        use_tool(home, context, action="propose", when="day 9am")


# --- HP06: failures ------------------------------------------------------------------------------


async def test_HP06_three_failures_for_one_reason_are_told_once_and_it_goes_on(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake()
    task_id = schedule(home, workspace, contract=DONE, limits=Limits(max_attempts=1))
    await days(home, clock, engine, 2)
    assert notices.recent(home, "local") == []
    await days(home, clock, engine, 1)
    (told,) = notices.recent(home, "local")
    assert "3 times in a row" in told.text
    assert "schedule history" in told.text
    await days(home, clock, engine, 3)
    assert len(notices.recent(home, "local")) == 1
    assert [r.status for r in runs(home, task_id)] == ["failed"] * 5 + ["waiting_on"]
    found = schedules.get(home, "local", task_id)
    assert found.state == "on"
    assert any("failed for the same reason" in w for w in found.wrong)
    check_rules(home)


# --- HP07: nobody answers -------------------------------------------------------------------------


def judged(home: Home) -> int:
    return int(home.db.read().execute("SELECT count(*) FROM rewards").fetchone()[0])


async def test_HP07_an_unanswered_run_is_replaced_and_counts_neither_way(
    home: Home, workspace: Path, clock: Clock
) -> None:
    engine = Fake(lambda request: "The price is 12.")
    task_id = schedule(home, workspace, contract=PERSON, limits=Limits(max_attempts=1))
    await days(home, clock, engine, 4)
    check_rules(home)
    made = runs(home, task_id)
    assert [r.status for r in made] == ["cancelled"] * 3 + ["waiting_on"]
    assert judged(home) == 0
    assert notices.recent(home, "local") == []  # neither failures nor standing still
    found = schedules.get(home, "local", task_id)
    assert (found.awaiting, found.not_judged) == (made[-1].id, 3)
    assert found.wrong == ()
    old = schedules.history(home, "local", task_id)[-1]
    assert (old.judgement, old.proven, old.result) == ("not judged", None, "The price is 12.")
    assert tasks.runs(home, "local", made[0].id)[0].id
    with pytest.raises(Refused, match="not judged any more"):
        tasks.confirm_done(home, "local", made[0].id, True)
    tasks.confirm_done(home, "local", made[-1].id, True)
    assert tasks.get(home, "local", made[-1].id).status == "done"
    check_rules(home)


async def test_HP07_a_question_holds_the_schedule_and_the_person_is_told_once(
    home: Home, workspace: Path, clock: Clock
) -> None:
    def asks(request: RunRequest) -> str:
        running = home.db.read().execute("SELECT id FROM tasks WHERE status = 'running'")
        tasks.ask_person(home, running.fetchone()["id"], "Which shop?")
        return "I need to know."

    task_id = schedule(home, workspace, contract=PERSON)
    await days(home, clock, Fake(asks), 4)
    check_rules(home)
    assert [r.status for r in runs(home, task_id)] == ["waiting_on"]
    (told,) = notices.recent(home, "local")
    assert "stands still" in told.text
    assert "Which shop?" in told.text
    found = schedules.get(home, "local", task_id)
    assert found.awaiting is None
    assert "It stands still" in found.wrong[0]
    assert schedules.history(home, "local", task_id)[0].kind == "skipped"


async def test_HP07_a_change_that_started_a_replaced_run_is_not_found_again(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "prices.txt").write_text("1", "utf-8")
    engine = Fake(lambda request: "Seen.")
    task_id = schedule(home, workspace, contract=PERSON, rule="FREQ=HOURLY;BYMINUTE=30")
    watches.set_watch(home, "local", task_id, FilesLook(patterns=["prices.txt"]), full_every=None)

    async def hours(count: int) -> None:
        for _ in range(count):
            clock.move(hours=1)
            await tick.tick(home, {"fake": engine})

    await hours(3)
    assert len(engine.requests) == 1  # looking goes on while the result waits, and finds nothing
    (workspace / "prices.txt").write_text("2", "utf-8")
    await hours(4)
    assert len(engine.requests) == 2
    assert [r.status for r in runs(home, task_id)] == ["cancelled", "waiting_on"]
    check_rules(home)
