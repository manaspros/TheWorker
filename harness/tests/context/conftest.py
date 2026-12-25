from __future__ import annotations

from pathlib import Path

import pytest

from theworker_harness.home import Home
from theworker_harness.types import ToolContext

NET = """# Network settings
import os

RETRIES = 7
TIMEOUT_SECONDS = 41
MARKER_ONLY_IN_FILE = "zebra-crossing"
"""


@pytest.fixture
def repo(workspace: Path) -> Path:
    (workspace / "src").mkdir()
    (workspace / "docs").mkdir()
    (workspace / "src" / "net.py").write_text(NET, "utf-8")
    (workspace / "src" / "app.py").write_text(
        "from net import RETRIES\n\n\ndef parseHTTPReply(raw):\n    return raw\n", "utf-8"
    )
    (workspace / "docs" / "guide.md").write_text("# Guide\n\nStart with app.py.\n", "utf-8")
    return workspace


@pytest.fixture
def ctx(home: Home, repo: Path) -> ToolContext:
    return ToolContext("r1", home.owner, repo, "workspace_write", task_id="t1")
