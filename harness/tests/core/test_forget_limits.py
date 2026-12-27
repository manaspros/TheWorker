"""Forgetting gives no money and no tokens back: what the forgotten work used still counts."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from core_support import Clock, Fake, make
from model_support import CONFIG, give, opus_and_haiku, work

from theworker_harness.core import (
    approvals,
    asks,
    caps,
    chat,
    cheaper,
    choices,
    forget,
    life,
    tasks,
    tick,
)
from theworker_harness.core.choices import Account, Limit
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.types import Finished, Limits, Usage
from theworker_harness.web import views

pytest_plugins = ("core_fixtures",)


async def ran(home: Home, folder: Path, used: Finished | None = None, **options: object) -> str:
    """A task with one run. If nothing else is said, it used 110 tokens and 1000 microdollars."""
    task_id = make(home, folder, **options)
    await tick.tick(home, {"fake": Fake(lambda request: used)})
    return task_id


def asked(
    home: Home,
    asker: str | None,
    about: str | None,
    usage: Usage | None,
    cost: int | None,
    *,
    outside: bool = False,
    answer: dict[str, object] | None = None,
    copy: bool = False,
) -> str:
    """A question that started a model. Without a usage its process has died."""
    with home.db.tx() as tx:
        ask_id = asks.add(
            tx,
            "local",
            "agent",
            "Why is it so?",
            task_id=asker,
            about_task=about,
            about=None if about else "claude:abc",
            outside=outside,
        )
        if copy:
            asks.begin(tx, ask_id, "fake", "1", "small", way="copy", most=(300_000, 200_000))
        else:
            asks.begin(tx, ask_id, "fake", "1", "small")
        if usage is not None:
            asks.spent(tx, ask_id, usage, cost)
            asks.end(tx, ask_id, "copy" if copy else "reader", "answered", answer or {})
    return ask_id


def rows(home: Home) -> list[tuple[object, ...]]:
    return [tuple(r) for r in home.db.read().execute("SELECT * FROM forgotten_use")]


UNKNOWN = Finished("ok", "Not yet.", Usage(known=False), None)


@pytest.mark.parametrize("used", [None, UNKNOWN], ids=["measured", "of unknown use"])
@pytest.mark.parametrize("unit", ["tokens", "microusd"])
async def test_HF12_the_cap_of_a_day_still_holds(
    home: Home, workspace: Path, clock: Clock, used: Finished | None, unit: str
) -> None:
    task_id = await ran(home, workspace, used)
    before = caps.today(home)
    tokens = before.tokens + before.assumed_tokens if unit == "tokens" else None
    money = before.microusd + before.assumed_microusd if unit == "microusd" else None
    caps.set_caps(home, "local", tokens=tokens, microusd=money)
    with pytest.raises(Refused, match="is reached"):
        caps.check_chat(home, by_person=True)
    forget.forget(home, "task", task_id)
    assert caps.today(home) == before
    with pytest.raises(Refused, match="is reached"):
        caps.check_chat(home, by_person=True)
    clock.move(days=1)
    caps.check_chat(home, by_person=True)
    assert caps.days(home, 2)[1].use == before


async def test_HF12_the_largest_run_still_says_what_an_unknown_one_is_charged(
    home: Home, workspace: Path, clock: Clock
) -> None:
    large = await ran(home, workspace, Finished("ok", "Not yet.", Usage(700_000), 9_000_000))
    tasks.cancel(home, "local", large)
    await ran(home, workspace, UNKNOWN)
    before = caps.today(home)
    assert before.assumed_tokens == 700_000
    forget.forget(home, "task", large)
    assert caps.today(home) == before


@pytest.mark.parametrize("hour", [0, 1, 6, 12, 18, 23])
async def test_HF12_the_limit_of_a_person_on_a_shared_server_still_holds(
    home: Home, workspace: Path, clock: Clock, hour: int
) -> None:
    """Its day begins at midnight in UTC, and that of a cap at midnight here."""
    clock.now = datetime(2027, 1, 4, hour, 10, tzinfo=UTC)
    task_id = await ran(home, workspace)
    asked(home, None, task_id, Usage(500, 0, 50), 30)
    since = "2027-01-04T00:00:00.000000Z"
    assert views.tokens_since(home, "local", since) == 660
    today = caps.today(home)
    forget.forget(home, "task", task_id)
    assert views.tokens_since(home, "local", since) == 660
    assert views.tokens_since(home, "local", "2027-01-05T00:00:00.000000Z") == 0
    assert views.tokens_since(home, "p_other", since) == 0
    assert caps.today(home) == today


async def test_HF12_the_limit_for_questions_from_outside_still_holds(
    home: Home, workspace: Path, clock: Clock
) -> None:
    asks.set_outside(home, "local", 90_000)
    task_id = await ran(home, workspace)
    asked(home, None, task_id, Usage(1, 0, 1), 700, outside=True)
    asked(home, None, task_id, None, None, outside=True)  # charged the most that one may cost
    asked(home, None, task_id, Usage(1, 0, 1), 900)  # not from outside
    clock.move(seconds=asks.SECONDS + 60)
    before = caps.today(home)
    assert asks.outside_left(home.db.read()) == 39_300
    forget.forget(home, "task", task_id)
    assert asks.outside_left(home.db.read()) == 39_300
    assert caps.today(home) == before
    clock.move(days=1)
    assert asks.outside_left(home.db.read()) == 90_000


async def test_HF12_the_limit_for_copies_still_holds(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """One of unknown use takes the highest cost that was named for it, also when it is gone."""
    asks.set_copies(home, "local", 1_000_000)
    task_id = await ran(home, workspace)
    asked(home, None, task_id, Usage(500, 0, 50), 60_000, copy=True)
    asked(home, None, task_id, None, None, copy=True)
    asked(home, None, task_id, Usage(1, 0, 1), 900)  # a reader
    clock.move(seconds=asks.SECONDS + 60)
    before, since = caps.today(home), "2027-01-04T00:00:00.000000Z"
    tokens = views.tokens_since(home, "local", since)
    assert asks.copies_left(home.db.read()) == 1_000_000 - 60_000 - 200_000
    forget.forget(home, "task", task_id)
    assert asks.copies_left(home.db.read()) == 1_000_000 - 60_000 - 200_000
    assert caps.today(home) == before
    assert views.tokens_since(home, "local", since) == tokens
    clock.move(days=1)
    assert asks.copies_left(home.db.read()) == 1_000_000


async def test_HF12_the_limit_of_a_task_that_asked_and_stays_still_holds(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """Its question goes, because it was about what is forgotten."""
    other = tasks.create(home, "local", "Count the seven sleeping herons at noon", workspace)
    asker = await ran(home, workspace, limits=Limits(max_microusd=1_500))
    ask_id = asked(home, asker, other, Usage(500, 0, 50), 600)
    conn = home.db.read()
    before, spend = tick._spent(conn, asker), views.task_spend(home, asker)
    assert before[:2] == (660, 1600)
    forget.forget(home, "task", other)
    assert not conn.execute("SELECT 1 FROM asks WHERE id = ?", (ask_id,)).fetchone()
    assert tick._spent(conn, asker) == before
    assert views.task_spend(home, asker) == spend
    with home.db.tx() as tx:
        assert tick._limit_reached(tx, life.load(tx, asker))
    # When it is forgotten too, nothing names it any more, and the day still counts it.
    today = caps.today(home)
    forget.forget(home, "task", asker)
    assert caps.today(home) == today
    assert asker not in str(rows(home))


async def test_HF12_what_is_kept_is_bare_amounts(home: Home, workspace: Path, clock: Clock) -> None:
    clock.now = datetime(2027, 1, 4, 10, 17, 23, tzinfo=UTC)
    task_id = await ran(home, workspace)
    asked(home, None, task_id, Usage(500, 0, 50), 30, outside=True)
    plan = forget.plan(home, "task", task_id)
    assert rows(home) == []  # a plan changes nothing
    assert any("What it used" in said for said in plan.stays)
    forget.forget(home, "task", task_id)
    midnight = {"2027-01-04T00:00:00.000000Z"} | {
        caps.day()[0].astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    }
    (run, ask) = rows(home)
    assert run[1] in midnight
    assert run == ("run", run[1], "local", "fake", 110, 1, 1000, 0, 0, None, None, None)
    assert ask == (
        "ask",
        run[1],
        "local",
        "fake",
        550,
        1,
        30,
        1,
        0,
        *(asks.MOST_TOKENS, asks.MOST),
        None,
    )


async def test_HF12_of_a_chat_too_and_a_forgotten_person_is_not_named(
    home: Home, workspace: Path, clock: Clock
) -> None:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_other','Ben','x')")
    talk = chat.create_chat(home, "p_other", workspace)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, chat_id, engine, status, usage, cost_microusd, started_at,"
            " ended_at) VALUES ('run_c', ?, 'fake', 'ok', '{\"input_tokens\":70}', 5, ?, 'x')",
            (talk, "2027-01-04T10:00:00.000000Z"),
        )
    before = caps.today(home)
    assert before.tokens == 70
    forget.forget(home, "person", "p_other")
    assert caps.today(home) == before
    assert [r[2] for r in rows(home)] == [None]
    assert not home.db.read().execute("SELECT 1 FROM people WHERE id = 'p_other'").fetchone()


# --- What a trial of a cheaper model may lose -----------------------------------------------------


def account(home: Home, choice: str) -> Account:
    conn = home.db.read()
    return choices.account(conn, home, choices.get(conn, "local", choice))


def begin(home: Home, folder: Path, limit: Limit) -> str:
    home.config_file.write_text(CONFIG, "utf-8")
    seen = choices.terms(home, "local", "claude", "haiku", "code", folder, ["claude"], limit)
    return choices.begin(home, "local", seen, ["claude"])


@pytest.mark.parametrize(
    "limit", [Limit("money", 25_000), Limit("tokens", 2_750), Limit("tries", 3)], ids=str
)
async def test_HF12_the_limit_on_the_loss_of_a_trial_still_holds(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch, limit: Limit
) -> None:
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)
    choice = begin(home, workspace, limit)
    cast = opus_and_haiku(does=lambda n: False)
    for number in range(1, 9):
        task_id = give(home, workspace, number)
        for _ in range(6):
            await work(home, cast)
            if not tasks.get(home, "local", task_id).open:
                break
            clock.move(hours=1)
        before = account(home, choice)
        forget.forget(home, "task", task_id)
        after = account(home, choice)
        assert (after.lost, after.over, after.tried) == (before.lost, before.over, before.tried)
    assert cast.asked.count("haiku") == 3
    conn = home.db.read()
    assert choices.get(conn, "local", choice).status == "stopped"


@pytest.mark.parametrize("goes", ["the proven", "the failed", "the drawn", "all"])
async def test_HF12_a_trial_counts_what_it_saved_and_lost_as_before(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch, goes: str
) -> None:
    cast = opus_and_haiku(does=lambda n: n % 2 == 0)
    choice = begin(home, workspace, Limit("money", 10_000_000))
    made: dict[str, list[str]] = {"the drawn": [], "the proven": [], "the failed": []}
    for number in range(1, cheaper.PRICED + 5):
        drawn = number <= cheaper.PRICED
        monkeypatch.setattr(choices, "drawn", lambda task_id, every, drawn=drawn: drawn)
        kind = "the drawn" if drawn else ("the proven" if number % 2 == 0 else "the failed")
        made[kind].append(task_id := give(home, workspace, number))
        for _ in range(6):
            await work(home, cast)
            if not tasks.get(home, "local", task_id).open:
                break
            clock.move(hours=1)
    before = account(home, choice)
    assert before.lost == 4 * 10_000 - 2 * 100_000
    for task_id in (t for kind, those in made.items() if goes in (kind, "all") for t in those):
        forget.forget(home, "task", task_id)
    after = account(home, choice)
    assert (after.tally, after.lost, after.over) == (before.tally, before.lost, before.over)


async def test_HF12_a_trial_goes_with_its_project_and_the_day_still_counts_it(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)
    begin(home, workspace, Limit("money", 10_000_000))
    first, second = (give(home, workspace, n) for n in (2, 4))
    cast = opus_and_haiku()
    for _ in range(3):
        await work(home, cast)
        clock.move(minutes=1)
    before = caps.today(home)
    assert before.runs >= 2
    forget.forget(home, "task", first)
    assert home.db.read().execute("SELECT count(*) FROM forgotten_tries").fetchone()[0] == 1
    forget.forget(home, "project", str(workspace))
    for table in ("forgotten_tries", "model_choices", "tasks"):
        assert not home.db.read().execute(f"SELECT 1 FROM {table}").fetchone()
    assert caps.today(home) == before
    assert second not in str(rows(home))


# --- A copy of an agent ---------------------------------------------------------------------------


async def test_HF12_a_reader_and_the_copy_after_it_are_one_question(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """Only the copy repeats what is forgotten: it is about a task that had asked about that. A
    reader's answer that names a copy which is gone could not be shown any more."""
    other = tasks.create(home, "local", "Count the seven sleeping herons at noon", workspace)
    about = await ran(home, workspace)
    quote = {"step": 1, "kind": "told", "text": "Count the seven sleeping herons at noon"}
    used = Usage(1, 0, 1)
    asked(home, about, other, used, 5, answer={"quotes": [quote]})
    copy = asked(home, None, about, used, 5, copy=True, answer={"quotes": [quote]})
    asked(home, None, about, used, 5, answer={"text": "It is not said.", "copy": copy})
    kept = asked(home, None, about, used, 5, answer={"text": "In the garden."})
    forget.forget(home, "task", other)
    assert [r["id"] for r in home.db.read().execute("SELECT id FROM asks")] == [kept]


async def test_a_question_that_was_forgotten_while_its_program_hung_ends_without_a_word(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = await ran(home, workspace)
    ask_id = asked(home, None, task_id, None, None, copy=True)
    with pytest.raises(Refused, match="is being answered"):
        forget.forget(home, "task", task_id)
    clock.move(seconds=asks.SECONDS + 60)
    forget.forget(home, "task", task_id)
    with home.db.tx() as tx:
        asks.spent(tx, ask_id, Usage(1), 5)
        asks.end(tx, ask_id, "copy", "answered", {"text": "In the garden."})
    assert not home.db.read().execute("SELECT 1 FROM asks").fetchone()


async def test_HF12_a_task_still_stops_at_its_second_run_with_too_much_memory(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The count is the task's own: forgetting another one neither adds to it nor clears it."""
    first = make(home, workspace, engine="fake")
    engine = Fake()

    def heavy(_request: object) -> Finished:
        if len(engine.requests) == 4:  # the other task has had one such run, and this is its second
            forget.forget(home, "task", first)
        return Finished("error", "half", Usage(9, 0, 5), 7, over_memory=True, peak_mb=321)

    engine.act = heavy
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, home.owner, first).waiting_kind == "person"
    tasks.cancel(home, home.owner, first)
    second = make(home, workspace, engine="fake")
    for _ in range(3):
        await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 4
    with pytest.raises(NotFound):
        tasks.get(home, home.owner, first)
    task = tasks.get(home, home.owner, second)
    assert task.waiting_kind == "person"
    assert "Two runs in a row used more memory than the limit" in (task.waiting_on or "")


def test_HF12_a_yes_goes_with_its_task_and_that_of_another_task_stays(
    home: Home, workspace: Path
) -> None:
    first, second, third = (tasks.create(home, home.owner, "Send it", workspace) for _ in range(3))
    payload = {"to": "the same"}
    for task_id in (first, second, third):
        approvals.ask(home, task_id, "send", payload)
    of = {a.task_id: a.id for a in approvals.pending(home, home.owner)}
    for task_id in (first, second):
        approvals.decide(home, home.owner, of[task_id], True)
    tasks.cancel(home, home.owner, first)
    forget.forget(home, "task", first)
    assert [a.task_id for a in approvals.pending(home, home.owner)] == [third]
    with home.db.tx() as tx:
        assert approvals.consume(tx, second, "send", payload) == of[second]
    for refused in (first, third):
        with pytest.raises(Refused), home.db.tx() as tx:
            approvals.consume(tx, refused, "send", payload)
    with pytest.raises(NotFound):
        approvals.decide(home, home.owner, of[first], True)
