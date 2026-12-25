"""A pytest plugin for the core tests. A second conftest.py would clash with the shared one."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from theworker_harness.core import clock as core_clock


@pytest.fixture
def clock() -> Iterator[object]:
    from core_support import Clock

    hand = Clock()
    with core_clock.use(hand):
        yield hand
