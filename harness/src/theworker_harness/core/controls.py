"""The control tools' way into the core. See `toolbox.Controls`.

Everything here is a request by an engine. Nothing approves, closes a task, or touches a contract,
a limit or an access level (R3).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from ..home import Home
from ..skills import registry as skills
from ..types import ToolContext, ToolError
from . import orchestrate, schedule, tasks, trials
from .errors import CoreError


class EngineControls:
    def __init__(self, home: Home) -> None:
        self._home = home

    def propose_next(self, context: ToolContext, at: datetime, reason: str) -> str:
        with _refusals():
            chosen = schedule.propose(self._home, _task(context), at, reason, run_id=context.run_id)
        moved = "" if chosen == at else " That is the nearest time the person's limits allow."
        return f"If the checks do not pass, the task continues at {chosen.isoformat()}.{moved}"

    def ask_person(self, context: ToolContext, question: str) -> str:
        with _refusals():
            tasks.ask_person(self._home, _task(context), question, run_id=context.run_id)
        return "The person will see your question when this run ends. End it now."

    def try_checks(self, context: ToolContext) -> str:
        with _refusals():
            return trials.ask(self._home, _task(context), context.run_id)

    def request_done(self, context: ToolContext) -> str:
        with _refusals():
            tasks.request_done(self._home, _task(context), run_id=context.run_id)
        return "The checks run when this run ends. They decide."

    def add_subtask(self, context: ToolContext, goal: str, needs: list[str]) -> str:
        with _refusals():
            task_id = orchestrate.add_subtask(
                self._home, _task(context), goal, needs, run_id=context.run_id
            )
        return f"Added subtask {task_id}. This task continues when its subtasks have ended."

    def cannot_do(self, context: ToolContext, reason: str) -> str:
        with _refusals():
            tasks.cannot_do(self._home, _task(context), reason, run_id=context.run_id)
        return "The person will see your reason and decide. End this run now."

    def record_skill_use(self, context: ToolContext, digest: str) -> None:
        skills.record_use(self._home, context, digest)


def _task(context: ToolContext) -> str:
    if context.task_id is None:
        raise ToolError("This works inside a task. This is a chat.")
    return context.task_id


@contextmanager
def _refusals() -> Iterator[None]:
    try:
        yield
    except CoreError as error:
        raise ToolError(str(error)) from error
