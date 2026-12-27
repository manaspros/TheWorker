"""The rule alone, on simulated tasks. It says something about our rule, not about a real model."""

from __future__ import annotations

import random

import pytest

from theworker_harness.core import cheaper
from theworker_harness.core.cheaper import Tally

YEARS = 2_000
SPREAD = 0.6  # of the size of a task, so that costs vary
USUAL = 0.82  # how often one try of the usual model is proven


def size(rng: random.Random) -> float:
    return 1000 * rng.lognormvariate(-(SPREAD**2) / 2, SPREAD)


def whole(rng: random.Random, one: float) -> float:
    """What the usual model costs until it is proven."""
    cost = one
    while rng.random() > USUAL:
        cost += one
    return cost


def year(rng: random.Random, price: float, passes: float, known: int) -> tuple[bool, bool]:
    """100 tasks: whether the trial was stopped, and whether it cost less than staying. `known`: the
    costs of the usual model that were known before. They only say how much it may lose."""
    before = [size(rng) for _ in range(known)]
    enough = known >= cheaper.PRICED_BEFORE
    limit = cheaper.TASKS_AT_RISK * (sum(before) / len(before) if enough else 1000)
    drawn: list[float] = []
    tries = proven = 0
    spent = on_failed = 0.0
    paid = stayed = 0.0
    stopped = False
    for _ in range(100):
        one = size(rng)
        stayed += whole(rng, one)
        every = cheaper.DRAWN_EVERY if len(drawn) >= cheaper.PRICED else cheaper.DRAWN_AT_FIRST
        if stopped or rng.random() < 1 / every:
            paid += whole(rng, one)
            if not stopped:
                drawn.append(one)
            continue
        cost = price * one * rng.lognormvariate(-0.02, 0.2)
        tries += 1
        spent += cost
        paid += cost
        if rng.random() < passes:
            proven += 1
        else:
            on_failed += cost
            paid += whole(rng, one)
        tally = Tally(tries, proven, spent, on_failed, len(drawn), sum(drawn))
        stopped = cheaper.lost(tally) >= limit
    return stopped, paid < stayed


def years(price: float, passes: float, known: int) -> tuple[float, float]:
    found = [
        year(random.Random(f"{price} {passes} {n}"), price, passes, known) for n in range(YEARS)
    ]
    return sum(s for s, _ in found) / YEARS, sum(c for _, c in found) / YEARS


KNOWN = pytest.mark.parametrize("known", [0, 5, cheaper.PRICED_BEFORE, 20])


@KNOWN
def test_HF02_a_bad_model_is_stopped(known: int) -> None:
    stopped, _ = years(1 / 2, 0.3, known)
    assert stopped >= 0.95


@KNOWN
def test_HF02_a_good_model_is_left_alone_and_costs_less(known: int) -> None:
    stopped, cheaper_ = years(1 / 3, 0.7, known)
    assert stopped <= 0.01
    assert cheaper_ >= 0.95


def test_HF04_until_the_usual_cost_is_known_every_failed_try_is_a_loss() -> None:
    assert cheaper.lost(Tally(4, 3, 40, 10, cheaper.PRICED - 1, 1_000_000)) == 10
    assert cheaper.lost(Tally(4, 3, 40, 10, 5, 500)) == 40 - 3 * 100


def cases(
    rng: random.Random, price: float, passes: float, drawn: int
) -> tuple[list[float], list[float]]:
    tried = []
    for _ in range(cheaper.ENOUGH):
        one = size(rng)
        tried.append(price * one + (0 if rng.random() < passes else whole(rng, one)))
    return tried, [whole(rng, size(rng)) for _ in range(drawn)]


def spoken(price: float, passes: float) -> float:
    found = 0
    for n in range(300):
        tried, usual = cases(random.Random(f"{price} {passes} {n}"), price, passes, 5)
        verdict = cheaper.verdict(tried, usual)
        found += verdict is not None and verdict.saves
    return found / 300


def test_the_verdict_is_seldom_wrong_and_finds_a_good_cheap_model() -> None:
    assert spoken(0.5, 0.41) <= 0.03  # it costs as much as staying
    assert spoken(1 / 3, 0.47) <= 0.05  # it saves just the 20% that are asked for
    assert spoken(0.1, 0.9) >= 0.6


@pytest.mark.parametrize("larger", [1, 3])
def test_larger_tasks_at_the_start_seldom_make_it_say_that_it_saves(larger: int) -> None:
    """At the start every second task is drawn, so more of the large ones are. Those tasks are left
    out. This model saves nothing."""
    found = 0
    for n in range(400):
        rng = random.Random(f"start {larger} {n}")
        drawn = 0
        tried: list[float] = []
        usual: list[float] = []
        for number in range(100):
            one = size(rng) * (larger if number < 10 else 1)
            start = drawn < cheaper.PRICED
            if rng.random() < 1 / (cheaper.DRAWN_AT_FIRST if start else cheaper.DRAWN_EVERY):
                drawn += 1
                if not start:
                    usual.append(whole(rng, one))
            elif not start:
                tried.append(0.5 * one + (0 if rng.random() < 0.41 else whole(rng, one)))
            if len(tried) == cheaper.ENOUGH and len(usual) >= cheaper.PRICED:
                verdict = cheaper.verdict(tried, usual)
                found += verdict is not None and verdict.saves
                break
    assert found / 400 <= 0.02


def test_below_20_first_tries_or_5_drawn_ones_there_is_no_verdict() -> None:
    assert cheaper.verdict([1.0] * 19, [100.0] * 5) is None
    assert cheaper.verdict([1.0] * 20, [100.0] * 4) is None
    found = cheaper.verdict([1.0] * 20, [100.0] * 5)
    assert found is not None
    assert found.saves
    assert found.share == pytest.approx(0.99)


def test_a_later_look_asks_for_more() -> None:
    assert [cheaper.level(n) for n in (20, 39, 40, 60)] == [0.025, 0.025, 0.0125, 0.00625]


# --- A drop ---------------------------------------------------------------------------------------


def looks(rng: random.Random, rates: list[float]) -> list[bool]:
    """Ten first tries a week, looked at each week. True where a drop is told."""
    done = [rng.random() < rate for rate in rates for _ in range(10)]
    told = []
    for week in range(1, len(rates) + 1):
        now, before = done[max(0, (week - 4) * 10) : week * 10], done[: max(0, (week - 4) * 10)]
        told.append(cheaper.dropped(before[-cheaper.BEFORE :], now) is True)
    return told


def test_HF05_a_fall_from_90_to_45_is_noticed_within_4_weeks() -> None:
    noticed = 0
    for seed in range(100):
        told = looks(random.Random(seed), [0.9] * 8 + [0.45] * 4)
        noticed += any(told[8:])
    assert noticed >= 90


def test_HF05_with_no_fall_it_is_quiet() -> None:
    assert sum(any(looks(random.Random(seed), [0.9] * 52)) for seed in range(100)) <= 3


def test_HF05_below_10_first_tries_it_cannot_tell() -> None:
    assert cheaper.dropped([True] * 40, [False] * 9) is None
    assert cheaper.dropped([True] * 9, [False] * 40) is None
    assert cheaper.dropped([True] * 40, [False] * 10) is True
