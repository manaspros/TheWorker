"""Why a task stands still, as a fixed word, and who named the time of the next try."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock, Fake, make, writes

from theworker_harness.core import approvals, caps, chat, pauses, tasks, tick, why
from theworker_harness.home import Home
from theworker_harness.types import Contract, Finished, Limits, PersonCheck, RunRequest, Usage

pytest_plugins = ("core_fixtures",)


def refusal(reason: str, **more: object) -> Finished:
    return Finished("error", "", Usage(), 0, error="No.", stopped=reason, **more)  # type: ignore[arg-type]


def stop(home: Home, task_id: str) -> why.Stop | None:
    return why.stops(home, "local", [task_id]).get(task_id)


def word(home: Home, task_id: str) -> str | None:
    found = stop(home, task_id)
    return found.why if found else None


@pytest.mark.parametrize("reason", ["down", "limited", "money", "key"])
@pytest.mark.parametrize("engine", ["fake", "auto"])
async def test_HT05_a_provider_that_refuses_gives_its_word_and_our_time(
    home: Home, workspace: Path, clock: Clock, reason: str, engine: str
) -> None:
    task_id = make(home, workspace, engine=engine)
    for _ in range(2):  # with auto the second one finds every engine paused
        await tick.tick(home, {"fake": Fake(lambda _: refusal(reason))})
    found = stop(home, task_id)
    assert found is not None
    assert (found.why, found.next_try_by) == (reason, "us")
    assert found.next_try is not None
    assert found.next_try > clock.now


async def test_HT05_a_time_from_the_provider_is_marked_until_we_try_without_one(
    home: Home, workspace: Path, clock: Clock
) -> None:
    ends = clock.now + timedelta(hours=3)
    answers = [refusal("limited", retry_at=ends), refusal("limited")]
    engine = Fake(lambda _: answers.pop(0))
    task_id = make(home, workspace, engine="fake")
    await tick.tick(home, {"fake": engine})
    assert stop(home, task_id) == why.Stop("limited", ends, "provider")

    clock.move(hours=3)
    await tick.tick(home, {"fake": engine})
    found = stop(home, task_id)
    assert found is not None
    assert found.next_try_by == "us", "this time the provider named none"


async def test_a_time_that_is_too_far_away_is_ours(
    home: Home, workspace: Path, clock: Clock
) -> None:
    far = refusal("limited", retry_at=clock.now + timedelta(days=9))
    task_id = make(home, workspace, engine="fake")
    await tick.tick(home, {"fake": Fake(lambda _: far)})
    assert stop(home, task_id) == why.Stop("limited", clock.now + timedelta(days=1), "us")
    pauses.try_now(home, "local", "fake")
    assert pauses.current(home)[0].probe_by == "us"


async def test_HT05_a_chat_that_waits_says_whose_time_it_is(
    home: Home, workspace: Path, clock: Clock
) -> None:
    ends = clock.now + timedelta(hours=2)
    chat_id = chat.create_chat(home, "local", workspace, engine="fake")
    engine = Fake(lambda _: refusal("limited", retry_at=ends))
    async for _ in chat.send(home, {"fake": engine}, "local", chat_id, "hello"):
        pass
    kept = chat.waiting(home, "local", chat_id)
    assert kept is not None
    assert (kept.next_try, kept.next_try_by) == (ends, "provider")
    clock.move(hours=2)
    kept = chat.waiting(home, "local", chat_id)
    assert kept is not None
    assert (kept.next_try, kept.next_try_by) == (None, None)


async def test_the_words_for_everything_else(home: Home, workspace: Path, clock: Clock) -> None:
    async def run(act: object = None, **options: object) -> str | None:
        folder = workspace / str(len(list(workspace.iterdir())))
        folder.mkdir()
        task_id = make(home, folder, **options)
        await tick.tick(home, {"fake": Fake(act)} if act else {})  # type: ignore[arg-type]
        return word(home, task_id)

    def asks(request: RunRequest) -> str:
        tasks.ask_person(home, request.task_id or "", "Which one?")
        return ""

    def wants(request: RunRequest) -> str:
        approvals.ask(home, request.task_id or "", "send", {"to": "x"})
        return ""

    def broken(_: RunRequest) -> Finished:
        return Finished("error", "", Usage(5, 0, 5), 1, error="It fell over.")

    def nothing(_: RunRequest) -> str:
        return ""

    assert await run() == "no_engine"
    assert await run(asks) == "question"
    assert await run(wants) == "approval"
    assert await run(broken) == "engine_error"
    assert await run(nothing) == "not_proven"
    assert await run(nothing, limits=Limits(max_attempts=1)) == "gave_up"
    assert await run(nothing, limits=Limits(max_tokens=1)) == "task_limit"
    assert await run(nothing, contract=Contract(checks=[PersonCheck(question="Good?")])) == (
        "question"
    )
    assert await run(writes("done.txt")) is None
    before = make(home, workspace, start_at=clock.now + timedelta(days=1))
    assert word(home, before) is None, "it only waits for its time"
    assert await run(nothing, needs=[before]) == "task"
    assert await run(nothing, rule="FREQ=HOURLY") is None
    caps.set_caps(home, "local", tokens=1, microusd=None)
    assert await run(nothing) == "day_limit"


async def test_HW02_only_ones_own_tasks(home: Home, workspace: Path) -> None:
    task_id = make(home, workspace)
    await tick.tick(home, {})
    assert why.stops(home, "somebody", [task_id]) == {}
    assert list(why.stops(home, "local")) == [task_id]
