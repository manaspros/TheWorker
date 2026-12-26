from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from theworker_harness.connect.bring import FROM_VAR
from theworker_harness.home import Home

from .standin import Standin
from .support import Team


@pytest.fixture(autouse=True)
def no_real_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings of the other programs on this computer are never read by a test."""
    monkeypatch.setenv(FROM_VAR, str(tmp_path / "nobody"))
    for name in ("userconfig", "globalconfig"):
        monkeypatch.setenv(f"npm_config_{name}", str(tmp_path / f"no {name}"))
    empty = tmp_path / "empty uv.toml"
    empty.write_text("", "utf-8")
    monkeypatch.setenv("UV_CONFIG_FILE", str(empty))


@pytest.fixture
def service() -> Iterator[Standin]:
    server = Standin().start()
    yield server
    server.stop(wait=False)


@pytest.fixture
def team(home: Home, workspace: Path, service: Standin) -> Team:
    """A bot with an admin, two members and a connection to the stand-in, not signed in yet."""
    return Team(home, workspace, service)
