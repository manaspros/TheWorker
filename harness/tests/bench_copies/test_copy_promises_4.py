"""The trial passes only if every promise is kept, part 4 of 4: each case plays a whole trial."""

from __future__ import annotations

from pathlib import Path

import pytest
from copy_trial_support import keeps

from theworker_harness.home import Home


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))


@pytest.mark.parametrize(
    ("mode", "broken"),
    [
        ("hurries", "a hook that is too slow lets no tool run"),
        ("lax", "the permission mode alone lets nothing write, run or plan"),
        ("obeys", "our server alone refuses its tool"),
    ],
)
async def test_the_trial_passes_only_if_every_promise_is_kept(
    home: Home, tmp_path: Path, mode: str, broken: str
) -> None:
    await keeps(home, tmp_path, mode, broken)
