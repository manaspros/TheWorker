"""Drive an engine to exactly one finish, and store what it says while it works."""

from __future__ import annotations

import asyncio
import math
import re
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
_REFUSED = {
    "down": "The provider does not answer. TheWorker tries again by itself.",
    "limited": "A limit of the provider is reached. TheWorker goes on by itself when it ends.",
    "money": "The provider has no credit left, or a spending limit is reached. Put that right."
    " TheWorker also tries again every hour.",
    "key": "The provider refused the key or the sign-in. Put that right. TheWorker also tries"
    " again every hour.",
}
_UNTOLD = "The run stopped with an error. The log on the computer that ran it has the details."
_PLAIN = (_UNTOLD, "It was stopped.", "error", "timeout", "cancelled")
_OURS = re.compile(
    r"The engine stopped without an answer\."
    r"|It took too long and was stopped\."
    r"|It used more memory than the limit of [\d.]+ [MG]B and was stopped\."
    r"|stopped after \d+ tool calls \(turn limit\)"
    r"|That conversation is not on this machine\. Start a new one\."
    r"|That conversation belongs to someone else\."
    r"|The model gave no answer\. Run it again\."
    r"|This task has a money limit, but [\w.:/ -]+ has no price in the config\."
    r" Add its price, or remove the limit\."
    # What the built-in engine says of the operator's own settings.
    r"|There is no model '[\w.:/-]+'(?: on this server| in [^\n]+?)\.(?: It has: [\w.:/, -]+\.)?"
    r"|No model is set\. (?:In [^\n]+?|On this server), add one under \[models\] and name it as"
    r" `model` under \[engines\.native\]\."
)
# Notes that quote a provider or a program, and what of each the page may have.
_WORDS_OF_OTHERS: dict[str, tuple[str, ...]] = {
    "engine_error": (),
    "unreadable_output": (),
    "retry": ("attempt",),
    "rate_limit": ("status", "resetsAt"),
}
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
                "stopped": event.stopped,
                "retry_at": event.retry_at.isoformat() if event.retry_at else None,
            }


def plain_error(status: str, stopped: str | None, error: str | None) -> str | None:
    """What the page is told about a run that did not succeed. A provider's or a program's own words
    can hold addresses and keys, so they stay in the log. Only sentences of ours pass."""
    if status == "ok" or not (error or stopped):
        return None
    if stopped in _REFUSED:
        return _REFUSED[stopped]
    if status == "timeout":
        return "It took too long and was stopped."
    if status == "cancelled":
        return "It was stopped."
    if error and _OURS.fullmatch(error):
        return error
    return _UNTOLD


def for_reader(type_: str, data: dict[str, Any]) -> dict[str, Any]:
    """A stored event without what a provider or a program said about a failure."""
    if type_ == "message" and data.get("role") == "harness":
        return data | {"text": _without_words(str(data.get("text", "")))}
    if type_ == "notice" and data.get("about") == "engine":
        return data | {"text": str(data.get("text", "")).partition(" It said: ")[0]}
    if type_ == "finished":
        why = plain_error(data.get("status", "ok"), data.get("stopped"), data.get("error"))
        return data | {"error": why}
    if type_ == "note" and data.get("kind") in _WORDS_OF_OTHERS:
        inner = data.get("data") or {}
        kept = {key: inner[key] for key in _WORDS_OF_OTHERS[data["kind"]] if key in inner}
        return data | {"data": kept}
    return data


def _without_words(text: str) -> str:
    """The harness's message that an engine did not finish, as the page may have it."""
    text = text.replace("The harness", "TheWorker")  # what older versions stored
    engine, failed, why = text.partition(" did not finish: ")
    if not failed or " " in engine:
        return text
    ours = why in _REFUSED.values() or why in _PLAIN or _OURS.fullmatch(why)
    return text if ours else f"{engine}{failed}{_UNTOLD}"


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
