"""Two scripted models of one engine: which tasks each can do, what it costs and what it says."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path

from core_support import has

from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import (
    Capabilities,
    EngineEvent,
    Finished,
    RunRequest,
    Started,
    Usage,
)

CONFIG = '[engines.claude]\nmodel = "opus"\n'


@dataclass
class Part:
    """`does` gets the task's number and says whether this model solves it."""

    says: str | None
    cost: int | None = 100_000
    does: Callable[[int], bool] = lambda number: True


@dataclass
class Cast:
    """An engine with several models. A task's goal is its number, and its file the proof."""

    parts: dict[str, Part]
    name: str = "claude"
    default: str = "opus"
    requests: list[RunRequest] = field(default_factory=list)
    finish: Callable[[RunRequest], Finished | None] = lambda request: None

    def probe(self) -> Capabilities:
        return Capabilities(self.name, True, version="1.0", local_only=False)

    @property
    def asked(self) -> list[str]:
        return [r.model or self.default for r in self.requests]

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        self.requests.append(request)
        part = self.parts[request.model or self.default]
        yield Started(f"s{len(self.requests)}", part.says)
        if (other := self.finish(request)) is not None:
            yield other
            return
        number = int(request.goal)
        if part.does(number):
            (request.cwd / f"{number}.txt").write_text("x", "utf-8")
        yield Finished("ok", "I am done.", Usage(1000, 0, 100), part.cost, exit_code=0)


def give(home: Home, folder: Path, number: int, **options: object) -> str:
    given = {"contract": has(f"{number}.txt"), "access": "workspace_write", "task_class": "code"}
    return tasks.create(home, home.owner, str(number), folder, **{**given, **options})  # type: ignore[arg-type]


async def work(home: Home, cast: Cast) -> None:
    await tick.tick(home, {cast.name: cast})


def opus_and_haiku(**haiku: object) -> Cast:
    cheap = Part("claude-haiku-5-5", 10_000)
    for name, value in haiku.items():
        setattr(cheap, name, value)
    return Cast({"opus": Part("claude-opus-5-6"), "haiku": cheap})
