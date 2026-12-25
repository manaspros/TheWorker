"""The time the core goes by. Tests replace it, so that nothing has to sleep."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from ..store import db

_source: Callable[[], datetime] | None = None


def now() -> datetime:
    return _source() if _source else datetime.now(UTC)


def stamp() -> str:
    return db.stamp(now())


@contextmanager
def use(source: Callable[[], datetime]) -> Iterator[None]:
    """Replace the clock for the whole process."""
    global _source
    before, _source = _source, source
    try:
        yield
    finally:
        _source = before
