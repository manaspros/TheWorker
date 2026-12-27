"""One question to Claude Code, which gets no tools, no settings of the person and no server.

It refuses messages from the person's other sessions, as a run does. It starts in an empty folder
and keeps no session file. The person's sign-in is used, as in a run.
"""

from __future__ import annotations

import tempfile
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

from ..types import EngineEvent, Finished, ToolStarted, Usage
from .stream import run_process

# Claude Code puts the file into the prompt that an @ names, wherever the @ comes from.
_AT, _NOT_AT = "@", "\uff20"


@dataclass(frozen=True)
class ClaudeReader:
    command: tuple[str, ...]
    env: Mapping[str, str] = field(repr=False)
    model: str = "haiku"
    name: str | None = None
    engine: str = "claude"

    def refuses(self, chars: int, max_microusd: int, *, known_cost: bool) -> str | None:
        return None  # it says what it cost, and keeps to --max-budget-usd

    async def read(
        self, system: str, prompt: str, *, timeout_s: float, max_microusd: int
    ) -> Finished:
        from .claude import _Translator, closed  # which offers this reader

        translator = _Translator(resumed=False, previous_cost=None)
        with tempfile.TemporaryDirectory(prefix="worker-ask-") as folder:
            text = Path(folder) / "system.md"
            text.write_text(system, "utf-8")
            empty = Path(folder) / "empty"
            empty.mkdir()
            events = run_process(
                self._argv(closed(Path(folder)), text, max_microusd),
                cwd=empty,
                env=self.env,
                prompt=prompt.replace(_AT, _NOT_AT),
                timeout_s=timeout_s,
                translator=translator,
            )
            async with aclosing(cast(AsyncGenerator[EngineEvent], events)) as those:
                async for event in those:
                    if isinstance(event, ToolStarted):
                        why = "It tried to use a tool, and it has none."
                        return Finished("error", "", Usage(known=False), error=why)
                    if isinstance(event, Finished):
                        return replace(event, text=event.text.replace(_NOT_AT, _AT))
        return Finished("error", "", Usage(known=False), error="It gave no answer.")

    def _argv(self, closed: Sequence[str], system: Path, max_microusd: int) -> list[str]:
        return [
            *self.command,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            *closed,
            "--restricted",
            "--permission-mode",
            "dontAsk",
            "--tools",
            "",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--max-turns",
            "1",
            "--system-prompt-file",
            str(system),
            "--model",
            self.model,
            "--max-budget-usd",
            f"{max_microusd / 1_000_000:.6f}",
        ]
