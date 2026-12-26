"""The harness tools an engine can use: context tools, skill tools and control tools.

Control tools only ask. What happens is decided by the functions `core` passes in, which is
also why no tool here can approve, change a contract, raise a limit or change a skill's status.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from typing import Any, Protocol

from .engines.redact import Redactor
from .home import Home
from .types import ToolContext, ToolError, ToolSpec

MAX_TRIALS = 5  # for one run
_PREFER_FIND = (
    " Use this before searching with grep, glob or reading files one by one: it checks its quotes"
    " against the files and keeps the search text out of your context."
)


_SCHEDULE = (
    "Repeating work, on the person's yes. when: 'weekday 9am'. run: commands, no model."
    " checks: commands, file:PATH[:TEXT]. One per line."
)
_ASK = (
    "Learn about another task of the same work without disturbing it: it never hears of this."
    " Without arguments: who is there. `agent`: how that one stands. With `question`: an answer"
    " from what it was told, said and did, with quotes that code has checked. `tell`: what it must"
    " know; the person gets that and decides."
)
ASK = "ask"
_WORDS = {"type": "string"}
_LIST = {"type": "array", "items": _WORDS}


class Controls(Protocol):
    """Each returns the text the engine sees, or raises `ToolError` to refuse."""

    def propose_next(
        self, context: ToolContext, at: datetime, reason: str, files: Sequence[str] = ()
    ) -> str: ...

    def ask_person(self, context: ToolContext, question: str) -> str: ...

    def try_checks(self, context: ToolContext) -> str: ...

    def request_done(self, context: ToolContext) -> str: ...

    def add_subtask(self, context: ToolContext, goal: str, needs: list[str]) -> str: ...

    def cannot_do(self, context: ToolContext, reason: str) -> str: ...

    def schedule(self, context: ToolContext, action: str, asked: Mapping[str, Any]) -> str:
        """`action` is propose, list or change. `asked` is what the tool was given, cleaned."""
        ...

    def ask(self, context: ToolContext, agent: str, question: str, tell: str) -> str:
        """About another task of the same work. Each of the three may be empty."""
        ...

    def record_skill_use(self, context: ToolContext, digest: str) -> None:
        """Called before a skill's text is handed to the engine."""
        ...


def toolbox(home: Home, controls: Controls | None = None) -> list[ToolSpec]:
    """Every tool for an engine that reaches them over `worker mcp`."""
    tools = _optional(home, "context.tools", "context_tools")
    tools = [
        ToolSpec(t.name, t.description + _PREFER_FIND, t.schema, t.effect, t.handler)
        if t.name == "find"
        else t
        for t in tools
    ]
    tools += task_tools(home, controls)
    names = [tool.name for tool in tools]
    if len(set(names)) != len(names):
        raise ValueError(f"two harness tools have the same name: {sorted(names)}")
    return tools


def task_tools(home: Home, controls: Controls | None) -> list[ToolSpec]:
    """Skill and control tools. Without `controls` there are none: a skill's use must be recorded
    before its text is handed over."""
    if controls is None:
        return []
    skills = _optional(home, "skills.tools", "skill_tools", controls.record_skill_use)
    return skills + control_tools(controls)


def _optional(home: Home, module: str, function: str, *extra: object) -> list[ToolSpec]:
    """The tools of a part of the harness, or none if this build does not have that part."""
    name = f"{__package__}.{module}"
    try:
        loaded = import_module(name)
    except ModuleNotFoundError as error:
        if error.name != name:
            raise
        return []
    tools: list[ToolSpec] = getattr(loaded, function)(home, *extra)
    return list(tools)


def without_change(tools: list[ToolSpec]) -> list[ToolSpec]:
    """For a run that belongs to no schedule, which therefore has none to change."""
    found = []
    for tool in tools:
        if tool.name == "schedule":
            action = {"enum": ["propose", "list"]}
            schema = {**tool.schema, "properties": {**tool.schema["properties"], "action": action}}
            tool = replace(tool, schema=schema)
        found.append(tool)
    return found


def without_ask(tools: list[ToolSpec]) -> list[ToolSpec]:
    """For a task that is alone, which therefore has nobody to ask."""
    return [tool for tool in tools if tool.name != ASK]


def control_tools(controls: Controls) -> list[ToolSpec]:
    def propose_next(context: ToolContext, args: Mapping[str, Any]) -> str:
        reason = _text(args, "reason")
        files = args.get("files", [])
        if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
            raise ToolError("`files` is a list of file names or patterns")
        return controls.propose_next(context, _when(args), reason, files)

    def ask_person(context: ToolContext, args: Mapping[str, Any]) -> str:
        return controls.ask_person(context, _text(args, "question"))

    def try_checks(context: ToolContext, args: Mapping[str, Any]) -> str:
        return controls.try_checks(context)

    def request_done(context: ToolContext, args: Mapping[str, Any]) -> str:
        return controls.request_done(context)

    def add_subtask(context: ToolContext, args: Mapping[str, Any]) -> str:
        needs = args.get("needs", [])
        if not isinstance(needs, list) or not all(isinstance(item, str) for item in needs):
            raise ToolError("`needs` is a list of task ids")
        return controls.add_subtask(context, _text(args, "goal"), needs)

    def cannot_do(context: ToolContext, args: Mapping[str, Any]) -> str:
        return controls.cannot_do(context, _text(args, "reason"))

    def schedule(context: ToolContext, args: Mapping[str, Any]) -> str:
        action = _text(args, "action")
        if action not in ("propose", "list", "change"):
            raise ToolError("`action` is propose, list or change")
        asked: dict[str, Any] = {k: _text(args, k) for k in ("goal", "when") if k in args}
        for key in ("if_changed", "checks", "run"):
            values = args.get(key, [])
            if isinstance(values, str):
                values = [line for line in values.splitlines() if line.strip()]
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ToolError(f"`{key}` is text, one entry per line")
            if values:
                asked[key] = [_text({key: v}, key) for v in values]
        return controls.schedule(context, action, asked)

    def ask(context: ToolContext, args: Mapping[str, Any]) -> str:
        agent, question, tell = (
            _text(args, k) if args.get(k) else "" for k in ("agent", "question", "tell")
        )
        if (question or tell) and not agent:
            raise ToolError("Say in `agent` which one. Without arguments, ask lists them.")
        if question and tell:
            raise ToolError("Give `question` or `tell`, one of the two.")
        return controls.ask(context, agent, question, tell)

    text = {"type": "string", "minLength": 1}
    return [
        _control(
            "propose_next",
            "Say when this same task should be continued (work that comes back again and again is"
            " `schedule`), only when it cannot be finished now because it"
            " really has to wait (for a build, a reply, a date). Do not use it to have the checks"
            " run: they run when you stop, and try_checks runs them now. Give `in_minutes` or"
            " `at`, not both. The harness wakes the task then; do not wait or sleep yourself. The"
            " time is kept inside the person's limits. `files` (or patterns): wake sooner if one"
            " changes.",
            {
                "in_minutes": {"type": "number", "exclusiveMinimum": 0},
                "at": {"type": "string", "description": "ISO 8601 time with a zone or Z"},
                "reason": text,
                "files": _LIST,
            },
            ["reason"],
            propose_next,
        ),
        _control(
            "ask_person",
            "Ask the person who owns this task a question you cannot answer yourself. The task"
            " waits for the answer; finish your run after asking.",
            {"question": text},
            ["question"],
            ask_person,
        ),
        _control(
            "try_checks",
            "Run the checks that decide whether this task is done, now, and see each result. Call"
            " it before you stop, and fix what fails. It takes no arguments and decides nothing:"
            f" the harness checks again when you stop. At most {MAX_TRIALS} times in one run.",
            {},
            [],
            try_checks,
        ),
        _control(
            "request_done",
            "Say you believe the task is finished. The harness then runs the person's checks."
            " Only those checks can mark it done.",
            {},
            [],
            request_done,
        ),
        _control(
            "add_subtask",
            "Split off a part of this task to be worked on by itself. `needs` lists the ids of"
            " subtasks that must be done before it starts.",
            {"goal": text, "needs": {"type": "array", "items": {"type": "string"}}},
            ["goal"],
            add_subtask,
        ),
        _control(
            "cannot_do",
            "Say this task cannot be done as written, and why. The person is told and decides.",
            {"reason": text},
            ["reason"],
            cannot_do,
        ),
        _control(
            "schedule",
            _SCHEDULE,
            {
                "action": {"enum": ["propose", "list", "change"]},
                "goal": _WORDS,
                "when": _WORDS,
                "run": _WORDS,
                "checks": _WORDS,
                "if_changed": _WORDS,
            },
            ["action"],
            schedule,
            chats=True,
            closed=False,  # the handler refuses what it does not know; saying so costs tokens
        ),
        _control(
            ASK, _ASK, {"agent": _WORDS, "question": _WORDS, "tell": _WORDS}, [], ask, closed=False
        ),
    ]


def _control(
    name: str,
    description: str,
    properties: Mapping[str, Any],
    required: list[str],
    run: Callable[[ToolContext, Mapping[str, Any]], str],
    *,
    chats: bool = False,
    closed: bool = True,
) -> ToolSpec:
    def handler(context: ToolContext, args: Mapping[str, Any]) -> str:
        if context.task_id is None and not chats:
            raise ToolError(f"{name} works inside a task. This is a chat.")
        if extra := sorted(set(args) - set(properties)):
            raise ToolError(f"{name} does not take {', '.join(extra)}")
        return run(context, args)

    schema = {
        "type": "object",
        "properties": dict(properties),
        "required": required,
    } | ({"additionalProperties": False} if closed else {})
    return ToolSpec(name, description, schema, "control", handler)


def _text(args: Mapping[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolError(f"`{key}` is needed")
    # The text is stored by the core, so it is cleaned like everything an engine says.
    return Redactor().text(value.strip())


def _when(args: Mapping[str, Any]) -> datetime:
    minutes, at = args.get("in_minutes"), args.get("at")
    if (minutes is None) == (at is None):
        raise ToolError("give `in_minutes` or `at`, one of the two")
    try:
        if minutes is not None:
            if not 0 < float(minutes) < float("inf"):
                raise ValueError
            return datetime.now(UTC) + timedelta(minutes=float(minutes))
        moment = datetime.fromisoformat(str(at))
    except (ValueError, TypeError, OverflowError):
        raise ToolError("that is not a time I can read") from None
    if moment.tzinfo is None:
        raise ToolError("`at` needs a time zone, for example 2027-01-05T09:00:00+05:30")
    return moment.astimezone(UTC)
