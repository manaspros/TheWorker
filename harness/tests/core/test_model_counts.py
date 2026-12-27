"""Which model earned what. `auto` compares engines with the model that each would use now."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from importlib.resources import files
from pathlib import Path

import pytest
from core_support import PERSON, Clock, Fake, due, make, writes
from model_support import CONFIG, give, opus_and_haiku, work

from theworker_harness import store
from theworker_harness.core import model_counts, models, reward, tasks, tick
from theworker_harness.core.tick import Claim
from theworker_harness.home import Home
from theworker_harness.types import Finished, Note, RunRequest, Started, Usage

pytest_plugins = ("core_fixtures",)


def tried(
    home: Home, workspace: Path, engine: str, said: str | None, passed: int, failed: int
) -> None:
    """First tries as real claims and finishes make them. `said` is the model that answered."""
    for index in range(passed + failed):
        folder = workspace / f"{engine}-{said}-{index}-{passed}"
        folder.mkdir()
        make(home, folder, engine=engine, contract=PERSON)
        claim = tick.claim_next(home, {engine: Fake(name=engine).probe()}, "w", set())
        assert claim is not None
        tick._note_start(home, claim, Started("s", said))
        tick.finish(home, claim, Finished("ok", "", Usage(100, 0, 10), 50), None)
        tasks.confirm_done(home, "local", claim.task.id, index < passed)
        if index >= passed:
            tasks.cancel(home, "local", claim.task.id)


def by_arm(home: Home) -> dict[str, tuple[int, int]]:
    return {c.arm: (c.passed, c.failed) for c in reward.counts(home.db, "general")}


def test_HR02_counts_are_by_engine_and_model(home: Home, workspace: Path) -> None:
    tried(home, workspace, "good", "good-1", 2, 1)
    tried(home, workspace, "good", "good-2", 0, 1)
    assert by_arm(home) == {"good/good-1": (2, 1), "good/good-2": (0, 1)}


def test_HR02_a_new_model_does_not_inherit_the_passes_of_the_old_one(
    home: Home, workspace: Path
) -> None:
    tried(home, workspace, "good", "good-1", 12, 0)
    tried(home, workspace, "bad", "bad-1", 3, 9)
    assert reward.choose(home, "general", ["bad", "good"]).engine == "good"
    tried(home, workspace, "good", "good-2", 1, 0)
    choice = reward.choose(home, "general", ["bad", "good"])
    assert choice.engine == "bad"
    assert {c.arm: (c.passed, c.failed) for c in choice.counts} == {
        "bad/bad-1": (3, 9),
        "good/good-2": (1, 0),
    }


def test_HR02_the_model_in_the_config_is_the_one_compared(home: Home, workspace: Path) -> None:
    tried(home, workspace, "claude", "claude-opus-5-6", 12, 0)
    tried(home, workspace, "bad", None, 3, 9)
    home.config_file.write_text('[engines.claude]\nmodel = "haiku"\n', "utf-8")
    choice = reward.choose(home, "general", ["bad", "claude"])
    assert (choice.engine, choice.counts[1].arm) == ("bad", "claude/haiku")
    home.config_file.write_text('[engines.claude]\nmodel = "opus"\n', "utf-8")
    choice = reward.choose(home, "general", ["bad", "claude"])
    assert (choice.engine, choice.counts[1].arm) == ("claude", "claude/claude-opus-5-6")


async def test_HR01_only_the_first_try_counts_for_a_model(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """The second one gets the hard tasks and the work that is already there."""
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake()})
    clock.now = due(home, task_id)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, "local", task_id).status == "done"
    assert by_arm(home) == {"fake/fake-model": (0, 1)}


async def test_HR01_a_refused_start_is_no_try(home: Home, workspace: Path, clock: Clock) -> None:
    def refused(request: RunRequest) -> Finished:
        return Finished("error", "", cost_microusd=0, error="overloaded", stopped="down")

    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake(refused)})
    clock.now = due(home, task_id)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert by_arm(home) == {"fake/fake-model": (1, 0)}


def claimed(home: Home, workspace: Path) -> Claim:
    make(home, workspace)
    claim = tick.claim_next(home, {"fake": Fake().probe()}, "w", set())
    assert claim is not None
    return claim


async def test_a_run_answered_by_two_models_counts_for_nobody(home: Home, workspace: Path) -> None:
    class Two(Fake):
        async def run(self, request: RunRequest):  # type: ignore[no-untyped-def]
            async for event in Fake.run(self, request):
                yield event
                if isinstance(event, Started):
                    yield Note("another_model", {"model": "other"})

    make(home, workspace)
    await tick.tick(home, {"fake": Two(writes("done.txt"))})
    assert by_arm(home) == {}


def test_what_was_asked_for_is_kept_beside_what_answered(home: Home, workspace: Path) -> None:
    home.config_file.write_text('[engines.fake]\nmodel = "opus"\n', "utf-8")
    claim = claimed(home, workspace)
    tick._note_start(home, claim, Started("s", "claude-opus-5-6"))
    row = home.db.read().execute(
        "SELECT m.asked, r.model FROM run_models m JOIN runs r ON r.id = m.run_id"
    )
    assert tuple(row.fetchone()) == ("opus", "claude-opus-5-6")


def test_runs_from_before_this_version_still_count(home: Home, workspace: Path) -> None:
    tried(home, workspace, "good", "good-1", 2, 1)
    with home.db.tx() as tx:
        tx.execute("DELETE FROM run_models")
    assert by_arm(home) == {"good/good-1": (2, 1)}


async def test_auto_works_on_data_of_an_old_version(
    home: Home, workspace: Path, tmp_path: Path, clock: Clock
) -> None:
    """The same work, as version 5 kept it: nothing in it says what was asked for."""
    home.config_file.write_text(CONFIG, "utf-8")
    cast = opus_and_haiku()
    for number in range(1, 7):
        give(home, workspace, number)
        await work(home, cast)
    folder = tmp_path / "old"
    folder.mkdir()
    with closing(sqlite3.connect(folder / "worker.db", isolation_level=None)) as conn:
        conn.executescript(files(store).joinpath("schema.sql").read_text("utf-8"))
        conn.execute("ATTACH ? AS new", (str(home.path / "worker.db"),))
        # The rules of version 5 let no task begin as done, so they stand aside for the copy.
        rules = conn.execute(
            "SELECT name, sql FROM main.sqlite_master WHERE type = 'trigger'"
        ).fetchall()
        for name, _ in rules:
            conn.execute(f"DROP TRIGGER main.{name}")
        for (table,) in conn.execute(
            "SELECT name FROM main.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            names = ", ".join(r[1] for r in conn.execute(f"PRAGMA main.table_info({table})"))
            conn.execute(f"DELETE FROM main.{table}")
            conn.execute(f"INSERT INTO main.{table}({names}) SELECT {names} FROM new.{table}")
        conn.execute("DETACH new")
        for _, rule in rules:
            conn.execute(rule)
        conn.execute("PRAGMA user_version=5")
    old = Home.open(folder)
    try:
        old.config_file.write_text(CONFIG, "utf-8")
        (count,) = reward.counts(old.db, "code")
        assert (count.arm, count.passed) == ("claude/claude-opus-5-6", 6)
        told = [reward.choose(h, "code", ["claude", "fake"]) for h in (old, home)]
        assert told[0] == told[1]
        assert model_counts.lines(old, "local") == model_counts.lines(home, "local")
        task_id = give(old, workspace, 7)
        await work(old, cast)
        assert tasks.get(old, "local", task_id).status == "done"
        assert [c.passed for c in reward.counts(old.db, "code")] == [7]
    finally:
        old.db.close()


@pytest.mark.parametrize(
    ("asked", "said", "same"),
    [
        ("haiku", "claude-haiku-5-5", True),
        ("claude-haiku-5-5", "claude-haiku-5-5-20261001", True),
        ("Claude-Opus-5-6[1m]", "claude-opus-5-6", True),
        ("claude-opus-5", "claude-opus-5-6", False),
        ("haiku", "claude-sonnet-5-6", False),
        ("anthropic/claude-haiku-5-5", "claude-haiku-5-5", True),
        ("claude-haiku-5-5", "us.anthropic.claude-haiku-5-5", True),
        ("anthropic/claude-haiku-5-5", "claude-sonnet-5-6", False),
        (None, "anything", True),
        ("haiku", None, True),  # nothing was said, so nothing else is known
    ],
)
def test_HF03_whether_the_model_that_answered_is_the_one_asked_for(
    asked: str | None, said: str | None, same: bool
) -> None:
    assert models.same(asked, said) is same
