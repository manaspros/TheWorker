"""Fixtures for the third review: the team and the stand-in service of tests/connect."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.connect.support import Team
from theworker_harness.home import Home

from .service import Service


@pytest.fixture
def service() -> Iterator[Service]:
    server = Service()
    server.start()
    yield server
    server.stop(wait=False)


@pytest.fixture
def team(home: Home, workspace: Path, service: Service) -> Team:
    return Team(home, workspace, service)
