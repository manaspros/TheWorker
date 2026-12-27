"""The extra limits of hosted mode: nothing runs on the server, and each person has a cap (R11)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import AsyncGenerator, AsyncIterator, Iterable, Mapping, Sequence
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
    Reader,
    RunRequest,
    Started,
    TextDelta,
    ToolSpec,
    Usage,
)
from . import views


@dataclass(frozen=True)
class HostedLimits:
    max_open_tasks: int = 20
    daily_tokens: int = 500_000
    max_attempts: int = 50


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

    def readers(self, models: Iterable[str] = ()) -> list[Reader]:
        """What it uses counts for the person's day like a run. `may_read` is asked first."""
        readers = getattr(self.engine, "readers", None)
        return readers(models) if readers else []

    def may_read(self, owner: str, more: int = 0) -> bool:
        """`more`: what the person's questions at work may still use."""
        used = views.tokens_since(self.home, owner, views.day_start())
        return used + more < self.limits.daily_tokens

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
        # No model was called, so the cost is known: nothing.
        yield Finished(status="error", text="", cost_microusd=0, error=refusal)

    async def _metered(self, request: RunRequest) -> AsyncGenerator[EngineEvent]:
        """The engine's events, with a `usage` note whenever the count has grown.

        A stopped run never reaches `Finished`, so the note is how its tokens are still counted.
        An answer that was cut off has no count of its own, so it is estimated from its length.
        """
        meter = _Meter()
        engine, model_name = _counting(self.engine, request.model, meter)
        counted = isinstance(self.engine, NativeEngine)
        told = 0
        events = cast(AsyncGenerator[EngineEvent], engine.run(request))  # closed on stop
        async with aclosing(events):
            async for event in events:
                used = meter.used()
                total = used.input_tokens + used.output_tokens
                if total - told >= _NOTE_EVERY or (total > told and not meter.open):
                    told = total
                    yield Note("usage", dataclasses.asdict(used))
                if isinstance(event, Started):
                    yield dataclasses.replace(event, model=None)
                    if counted and model_name:
                        # A stop before the first word of the answer must not be free.
                        told = _tokens(len(request.system or "") + len(request.prompt))
                        yield Note("usage", dataclasses.asdict(Usage(told, 0, 0)))
                    continue
                if isinstance(event, Note) and event.kind == "usage_estimated":
                    event = Note(event.kind)
                elif isinstance(event, Finished):
                    if counted:
                        event = _counted(event, meter.used())
                        if told:
                            # The last word on the count: an earlier note may have expected a
                            # call that was never billed.
                            yield Note("usage", dataclasses.asdict(event.usage))
                    if event.error:
                        error = _public(event.error, self.home, model_name)
                        event = dataclasses.replace(event, error=error)
                yield event


_CHARS_PER_TOKEN = 4  # a rough estimate, for answers that never said what they used
_NOTE_EVERY = 250  # tokens between notes while an answer arrives


def _tokens(chars: int) -> int:
    return chars // _CHARS_PER_TOKEN


def _counted(finished: Finished, used: Usage) -> Finished:
    """The run's end with what its model calls used. Nothing sent to a model costs nothing."""
    own = finished.usage
    if used.input_tokens + used.output_tokens > own.input_tokens + own.output_tokens:
        return dataclasses.replace(finished, usage=used)
    if not own.input_tokens + own.output_tokens:
        return dataclasses.replace(finished, usage=Usage(), cost_microusd=0)
    return finished


class _Meter:
    """What one run's model calls used, with an estimate for the call that is still open."""

    def __init__(self) -> None:
        self.answered = Spent()
        self.open = False
        self.sent = 0  # characters of the open call's question
        self.shown = 0  # characters of its answer so far

    def used(self) -> Usage:
        done = self.answered.usage
        return Usage(
            done.input_tokens + _tokens(self.sent),
            done.cached_tokens,
            done.output_tokens + _tokens(self.shown),
        )


class _Counting:
    """A chat model that tells a meter what its calls use."""

    def __init__(self, model: ChatModel, meter: _Meter) -> None:
        self.model = model
        self.meter = meter
        self.name = model.name
        self.priced = model.priced

    async def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> AsyncGenerator[TextDelta | Reply]:
        meter = self.meter
        meter.open, meter.shown = True, 0
        meter.sent = len(system) + sum(
            len(m.text) + sum(len(r.text) for r in m.results) for m in messages
        )
        try:
            async with aclosing(self.model.stream(system, messages, tools)) as parts:
                async for part in parts:
                    if isinstance(part, Reply):
                        meter.answered.add(part.usage, part.cost_microusd)
                        meter.open, meter.sent, meter.shown = False, 0, 0
                    elif isinstance(part, TextDelta):
                        meter.shown += len(part.text)
                    yield part
        except ModelError as error:
            if not error.maybe_billed:
                meter.open, meter.sent, meter.shown = False, 0, 0
            raise


def _counting(engine: Engine, model: str | None, meter: _Meter) -> tuple[Engine, str | None]:
    """A copy of the native engine for one run, whose model reports to `meter`."""
    if not isinstance(engine, NativeEngine):
        return engine, None
    try:
        return engine.watched(model, lambda chosen: _Counting(chosen, meter))
    except ModelError:
        return engine, None  # the engine says why in its own Finished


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
