"""The record of a task from our own log: the same for every engine."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from core_support import Fake, make

from theworker_harness.context.own_log import of_task
from theworker_harness.context.record import MAX_TOKENS
from theworker_harness.core import tasks, tick
from theworker_harness.home import Home
from theworker_harness.types import (
    EngineEvent,
    Finished,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
)

pytest_plugins = ("core_fixtures",)

BECAUSE = "I chose port 4117, because 4000 is taken by the printer."
READS = {
    "claude": ToolStarted("1", "Read", {"file_path": "ports.ini"}),
    "codex": ToolStarted("1", "command_execution", {"command": "type ports.ini"}),
    "native": ToolStarted("1", "read_file", {"path": "ports.ini"}),
    "command": None,  # it only prints
}


class Speaker(Fake):
    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        yield Started("s")
        if tool := READS[self.name]:
            yield tool
            yield ToolFinished(tool.id, True, "what the file says")
        for part in (BECAUSE[:20], BECAUSE[20:]):  # words arrive in pieces
            yield TextDelta(part)
        yield Finished("ok", BECAUSE, cost_microusd=1)


@pytest.mark.parametrize("name", READS)
async def test_every_engine_leaves_a_record_that_can_be_quoted(
    home: Home, workspace: Path, name: str
) -> None:
    task_id = make(home, workspace, engine=name)
    await tick.tick(home, {name: Speaker(name=name)})
    tasks.answer(home, "local", task_id, "Use IPv6 too.")
    record = of_task(home.db.read(), task_id)
    text = record.view("why that port", MAX_TOKENS)
    for there in ("Do the thing", BECAUSE, "Use IPv6 too.", "They did not pass."):
        assert there in text
    assert ("ports.ini" in text) == (name != "command")
    assert "what the file says" not in text
    assert record.quoted(record.steps, BECAUSE)
    assert record.open_tool is None
