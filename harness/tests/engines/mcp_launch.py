"""`worker mcp` as the tests start it: recording controls in place of the core's."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from theworker_harness import mcp_server
from theworker_harness.home import Home
from theworker_harness.toolbox import Controls, toolbox
from theworker_harness.types import ToolContext, ToolSpec


class Recorder:
    def __init__(self, home: Home) -> None:
        self.log = home.path / "calls.jsonl"

    def record(self, name: str, context: ToolContext, **args: Any) -> str:
        with self.log.open("a", encoding="utf-8") as file:
            line = {"tool": name, "task_id": context.task_id, "args": args}
            file.write(json.dumps(line, default=str) + "\n")
        return f"{name} recorded"

    def propose_next(
        self, context: ToolContext, at: datetime, reason: str, files: Sequence[str] = ()
    ) -> str:
        return self.record("propose_next", context, at=at, reason=reason, files=files)

    def ask_person(self, context: ToolContext, question: str) -> str:
        return self.record("ask_person", context, question=question)

    def request_done(self, context: ToolContext) -> str:
        return self.record("request_done", context)

    def try_checks(self, context: ToolContext) -> str:
        return self.record("try_checks", context)

    def add_subtask(self, context: ToolContext, goal: str, needs: list[str]) -> str:
        return self.record("add_subtask", context, goal=goal, needs=needs)

    def cannot_do(self, context: ToolContext, reason: str) -> str:
        return self.record("cannot_do", context, reason=reason)

    def schedule(self, context: ToolContext, action: str, asked: Mapping[str, Any]) -> str:
        return self.record("schedule", context, action=action, asked=asked)

    def ask(self, context: ToolContext, agent: str, question: str, tell: str) -> str:
        return self.record("ask", context, agent=agent, question=question, tell=tell)

    def record_skill_use(self, context: ToolContext, digest: str) -> None:
        self.record("skill_use", context, digest=digest)


def logged_find(home: Home, controls: Controls) -> list[ToolSpec]:
    """The real tools, with each call of `find` written down too."""
    recorder = Recorder(home)

    def logged(spec: ToolSpec) -> ToolSpec:
        def handler(context: ToolContext, args: Any) -> str:
            recorder.record("find", context, **args)
            return spec.handler(context, args)

        return replace(spec, handler=handler) if spec.name == "find" else spec

    return [logged(spec) for spec in toolbox(home, controls)]


if __name__ == "__main__":
    mcp_server.toolbox = logged_find  # type: ignore[attr-defined,assignment]
    opened = Home.open()
    sys.exit(mcp_server.serve(opened, Recorder(opened)))
