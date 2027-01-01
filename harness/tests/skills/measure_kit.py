"""A proven task, and an engine that passes only when the run was told of the skill."""

from __future__ import annotations

import asyncio
import hashlib
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from skill_helpers import approved, make_skill

from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.skills import measure
from theworker_harness.types import (
    Capabilities,
    CommandCheck,
    Contract,
    Engine,
    EngineEvent,
    FileCheck,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    Usage,
)


def python(code: str) -> CommandCheck:
    return CommandCheck(argv=[sys.executable, "-c", code])


@dataclass
class Tools:
    """An engine that does as told, and can be offered skills."""

    act: Callable[[RunRequest], str] = lambda request: "ok"
    name: str = "fake"
    available: bool = True
    events: list[EngineEvent] = field(default_factory=list)  # given before it ends
    requests: list[RunRequest] = field(default_factory=list)

    def probe(self) -> Capabilities:
        return Capabilities(self.name, self.available, version="1.0", tools=True)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        yield Started(f"session-{len(self.requests)}", "fake-model")
        out = self.act(request)
        for event in self.events:
            yield event
        yield TextDelta(out)
        yield Finished("ok", out, Usage(100, 0, 10), 1000, exit_code=0)


def told(request: RunRequest) -> bool:
    return "tidy-notes: " in request.prompt


def writes_when(test: Callable[[RunRequest], bool]) -> Callable[[RunRequest], str]:
    def act(request: RunRequest) -> str:
        if test(request):
            (request.cwd / "done.txt").write_text("x", "utf-8")
        return "ok"

    return act


def engines(monkeypatch: pytest.MonkeyPatch, engine: Engine) -> None:
    monkeypatch.setattr(measure, "load_engines", lambda home: {engine.name: engine})


def proven(home: Home, workspace: Path, goal: str = "Write done.txt", **options: object) -> str:
    """A task that a run has proven. What it wrote is still in the folder."""
    options = {
        "contract": Contract(checks=[FileCheck(path="done.txt")]),
        "access": "workspace_write",
        "engine": "fake",
        **options,
    }
    task = tasks.create(home, home.owner, goal, workspace, **options)  # type: ignore[arg-type]
    asyncio.run(tick.tick(home, {"fake": Tools(writes_when(lambda _: True))}))
    assert tasks.get(home, home.owner, task).status == "done"
    return task


def skill(home: Home, tmp_path: Path) -> str:
    return approved(home, make_skill(tmp_path / "skills-in"))


def photo(folder: Path) -> dict[str, str]:
    """Every file below it with the hash of its bytes, also inside `.git`."""
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }
