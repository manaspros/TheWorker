"""The extra limits of hosted mode: nothing runs on the server, and each person has a cap (R11)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..home import Home
from ..types import Capabilities, Check, Engine, EngineEvent, Finished, RunRequest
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
        return self.engine.probe()

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        owner = views.run_owner(self.home, request.run_id)
        if owner is None:
            refusal = "This run has no owner on record, so it was not started."
        elif views.tokens_since(self.home, owner, views.day_start()) >= self.limits.daily_tokens:
            refusal = "Today's token limit is used up. It resets at 00:00 UTC."
        else:
            async for event in self.engine.run(dataclasses.replace(request, access="read_only")):
                yield event
            return
        yield Finished(status="error", text="", error=refusal)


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
