"""A lock between programs that several can share."""

from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.store.locks import held


def test_several_share_a_lock_and_nobody_has_it_alone_meanwhile(tmp_path: Path) -> None:
    lock = tmp_path / "locks" / "one"
    with held(lock, 0, shared=True):
        with held(lock, 0, shared=True), pytest.raises(TimeoutError), held(lock, 0):
            pass
        with pytest.raises(TimeoutError), held(lock, 0):
            pass
    with held(lock, 0), pytest.raises(TimeoutError), held(lock, 0, shared=True):
        pass
    with held(lock, 0, shared=True):
        pass
