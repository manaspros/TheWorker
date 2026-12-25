"""An outage is a pause (docs/ALWAYS-ON.md, section 3)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, Fake, check_rules, due, make, writes

from theworker_harness.core import chat, notices, pauses, tasks, tick
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.store.events import after
from theworker_harness.types import (
    EngineEvent,
    Finished,
    Limits,
    RunRequest,
    TextDelta,
    ToolStarted,
    Usage,
)

pytest_plugins = ("core_fixtures",)

DOWN = Finished("error", "", Usage(), 0, error="Could not connect.", stopped="down")
KEY = Finished("error", "", Usage(), 0, error="The key was refused.", stopped="key")
MONEY = Finished("error", "", Usage(), 0, error="No credit.", stopped="money")


class Provider:
    """Refuses with `answer` while it is set. Else the work is done."""

    def __init__(self, answer: Finished | None = None) -> None:
        self.answer = answer
        self.fake = Fake(self._act)

    def _act(self, request: RunRequest) -> str | Finished | None:
        return self.answer or writes("done.txt")(request)

    @property
    def tries(self) -> int:
        return len(self.fake.requests)


def folder(workspace: Path, name: str) -> Path:
    made = workspace / name
    made.mkdir()
    return made


def rows(home: Home, table: str) -> int:
    found: int = home.db.read().execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    return found


async def test_HT05_three_hours_without_a_provider(
    home: Home, workspace: Path, clock: Clock
) -> None:
    many = [make(home, folder(workspace, f"w{n}"), engine="fake") for n in range(5)]
    rule = "FREQ=MINUTELY;INTERVAL=30"
    repeats = make(home, folder(workspace, "every"), engine="fake", rule=rule)
    provider = Provider(DOWN)
    tried, most, begun = [], 0, clock.now
    for _ in range(180):
        before = provider.tries
        await tick.tick(home, {"fake": provider.fake})
        if provider.tries > before:
            tried.append((clock.now - begun).total_seconds() / 60)
            most = max(most, provider.tries - before)
        clock.move(minutes=1)
        if clock.now - begun == timedelta(minutes=60):
            wakes, events = rows(home, "wakes"), rows(home, "events")
    check_rules(home)
    # The first tick started two at once. After that, one at a time, at most every 15 minutes.
    assert (most, tried[:5]) == (2, [0, 1, 3, 8, 18])
    assert len(tried) <= 16
    # In the last two hours: a few rows for each of eight tries, and none for those who wait.
    assert rows(home, "wakes") - wakes <= 12
    assert rows(home, "events") - events <= 80
    for task_id in many:
        task = tasks.get(home, "local", task_id)
        assert (task.waiting_kind, task.attempts, task.no_progress) == ("engine", 0, 0)
    (pause,) = pauses.current(home)
    assert (pause.name, pause.why, pause.detail) == ("fake", "down", "Could not connect.")
    told = notices.recent(home, "local")
    assert [n.about for n in told] == ["engine"]
    assert "has not answered" in told[0].text

    provider.answer = None
    for _ in range(15):
        await tick.tick(home, {"fake": provider.fake})
        clock.move(minutes=1)
    assert {tasks.get(home, "local", t).status for t in many} == {"done"}
    assert pauses.current(home) == []
    parent = tasks.get(home, "local", repeats)
    assert parent.status == "waiting_wake"
    assert {t.status for t in tasks.list_(home, "local", parent_id=repeats)} == {"done"}
    assert len(notices.recent(home, "local")) == 1


async def test_HT05_the_reason_to_work_is_not_lost(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace)
    provider = Provider(DOWN)
    await tick.tick(home, {"fake": provider.fake})
    tasks.answer(home, "local", task_id, "Use blue.")
    await tick.tick(home, {"fake": provider.fake})
    provider.answer = None
    clock.move(minutes=20)
    await tick.tick(home, {"fake": provider.fake})
    assert "You answered." in provider.fake.requests[-1].prompt


async def test_HT05_a_run_that_got_answers_counts_as_an_attempt(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, engine="fake", limits=Limits(max_attempts=3))
    broken = Finished("error", "", Usage(500, 0, 20), 900, error="Broke.", stopped="down")
    engine = Fake(lambda request: broken)
    for _ in range(100):
        await tick.tick(home, {"fake": engine})
        clock.move(minutes=5)
    task = tasks.get(home, "local", task_id)
    assert (task.attempts, task.waiting_kind, len(engine.requests)) == (3, "person", 3)


async def test_HT05_text_or_a_tool_call_is_an_answer(
    home: Home, workspace: Path, clock: Clock
) -> None:
    class Halfway(Fake):
        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            yield ToolStarted("1", "read", {})
            yield Finished("error", "", Usage(known=False), stopped="down")

    task_id = make(home, workspace, engine="fake")
    await tick.tick(home, {"fake": Halfway()})
    assert tasks.get(home, "local", task_id).attempts == 1


@pytest.mark.parametrize(
    ("asked", "tried"),
    [(timedelta(minutes=20), 20), (timedelta(days=9), 24 * 60), (timedelta(minutes=-5), 1)],
)
async def test_HT05_the_provider_names_the_time(
    home: Home, workspace: Path, clock: Clock, asked: timedelta, tried: int
) -> None:
    """Up to a day ahead: a wrong time must not stop the work for good."""
    task_id = make(home, workspace, engine="fake")
    begun = clock.now
    limited = Finished("error", "", Usage(), 0, stopped="limited", retry_at=clock.now + asked)
    await tick.tick(home, {"fake": Fake(lambda request: limited)})
    assert due(home, task_id) == begun + timedelta(minutes=tried)


@pytest.mark.parametrize("refusal", [KEY, MONEY])
async def test_HT06_the_person_is_told_at_once_and_a_named_engine_waits(
    home: Home, workspace: Path, clock: Clock, refusal: Finished
) -> None:
    named = make(home, folder(workspace, "named"), engine="fake")
    either = make(home, folder(workspace, "auto"))
    refused, other = Provider(refusal), Provider()
    other.fake.name = "other"
    engines = {"fake": refused.fake, "other": other.fake}
    await tick.tick(home, engines, max_parallel=1)
    (told,) = notices.recent(home, "local")
    assert (refusal.error or "") in told.text
    task = tasks.get(home, "local", named)
    assert (task.waiting_kind, task.attempts) == ("engine", 0)
    assert tasks.get(home, "local", either).status == "done"
    assert [r.engine for r in tasks.runs(home, "local", either)][-1] == "other"

    clock.move(minutes=59)
    await tick.tick(home, engines)
    assert refused.tries == 1
    clock.move(minutes=1)
    await tick.tick(home, engines)
    assert (refused.tries, len(notices.recent(home, "local"))) == (2, 1)


@pytest.mark.parametrize("say", ["wake", "try"])
async def test_HT06_it_is_tried_again_when_the_person_says_so(
    home: Home, workspace: Path, clock: Clock, say: str
) -> None:
    first = make(home, folder(workspace, "a"), engine="fake")
    second = make(home, folder(workspace, "b"), engine="fake")
    provider = Provider(KEY)
    await tick.tick(home, {"fake": provider.fake}, max_parallel=1)
    assert provider.tries == 1
    ask: Callable[[], None] = (
        (lambda: tasks.wake_now(home, "local", second))
        if say == "wake"
        else (lambda: pauses.try_now(home, "local", "fake"))
    )
    ask()
    await tick.tick(home, {"fake": provider.fake}, max_parallel=1)
    assert provider.tries == 2
    provider.answer = None
    ask()
    await tick.tick(home, {"fake": provider.fake}, max_parallel=1)
    assert {tasks.get(home, "local", t).status for t in (first, second)} == {"done"}
    with pytest.raises(Refused, match="not paused"):
        pauses.try_now(home, "local", "fake")


async def test_HT05_a_chat_is_always_tried_and_its_answer_ends_the_pause(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, folder(workspace, "a"), engine="fake")
    provider = Provider(DOWN)
    chat_id = chat.create_chat(home, "local", workspace, engine="fake")

    async def say() -> EngineEvent:
        events = chat.send(home, {"fake": provider.fake}, "local", chat_id, "Hi")
        return [e async for e in events][-1]

    await say()
    assert pauses.find(home.db.read(), "fake") is not None
    await tick.tick(home, {"fake": provider.fake})
    assert (provider.tries, tasks.get(home, "local", task_id).waiting_kind) == (1, "engine")
    provider.answer = None
    done = await say()
    assert isinstance(done, Finished)
    assert (done.status, pauses.current(home)) == ("ok", [])
    await tick.tick(home, {"fake": provider.fake})
    assert tasks.get(home, "local", task_id).status == "done"


async def test_HT05_the_first_tool_call_ends_the_pause_for_the_others(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The run that tries may take an hour. The others know within a moment."""
    go_on = asyncio.Event()

    class Long(Fake):
        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            self.requests.append(request)
            yield TextDelta("Unable to connect. Trying again.")  # words are no answer yet
            yield ToolStarted("1", "read", {})
            if len(self.requests) == 1:
                await asyncio.wait_for(go_on.wait(), 20)
            else:
                go_on.set()
            writes("done.txt")(request)
            yield Finished("ok", "done", Usage(1, 0, 1), 1)

    many = [make(home, folder(workspace, f"w{n}"), engine="fake") for n in range(2)]
    await tick.tick(home, {"fake": Provider(DOWN).fake})
    clock.move(minutes=5)
    engine = Long()
    await tick.tick(home, {"fake": engine})
    assert {tasks.get(home, "local", t).status for t in many} == {"done"}


async def test_HT05_a_model_with_a_bad_key_does_not_stop_the_other_models(
    home: Home, workspace: Path, clock: Clock
) -> None:
    def act(request: RunRequest) -> str | Finished:
        return KEY if request.model == "bad" else str(writes("done.txt")(request))

    bad = make(home, folder(workspace, "bad"), engine="fake", model="bad")
    good = make(home, folder(workspace, "good"), engine="fake", model="good")
    await tick.tick(home, {"fake": Fake(act)}, max_parallel=1)
    assert tasks.get(home, "local", good).status == "done"
    assert tasks.get(home, "local", bad).waiting_kind == "engine"
    assert [p.name for p in pauses.current(home)] == ["fake/bad"]


async def test_HT05_what_happened_is_on_record(home: Home, workspace: Path, clock: Clock) -> None:
    task_id = make(home, workspace)
    provider = Provider(DOWN)
    await tick.tick(home, {"fake": provider.fake})
    provider.answer = None
    clock.move(minutes=2)
    await tick.tick(home, {"fake": provider.fake})
    types = [e.type for e in after(home.db, "local", task_id=task_id)]
    assert types.index("engine.paused") < types.index("engine.answers")


def test_only_the_person_at_this_computer_ends_a_pause(home: Home) -> None:
    with pytest.raises(Refused, match="Only the person"):
        pauses.try_now(home, "someone", "fake")
