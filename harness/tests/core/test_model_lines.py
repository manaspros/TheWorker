"""What `worker models` and the page count (R8, R12)."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import PERSON, Clock, due
from model_support import CONFIG, Cast, Part, give, opus_and_haiku, work

from theworker_harness.core import model_counts, tasks
from theworker_harness.home import Home

pytest_plugins = ("core_fixtures",)


@pytest.fixture(autouse=True)
def config(home: Home) -> None:
    home.config_file.write_text(CONFIG, "utf-8")


async def test_HF06_first_tries_failed_ones_and_their_cost(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku()
    cast.parts["opus"].does = lambda n: n != 2
    for number in (1, 2, 3):
        give(home, workspace, number)
    give(home, workspace, 4, engine="claude", model="haiku")
    await work(home, cast)
    lines = {x.label: x for x in model_counts.lines(home, home.owner)}
    opus, haiku = lines["claude/claude-opus-5-6"], lines["claude/claude-haiku-5-5"]
    assert (opus.task_class, opus.folder) == ("code", workspace.resolve())
    assert (opus.proven, opus.tried, opus.named) == (2, 3, 0)
    assert (opus.spent, opus.spent_on_failed, opus.unknown) == (300_000, 100_000, 0)
    assert opus.per_proven == 150_000  # the failed try is in it
    assert (haiku.proven, haiku.tried, haiku.named) == (1, 1, 1)
    assert not opus.enough


async def test_HF06_a_try_after_another_model_is_counted_apart(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku(does=lambda n: False)
    task_id = give(home, workspace, 1, engine="claude", model="haiku")
    await work(home, cast)
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET model = 'opus' WHERE id = ?", (task_id,))
    clock.now = due(home, task_id)
    await work(home, cast)
    lines = {x.label: x for x in model_counts.lines(home, home.owner)}
    opus = lines["claude/claude-opus-5-6"]
    assert (opus.proven, opus.tried) == (0, 0)
    assert (opus.after_proven, opus.after_tried) == (1, 1)
    assert opus.per_proven is None


async def test_HF06_an_unknown_cost_stays_unknown(home: Home, workspace: Path) -> None:
    cast = Cast({"opus": Part("claude-opus-5-6", cost=None)})
    give(home, workspace, 1)
    await work(home, cast)
    (line,) = model_counts.lines(home, home.owner)
    assert (line.unknown, line.per_proven, line.proven) == (1, None, 1)


async def test_what_is_not_judged_or_not_ours_is_not_counted(home: Home, workspace: Path) -> None:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p2', 'Sam', '2026')")
    give(home, workspace, 1, contract=PERSON)
    await work(home, opus_and_haiku())
    assert model_counts.lines(home, home.owner) == []
    tasks.confirm_done(home, "local", tasks.list_(home, "local")[0].id, True)
    assert len(model_counts.lines(home, home.owner)) == 1
    assert model_counts.lines(home, "p2") == []


async def test_what_codex_was_asked_for_is_not_what_it_said(home: Home, workspace: Path) -> None:
    home.config_file.write_text('[engines.codex]\nmodel = "gpt-x"\n', "utf-8")
    cast = Cast({"gpt-x": Part("gpt-x", None)}, name="codex", default="gpt-x")
    give(home, workspace, 1)
    await work(home, cast)
    (line,) = model_counts.lines(home, home.owner)
    assert (line.label, line.said) == ("codex/gpt-x", False)
