from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from theworker_harness.home import Home

from .standin import Standin
from .support import Team


@pytest.fixture
def service() -> Iterator[Standin]:
    server = Standin().start()
    yield server
    server.stop(wait=False)


@pytest.fixture
def team(home: Home, workspace: Path, service: Standin) -> Team:
    """A bot with an admin, two members and a connection to the stand-in, not signed in yet."""
    return Team(home, workspace, service)
