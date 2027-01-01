"""The control tools' way into the core. See `toolbox.Controls`.

Everything here is a request by an engine. Nothing approves, closes a task, or touches a contract,
a limit or an access level (R3).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from ..engines import outward
from ..home import Home
from ..skills import registry as skills
from ..types import (
    CommandCheck,
    Contract,
    FileCheck,
    FilesLook,
    HttpLook,
    Look,
    ToolContext,
    ToolError,
)
from . import asking, hold, life, orchestrate, schedule, schedules, tasks, trials, watches
from .errors import CoreError


class EngineControls:
    def __init__(self, home: Home) -> None:
        self._home = home

    def propose_next(
        self, context: ToolContext, at: datetime, reason: str, files: Sequence[str] = ()
    ) -> str:
        """With `files`, the task continues when one of them changes, and at `at` in any case."""
        with _refusals():
            task_id = _task(context)
            workspace = life.load(self._home.db.read(), task_id).workspace
            watch = watches.for_wait(workspace, files) if files else None
            chosen = schedule.propose(
                self._home, task_id, at, reason, run_id=context.run_id, watch=watch
            )
        moved = "" if chosen == at else " That is the nearest time the person's limits allow."
        sooner = ", or as soon as one of these files changes" if files else ""
        return (
            f"If the checks do not pass, the task continues at {chosen.isoformat()}{sooner}.{moved}"
        )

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

    def schedule(self, context: ToolContext, action: str, asked: Mapping[str, Any]) -> str:
        with _refusals():
            if action == "list":
                return self._mine(context)
            return self._ask(context, action, asked)

    def ask(self, context: ToolContext, agent: str, question: str, tell: str) -> str:
        with _refusals():
            task_id = _task(context)
            tasks.running(self._home.db.read(), task_id, context.run_id)
            asker = asking.asker_of(self._home, context.owner, task_id, context.run_id)
            if not agent:
                return asking.listing(self._home, asker)
            if tell:
                return asking.must_know(self._home, asker, agent, tell)
            if question:
                return asking.ask(self._home, asker, agent, question)
            return asking.state(self._home, asker, agent)

    def _mine(self, context: ToolContext) -> str:
        from .when import describe, describe_rule

        lines = []
        for s in schedules.mine(self._home, context):
            state = {"on": "runs", "paused": "paused", "proposed": "waits for the person's yes"}
            times = ", ".join(describe(t, s.tz) for t in s.next[:3])
            lines.append(
                f"{schedules.short(s.task.id)}: {s.task.title!r}, {describe_rule(s.rule)},"
                f" {state[s.state]}{f', next {times}' if times else ''}"
            )
        return "\n".join(lines) or "There is no schedule of yours."

    def _ask(self, context: ToolContext, action: str, asked: Mapping[str, Any]) -> str:
        from . import when as words
        from .commands import split_command

        tz = words.local_zone()
        try:
            rule = words.parse_every(asked["when"]) if "when" in asked else None
            checks = [_check(c) for c in asked.get("checks", [])]
        except (words.WhenError, ValueError) as error:
            raise ToolError(str(error)) from error
        look = _look(asked.get("if_changed", []))
        try:
            commands = [split_command(c) for c in asked.get("run", [])]
        except ValueError as error:
            raise ToolError(str(error)) from error
        if action == "change":
            if checks or commands or "goal" in asked:
                raise ToolError("`change` takes `when` and `if_changed` only")
            task_id = schedules.change(self._home, context, rule=rule, look=look)
            then = "The old one holds until the person says yes."
        else:
            if "goal" not in asked or rule is None:
                raise ToolError(
                    '`propose` needs a `goal` and a `when` such as "weekday 9am", "day 18:00" or'
                    ' "2h"'
                )
            task_id = schedules.propose(
                self._home,
                context,
                goal=asked["goal"],
                rule=rule,
                tz=tz,
                checks=Contract(checks=checks) if checks else Contract(),
                look=look,
                commands=commands,
            )
            then = "Nothing runs until the person says yes."
        name = schedules.short(task_id)
        return (
            f"Asked. {then} Tell them: `worker schedule show {name}` shows it, `worker approve"
            f" {name}` allows it."
        )

    def held(self, context: ToolContext, argv: Sequence[str]) -> str | None:
        """Why the built-in engine may not start this program now (`hold.py`), or None. Not a
        tool: `native/files.py` asks before it starts one."""
        found = outward.settings(self._home)
        if not found.applies(context.access):
            return None
        hit = outward.held_argv(argv, found.patterns)
        if hit is None:
            return None
        folder = str(context.workspace)
        return hold.refusal(self._home, context.run_id, hit, list(argv), folder)

    def record_skill_use(self, context: ToolContext, digest: str) -> None:
        skills.record_use(self._home, context, digest)


def _check(given: str) -> Any:
    """A command that must exit 0, or `file:PATH[:TEXT]`."""
    from .commands import split_command

    if not given.startswith("file:"):
        return CommandCheck(argv=split_command(given))
    path, _, contains = given.removeprefix("file:").partition(":")
    return FileCheck(path=path, contains=contains or None)


def _task(context: ToolContext) -> str:
    if context.task_id is None:
        raise ToolError("This works inside a task. This is a chat.")
    return context.task_id


def _look(changed: Sequence[str]) -> Look | None:
    if not changed:
        return None
    if len(changed) == 1 and changed[0].startswith(("http://", "https://")):
        return HttpLook(url=changed[0])
    return FilesLook(patterns=list(changed))


@contextmanager
def _refusals() -> Iterator[None]:
    try:
        yield
    except CoreError as error:
        raise ToolError(str(error)) from error
