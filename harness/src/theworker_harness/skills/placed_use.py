"""A skill that was placed into Claude Code or Codex and that a run of this harness loaded.

Counted only from what the engine's events show: Claude's `Skill` tool, or a read of that
`SKILL.md`, that ended well, of a copy that is still as it was placed. Never from a guess: a command
that only names the file, as Codex reads files, is not counted (docs/SKILLS.md).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..home import Home
from ..types import EngineEvent, ToolContext, ToolFinished, ToolStarted
from . import place, registry

_READS = {"Read": "file_path", "read_file": "path"}
_log = logging.getLogger(__name__)


class Watch:
    """For one run. `see` is called with each of its events and never raises: only a count is at
    stake."""

    def __init__(self, home: Home, context: ToolContext) -> None:
        self._home = home
        self._context = context
        self._asked: dict[str, str] = {}  # id of the call to the digest it would load

    def see(self, event: EngineEvent) -> None:
        try:
            if isinstance(event, ToolStarted):
                if digest := self._named(event.name, event.input):
                    self._asked[event.id] = digest
            elif isinstance(event, ToolFinished) and event.id in self._asked:
                digest = self._asked.pop(event.id)
                if event.ok:
                    registry.record_use(self._home, self._context, digest)
        except Exception:
            _log.exception("run %s: could not count a placed skill", self._context.run_id)

    def _named(self, tool: str, given: Mapping[str, Any]) -> str | None:
        if tool == "Skill":
            name = given.get("skill")
            if not isinstance(name, str) or not name or any(c in name for c in "/\\:."):
                return None
            # Claude Code takes the name; where two folders have it, both must be the same copy.
            found = [
                folder / ".claude" / "skills" / name
                for folder in (self._context.workspace, Path.home())
            ]
            there = [path for path in found if (path / "SKILL.md").exists()]
            digests = {place.unchanged(self._home, path) for path in there}
            return digests.pop() if len(digests) == 1 else None
        key = _READS.get(tool)
        said = given.get(key) if key else None
        if not isinstance(said, str):
            return None
        path = Path(said) if Path(said).is_absolute() else self._context.workspace / said
        if path.name != "SKILL.md":
            return None
        return place.unchanged(self._home, path.parent)
