"""`worker forget` removes the pictures of what is forgotten (HG07)."""

from __future__ import annotations

from pathlib import Path

from core_support import Fake, make
from test_undo import _all_bytes

from theworker_harness.core import forget, pictures, tick
from theworker_harness.home import Home
from theworker_harness.types import RunRequest


def _act(request: RunRequest) -> str:
    (request.cwd / "quokkaword.txt").write_bytes(b"quokkaword")
    (request.cwd / "done.txt").write_bytes(b"x")
    return "done"


async def test_HG07_forgetting_a_task_takes_its_pictures(home: Home, workspace: Path) -> None:
    task = make(home, workspace)
    await tick.tick(home, {"fake": Fake(_act)})
    assert b"quokkaword" in _all_bytes(pictures.root(home))
    assert any("pictures of folders" in line for line in forget.plan(home, "task", task).goes)
    done = forget.forget(home, "task", task)
    assert not done.unfinished
    assert b"quokkaword" not in _all_bytes(home.path)


async def test_HG07_forgetting_a_project_takes_the_pictures_of_its_folder(
    home: Home, workspace: Path
) -> None:
    make(home, workspace)
    await tick.tick(home, {"fake": Fake(_act)})
    forget.forget(home, "project", str(workspace))
    assert not pictures.repo_of(home, workspace).exists()
    assert (workspace / "quokkaword.txt").exists()
