"""A model that got worse is noticed, from counts alone."""

from __future__ import annotations

import random
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import Clock

from theworker_harness.core import drops, notices
from theworker_harness.core.model_counts import Try
from theworker_harness.home import Home

pytest_plugins = ("core_fixtures",)


@pytest.fixture
def done(monkeypatch: pytest.MonkeyPatch) -> list[Try]:
    found: list[Try] = []
    monkeypatch.setattr(drops, "tries", lambda conn, home, owner: found)
    return found


def week_of(clock: Clock, passed: list[bool]) -> list[Try]:
    return [
        Try(
            run_id="r",
            task_id="t",
            task_class="code",
            folder=Path("x"),
            engine="claude",
            model="m-1",
            said=True,
            asked=None,
            named=False,
            apart=False,
            mixed=False,
            pick="usual",
            choice_id=None,
            cut_off=False,
            running=False,
            first=True,
            passed=p,
            cost=1,
            tokens=(1, 0, 1),
            at=clock.now + timedelta(hours=n),
            closed=True,
        )
        for n, p in enumerate(passed)
    ]


def live(home: Home, clock: Clock, done: list[Try], rates: list[float], seed: int = 1) -> list[int]:
    """The weeks after which a notice came. It is looked every day, as the clockwork does."""
    rng = random.Random(seed)
    told = []
    for week, rate in enumerate(rates):
        done += week_of(clock, [rng.random() < rate for _ in range(10)])
        before = len(notices.recent(home, "local"))
        for _ in range(7):
            clock.move(days=1)
            drops.tell(home, "local")
        if len(notices.recent(home, "local")) > before:
            told.append(week)
    return told


def test_HF05_a_drop_is_told_once(home: Home, clock: Clock, done: list[Try]) -> None:
    told = live(home, clock, done, [1.0] * 8 + [0.3] * 8)
    assert len(told) == 1
    assert 8 <= told[0] <= 12
    (notice,) = notices.recent(home, "local")
    assert notice.about == "model"
    assert "claude/m-1 was proven at" in notice.text
    assert "cannot be seen from this" in notice.text


def test_HF05_no_drop_is_quiet(home: Home, clock: Clock, done: list[Try]) -> None:
    assert live(home, clock, done, [0.9] * 20) == []


def test_HF05_below_10_first_tries_it_cannot_tell(
    home: Home, clock: Clock, done: list[Try]
) -> None:
    live(home, clock, done, [1.0] * 8)
    clock.move(days=28)
    done += week_of(clock, [False] * 9)
    clock.move(days=7)
    drops.tell(home, "local")
    assert notices.recent(home, "local") == []
    (seen,) = drops.look(home, "local")
    assert (seen.tried, seen.dropped) == (9, None)


def test_what_others_did_is_not_mixed_in(home: Home, clock: Clock, done: list[Try]) -> None:
    """A rescue and a run of two models say nothing about this one."""
    from dataclasses import replace

    live(home, clock, done, [1.0] * 8)
    bad = week_of(clock, [False] * 40)
    done += [replace(t, first=False) for t in bad] + [replace(t, mixed=True) for t in bad]
    clock.move(days=7)
    drops.tell(home, "local")
    assert notices.recent(home, "local") == []
