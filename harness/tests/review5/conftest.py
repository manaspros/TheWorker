from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from ..connect.conftest import no_real_settings, service, team  # noqa: F401 - the same bot
from ..connect.test_programs import SOURCE


@pytest.fixture
def script(tmp_path: Path) -> Path:
    folder = tmp_path / "their program"
    folder.mkdir()
    return Path(shutil.copy(SOURCE, folder / "notes.py"))
