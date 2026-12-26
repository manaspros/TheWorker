from __future__ import annotations

from collections.abc import Iterator

import pytest

from ..connect.conftest import team  # noqa: F401 - the same bot and service
from ..connect.standin import Standin


@pytest.fixture
def service() -> Iterator[Standin]:
    server = Standin().start()
    yield server
    server.stop(wait=False)
