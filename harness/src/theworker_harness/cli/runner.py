"""Run due work while showing one task's events, and print a task's log."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ..store import events
from ..types import Finished, Note, TextDelta, ToolFinished, ToolStarted
from . import render
from .chat import Printer
from .output import clean, say

if TYPE_CHECKING:
    from ..home import Home
    from ..types import Engine

_PAGE = 500


class Follower:
    """Prints the events of one task that arrive after `seq`."""

    def __init__(self, home: Home, task_id: str, seq: int = 0, *, brief: bool = False) -> None:
        # Brief: a closing report follows, so what it says anyway is left out.
        self.brief = brief
        self.home = home
        self.task_id = task_id
        self.seq = seq
        self.printer = Printer()

    def drain(self) -> None:
        while True:
            found = events.after(
                self.home.db,
                self.home.owner,
                self.seq,
                task_id=self.task_id,
                limit=_PAGE,
            )
            for event in found:
                self.seq = event.seq
                self.show(event)
            if len(found) < _PAGE:
                return

    def show(self, event: events.Event) -> None:
        data = event.data
        printer = self.printer
        if event.type == "text":
            printer.show(TextDelta(str(data.get("text", ""))))
        elif event.type == "tool_started":
            given = data.get("input")
            printer.show(
                ToolStarted(
                    str(data.get("id")),
                    str(data.get("name")),
                    given if isinstance(given, Mapping) else {},
                )
            )
        elif event.type == "tool_finished":
            printer.show(
                ToolFinished(str(data.get("id")), bool(data.get("ok")), str(data.get("output", "")))
            )
        elif event.type == "note" and data.get("kind") == "access_not_enforced":
            return  # said once, when the task was made
        elif event.type == "note":
            inner = data.get("data")
            printer.show(Note(str(data.get("kind")), inner if isinstance(inner, Mapping) else {}))
        elif event.type == "started":
            if data.get("model"):
                printer.line(f"  model: {clean(str(data['model']))}")
        elif event.type == "finished":
            printer.show(
                Finished(data.get("status", "ok"), "", error=data.get("error"), cost_microusd=None)
            )
        elif _worth_a_line(event.type, data, brief=self.brief):
            line = render.event_line(event.type, data)
            if line:
                printer.line(f"  {line}")


def _worth_a_line(type_: str, data: Mapping[str, object], *, brief: bool) -> bool:
    if type_ == "engine_chosen":
        # "attempt 1 with X" says which; the reason matters only when evidence changed it.
        return "clearly better than" in str(data.get("why", ""))
    if type_ == "message" and data.get("role") == "agent":
        return False  # its text has been shown already
    return not brief or type_ not in (
        "task.waiting",
        "task.closed",
        "task.created",
        "question",
        "message",
        "proof",
        "proposal",
    )


def _last_seq(home: Home, task_id: str) -> int:
    row = home.db.read().execute("SELECT max(seq) FROM events WHERE task_id = ?", (task_id,))
    return row.fetchone()[0] or 0


async def one_pass(home: Home, engines: Mapping[str, Engine], follower: Follower) -> list[str]:
    """Work until nothing is due, printing the followed task as it goes."""
    from ..core import tick

    work = asyncio.create_task(tick.tick(home, engines))
    try:
        while not work.done():
            await asyncio.wait({work}, timeout=0.15)
            follower.drain()
        return work.result()
    finally:
        if not work.done():
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
        follower.drain()
        follower.printer.end()


async def run(
    home: Home, engines: Mapping[str, Engine], task_id: str, *, watch: bool = False
) -> None:
    from ..core import tasks, work

    # A watched task has several attempts, and each one's check result matters.
    follower = Follower(home, task_id, _last_seq(home, task_id), brief=not watch)
    while True:
        others = [t for t in await one_pass(home, engines, follower) if t != task_id]
        if others:
            names = ", ".join(render.short(t) for t in others)
            say(f"  (other tasks were due and ran too: {names})")
        if why := work.held(home):
            say(f"  {why}")
            return
        task = tasks.get(home, home.owner, task_id)
        if not watch or not _continues_alone(task.status, task.waiting_kind) or not task.wake:
            return
        say(f"  Waiting until {render.clock(task.wake.due_at)}. Ctrl+C leaves; the task is kept.")
        # Looks again often: an answer or a wake from another terminal moves the time.
        while task.wake and (left := (task.wake.due_at - datetime.now(UTC)).total_seconds()) > 0:
            await asyncio.sleep(min(left, 5.0))
            if why := work.held(home):
                say(f"  {why}")
                return
            task = tasks.get(home, home.owner, task_id)
        if task.status in ("running", "waiting_wake", "waiting_on"):
            await asyncio.sleep(1.0)
            follower.drain()


def _continues_alone(status: str, waiting_kind: str | None) -> bool:
    if status == "waiting_on":
        return waiting_kind in ("event", "subtasks")
    return status in ("running", "waiting_wake")


def print_log(home: Home, task_id: str, *, follow: bool, as_json: bool) -> None:
    import time

    from ..core import tasks

    follower = Follower(home, task_id)
    while True:
        if as_json:
            found = events.after(home.db, home.owner, follower.seq, task_id=task_id, limit=_PAGE)
            for event in found:
                follower.seq = event.seq
                print(json.dumps(asdict(event)), flush=True)
            if len(found) == _PAGE:
                continue
        else:
            _print_history(follower)
        task = tasks.get(home, home.owner, task_id)
        if not follow or not _continues_alone(task.status, task.waiting_kind):
            follower.printer.end()
            return
        time.sleep(0.5)


def _print_history(follower: Follower) -> None:
    """Like `drain`, with the local time in front of each event that stands on its own line."""
    while True:
        found = events.after(
            follower.home.db,
            follower.home.owner,
            follower.seq,
            task_id=follower.task_id,
            limit=_PAGE,
        )
        for event in found:
            follower.seq = event.seq
            if event.type not in ("text", "tool_started", "tool_finished", "note", "finished"):
                if not _worth_a_line(event.type, event.data, brief=False):
                    continue
                at = datetime.fromisoformat(event.at).astimezone().strftime("%m-%d %H:%M:%S")
                line = render.event_line(event.type, event.data)
                if event.type == "started":
                    line = f"engine started ({event.data.get('model') or 'model unknown'})"
                if line:
                    follower.printer.line(f"{at}  {line}")
            else:
                follower.show(event)
        if len(found) < _PAGE:
            return
