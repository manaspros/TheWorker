"""Fixtures for the second review: the core tests' fakes, and a clock that moves by hand."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from theworker_harness.core import clock as core_clock

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))

from core_support import Clock


@pytest.fixture
def clock() -> Iterator[Clock]:
    hand = Clock()
    with core_clock.use(hand):
        yield hand
