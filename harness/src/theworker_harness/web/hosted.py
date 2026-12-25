"""The extra limits of hosted mode: nothing runs on the server, and each person has a cap (R11)."""

from __future__ import annotations

import copy
import dataclasses
import re
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from ..context.messages import Message
from ..context.scout import Spent
from ..home import Home
from ..native.engine import NativeEngine
from ..native.http import ModelError
from ..native.models import ChatModel, Reply
from ..types import (
    Capabilities,
    Check,
    Engine,
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolSpec,
)
from . import views


@dataclass(frozen=True)
class HostedLimits:
    max_open_tasks: int = 20
    daily_tokens: int = 500_000


class Metered:
    """An engine that stops serving a person who has used today's tokens.

    It sits under chats and background runs alike. The person is read from the run record, and a run
    without one is refused. Access is lowered to read_only: nothing may write or run on the server.
    """

    def __init__(self, engine: Engine, home: Home, limits: HostedLimits) -> None:
        self.engine = engine
        self.name = engine.name
        self.home = home
        self.limits = limits

    def probe(self) -> Capabilities:
        """Without the operator's model name and folders, which the detail text carries."""
        found = self.engine.probe()
        detail = "" if found.available else "It is not set up. Tell the server's operator."
        return dataclasses.replace(found, detail=detail)

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        owner = views.run_owner(self.home, request.run_id)
        if owner is None:
            refusal = "This run has no owner on record, so it was not started."
        elif views.tokens_since(self.home, owner, views.day_start()) >= self.limits.daily_tokens:
            refusal = "Today's token limit is used up. It resets at 00:00 UTC."
        else:
            async for event in self._metered(dataclasses.replace(request, access="read_only")):
                yield event
            return
        yield Finished(status="error", text="", error=refusal)

    async def _metered(self, request: RunRequest) -> AsyncGenerator[EngineEvent]:
        """The engine's events, with a `usage` note whenever a model answer has been paid for.

        A stopped run never reaches `Finished`, so the note is how its tokens are still counted.
        """
        spent = Spent()
        engine, model_name = _counting(self.engine, request.model, spent)
        told = spent.usage
        events = cast(AsyncGenerator[EngineEvent], engine.run(request))  # closed on stop
        async with aclosing(events):
            async for event in events:
                if spent.usage != told:
                    told = spent.usage
                    yield Note("usage", dataclasses.asdict(told))
                if isinstance(event, Started):
                    event = dataclasses.replace(event, model=None)
                elif isinstance(event, Note) and event.kind == "usage_estimated":
                    event = Note(event.kind)
                elif isinstance(event, Finished) and event.error:
                    error = _public(event.error, self.home, model_name)
                    event = dataclasses.replace(event, error=error)
                yield event


class _Counting:
    """A chat model that adds up what its answers used."""

    def __init__(self, model: ChatModel, spent: Spent) -> None:
        self.model = model
        self.spent = spent
        self.name = model.name
        self.priced = model.priced

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply]:
        async with aclosing(self.model.stream(system, messages, tools)) as parts:
            async for part in parts:
                if isinstance(part, Reply):
                    self.spent.add(part.usage, part.cost_microusd)
                yield part


def _counting(engine: Engine, model: str | None, spent: Spent) -> tuple[Engine, str | None]:
    """A copy of the native engine for one run, whose model reports to `spent`."""
    if not isinstance(engine, NativeEngine):
        return engine, None
    try:
        chosen = engine._choose(model)
    except ModelError:
        return engine, None  # the engine says why in its own Finished
    counted = copy.copy(engine)
    counted._model = _Counting(chosen, spent)
    return counted, chosen.name


_URL = re.compile(r"https?://[^\s'\"]+")
_MODELS = re.compile(r" It has: [^\n]*")


def _public(error: str, home: Home, model: str | None) -> str:
    """An engine's error without the server's folders, addresses or model names."""
    error = error.replace(f" in {home.config_file}", " on this server")
    for folder in (str(home.path), home.path.as_posix(), str(home.path).replace("\\", "\\\\")):
        error = error.replace(folder, "(server folder)")
    error = _URL.sub("(model address)", _MODELS.sub("", error))
    return error.replace(model, "the model") if model else error


def allowed_engines(
    home: Home, engines: Mapping[str, Engine], limits: HostedLimits
) -> dict[str, Engine]:
    return {
        name: Metered(engine, home, limits)
        for name, engine in engines.items()
        if not engine.probe().local_only
    }


_DRIVE = re.compile(r"^[A-Za-z]:")


def _inside(path: str) -> bool:
    """A plain path under the person's folder: no root, no drive, no `..`."""
    parts = path.replace("\\", "/").split("/")
    return bool(path) and parts[0] != "" and not _DRIVE.match(path) and ".." not in parts


def refused_contract(checks: Sequence[Check], protected: Sequence[str]) -> str | None:
    """Why hosted mode cannot take these checks, or None."""
    for check in checks:
        if check.kind == "command":
            return (
                "Hosted mode cannot run commands. Use a file or receipt check, or decide yourself."
            )
        if check.kind == "http":
            return "Hosted mode cannot call addresses. Use a file or receipt check."
        if check.kind in ("file", "receipt") and not _inside(check.path):
            return "Use a file path inside your workspace folder, such as report.md."
    if not all(_inside(glob) for glob in protected):
        return "Protected files must be inside your workspace folder."
    return None


def workspace_for(home: Home, owner: str) -> Path:
    path = home.path / "workspaces" / owner
    path.mkdir(parents=True, exist_ok=True)
    return path
