"""Drive an engine to exactly one finish, and store what it says while it works."""

from __future__ import annotations

import asyncio
import math
import sqlite3
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import suppress
from typing import Any

from ..home import Home
from ..store.events import emit
from ..types import (
    Engine,
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
)

_MAX_TEXT = 20_000
_LARGEST_JSON_INT = 2**53 - 1


async def drive(engine: Engine, request: RunRequest) -> AsyncGenerator[EngineEvent]:
    """The engine's events, then one `Finished`, whatever the engine does.

    Engines keep their own time limit and can then still report usage. This limit, a little later,
    is for one that does not.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + request.timeout_s + min(5.0, request.timeout_s)
    finish = Finished(status="error", text="", error="The engine stopped without an answer.")
    said = ""
    events = engine.run(request)
    try:
        while True:
            event = await asyncio.wait_for(anext(events), max(0.0, deadline - loop.time()))
            if isinstance(event, Finished):
                finish = event
                break
            if isinstance(event, TextDelta):
                said = (said + event.text)[-_MAX_TEXT:]
            yield event
    except StopAsyncIteration:
        pass
    except TimeoutError:
        finish = Finished(status="timeout", text=said, error="It took too long and was stopped.")
    except Exception as error:
        why = str(error) or type(error).__name__
        finish = Finished(status="error", text=said, error=f"The engine broke: {why}")
    finally:
        # Also when our reader leaves early: the engine must not go on alone.
        close = getattr(events, "aclose", None)
        if close is not None:
            with suppress(Exception):
                await close()
    yield finish


class Recorder:
    """Stores events in small batches. `guard` raises if this worker may no longer write."""

    def __init__(
        self,
        home: Home,
        owner: str,
        run_id: str,
        guard: Callable[[sqlite3.Connection], None],
        *,
        task_id: str | None = None,
        chat_id: str | None = None,
    ) -> None:
        self._home = home
        self._owner = owner
        self._run_id = run_id
        self._guard = guard
        self._task_id = task_id
        self._chat_id = chat_id
        self._waiting: list[tuple[str, dict[str, Any]]] = []

    def add(self, event: EngineEvent) -> None:
        type_, data = as_row(event)
        if type_ == "text" and self._waiting and self._waiting[-1][0] == "text":
            self._waiting[-1][1]["text"] += data["text"]
        else:
            self._waiting.append((type_, data))

    def flush(self) -> None:
        if not self._waiting:
            return
        with self._home.db.tx() as tx:
            self.flush_in(tx)

    def flush_in(self, tx: sqlite3.Connection) -> None:
        self._guard(tx)
        for type_, data in self._waiting:
            emit(
                tx,
                self._owner,
                type_,
                _storable(data),
                task_id=self._task_id,
                chat_id=self._chat_id,
                run_id=self._run_id,
            )
        self._waiting = []


def as_row(event: EngineEvent) -> tuple[str, dict[str, Any]]:
    """The stored type and data. An engine chooses the data, never the type."""
    match event:
        case Started():
            return "started", {"session_id": event.session_id, "model": event.model}
        case TextDelta():
            return "text", {"text": event.text}
        case ToolStarted():
            return "tool_started", {
                "id": event.id,
                "name": event.name,
                "input": dict(event.input),
            }
        case ToolFinished():
            return "tool_finished", {"id": event.id, "ok": event.ok, "output": event.output}
        case Note():
            return "note", {"kind": event.kind, "data": dict(event.data)}
        case Finished():
            return "finished", {
                "status": event.status,
                "text": event.text,
                "error": event.error,
                "cost_microusd": event.cost_microusd,
            }


def _storable(value: Any) -> Any:
    """What canonical JSON can hold: engines may send anything."""
    if isinstance(value, str):
        text = value if len(value) <= _MAX_TEXT else value[:_MAX_TEXT] + " ..."
        return text.encode("utf-8", "replace").decode()
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) <= _LARGEST_JSON_INT else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Mapping):
        return {_storable(str(k)): _storable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [_storable(v) for v in value]
    return _storable(str(value))
