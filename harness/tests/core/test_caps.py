"""Caps for a day (docs/ALWAYS-ON.md, section 4). The day is the computer's, so the clock starts at
its midnight."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest
from core_support import Clock, Fake, due, make, writes

from theworker_harness.core import caps, chat, notices, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import Finished, Limits, RunRequest, Usage

pytest_plugins = ("core_fixtures",)


@pytest.fixture(autouse=True)
def midnight(clock: Clock) -> None:
    local = clock.now.astimezone().replace(tzinfo=None, hour=0, minute=0)
    clock.now = local.astimezone(clock.now.tzinfo)


def uses(tokens: int, cost: int | None = 10, *, known: bool = True) -> Fake:
    def act(request: RunRequest) -> Finished:
        return Finished("ok", "Not yet.", Usage(tokens if known else 0, known=known), cost)

    return Fake(act)


def folder(workspace: Path, name: str) -> Path:
    made = workspace / name
    made.mkdir()
    return made


async def test_HT07_timed_work_stops_at_its_share_and_goes_on_after_midnight(
    home: Home, workspace: Path, clock: Clock
) -> None:
    caps.set_caps(home, "local", tokens=1000, microusd=None)
    task_id = make(home, folder(workspace, "a"), rule="FREQ=HOURLY;BYMINUTE=0")
    begun = clock.now
    engine = uses(300)
    engine.act = lambda request: (
        writes("done.txt")(request) and Finished("ok", "done", Usage(300), 10)
    )
    for _ in range(23):
        await tick.tick(home, {"fake": engine})
        clock.move(hours=1)
    assert len(engine.requests) == 3  # 900 of 1000: the third began at 600, below 800
    (held,) = tasks.list_(home, "local", parent_id=task_id, open_only=True)
    assert (held.waiting_kind, held.attempts) == ("budget", 0)
    assert "900 tokens of the cap of 1,000 tokens" in (held.waiting_on or "")
    assert due(home, held.id) == begun + timedelta(days=1)
    (told,) = notices.recent(home, "local")
    assert told.about == "cap"
    clock.now = begun + timedelta(days=1)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", held.id).status == "done"
    assert len(engine.requests) == 4


async def test_HT07_the_rest_is_for_the_person(home: Home, workspace: Path, clock: Clock) -> None:
    waiting = make(home, folder(workspace, "a"))
    engine = uses(850)
    await tick.tick(home, {"fake": engine})
    caps.set_caps(home, "local", tokens=1000, microusd=None)
    clock.move(minutes=5)
    await tick.tick(home, {"fake": engine})  # its retry
    assert (tasks.get(home, "local", waiting).waiting_kind, len(engine.requests)) == ("budget", 1)

    engine.act = uses(20).act
    make(home, folder(workspace, "b"))  # just made
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 2
    tasks.answer(home, "local", waiting, "Go on.")  # just answered
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 3
    clock.move(minutes=30)
    await tick.tick(home, {"fake": engine})  # both retry by themselves
    assert len(engine.requests) == 3
    tasks.wake_now(home, "local", waiting)  # just woken
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 4
    chat_id = chat.create_chat(home, "local", workspace)
    engine.act = uses(200).act
    assert [e async for e in chat.send(home, {"fake": engine}, "local", chat_id, "Hi")]

    # Now all of it is used, and nothing more starts.
    make(home, folder(workspace, "c"))
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 5
    with pytest.raises(Refused, match="cap of 1,000 tokens"):
        [e async for e in chat.send(home, {"fake": engine}, "local", chat_id, "Hi")]
    assert [m.text for m in chat.messages(home, "local", chat_id) if m.role == "person"] == ["Hi"]
    assert len([n for n in notices.recent(home, "local") if n.about == "cap"]) == 1


async def test_HT07_unknown_use_is_charged_as_an_assumption_that_is_shown(
    home: Home, workspace: Path, clock: Clock
) -> None:
    make(home, folder(workspace, "a"))
    await tick.tick(home, {"fake": uses(700, 50)})
    blind = make(home, folder(workspace, "b"))
    for _ in range(2):
        await tick.tick(home, {"fake": uses(0, None, known=False)})
        tasks.wake_now(home, "local", blind)
    use = caps.today(home)
    assert (use.tokens, use.unmeasured, use.assumed_tokens) == (700, 2, 1400)
    assert (use.microusd, use.unpriced, use.assumed_microusd) == (50, 2, 100)
    caps.set_caps(home, "local", tokens=2100, microusd=None)
    await tick.tick(home, {"fake": Fake()})
    said = tasks.get(home, "local", blind).waiting_on or ""
    assert "2,100 tokens used" in said
    assert "1,400 tokens are assumed for 2 run(s) of unknown use" in said


async def test_HT07_without_any_measurement_an_unknown_run_is_not_free(
    home: Home, workspace: Path, clock: Clock
) -> None:
    make(home, workspace)
    await tick.tick(home, {"fake": uses(0, None, known=False)})
    use = caps.today(home)
    assert (use.assumed_tokens, use.assumed_microusd) == (100_000, 1_000_000)


async def test_HT07_a_schedules_cap_is_over_all_its_occurrences(
    home: Home, workspace: Path, clock: Clock
) -> None:
    limits = Limits(day_microusd=1000)
    clock.now = datetime(2027, 1, 4, 16, 0, tzinfo=UTC)  # one in the morning there
    repeats = make(home, workspace, rule="FREQ=HOURLY;BYMINUTE=0", limits=limits, tz="Asia/Tokyo")
    engine = Fake(writes("done.txt"), cost=400)
    for _ in range(12):
        await tick.tick(home, {"fake": engine})
        clock.move(hours=1)
    assert len(engine.requests) == 3
    (held,) = tasks.list_(home, "local", parent_id=repeats, open_only=True)
    assert "the schedule 'Do the thing'" in (held.waiting_on or "")
    assert due(home, held.id) == datetime(2027, 1, 5, 15, 0, tzinfo=UTC)
    assert caps.of_schedule(home, "local", repeats).microusd == 1200
    other = make(home, folder(workspace, "other"))
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", other).status == "done"
    tasks.raise_limits(home, "local", repeats, day_microusd=None)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", held.id).status == "done"


async def test_HT07_raising_the_cap_starts_what_it_held(
    home: Home, workspace: Path, clock: Clock
) -> None:
    make(home, folder(workspace, "a"))
    await tick.tick(home, {"fake": uses(100)})
    caps.set_caps(home, "local", tokens=100, microusd=None)
    held = make(home, folder(workspace, "b"))
    done = Fake(writes("done.txt"))
    await tick.tick(home, {"fake": done})
    assert tasks.get(home, "local", held).waiting_kind == "budget"
    caps.set_caps(home, "local", tokens=1000, microusd=None)
    await tick.tick(home, {"fake": done})
    assert tasks.get(home, "local", held).status == "done"
    assert "A new task." in done.requests[-1].prompt


async def test_HT07_a_tasks_own_limit_is_still_not_waited_out(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, limits=Limits(max_tokens=100))
    engine = uses(150)
    for _ in range(4):
        await tick.tick(home, {"fake": engine})
        clock.now = due(home, task_id)
    assert (tasks.get(home, "local", task_id).waiting_kind, len(engine.requests)) == ("budget", 1)


async def test_the_use_of_the_last_days(home: Home, workspace: Path, clock: Clock) -> None:
    task_id = make(home, workspace)
    for tokens in (10, 20, 30):
        await tick.tick(home, {"fake": uses(tokens)})
        clock.move(days=1)
        tasks.wake_now(home, "local", task_id)
    found = caps.days(home, 5)
    assert [d.use.tokens for d in found] == [0, 30, 20, 10, 0]
    assert found[0].day == clock.now.astimezone().date()
    assert (caps.get(home).tokens, caps.get(home).microusd) == (None, None)  # none by default


@pytest.mark.parametrize(
    ("owner", "options", "why"),
    [
        ("someone", {"tokens": 5}, "Only the person"),
        ("local", {"tokens": 0}, "more than 0"),
        ("local", {"tokens": 5, "reserve_percent": 95}, "between 0 and 90"),
    ],
)
def test_caps_that_make_no_sense_are_refused(
    home: Home, owner: str, options: dict[str, int], why: str
) -> None:
    with pytest.raises(Refused, match=why):
        partial(caps.set_caps, home, owner, tokens=None, microusd=None)(**options)
