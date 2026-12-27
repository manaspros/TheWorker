"""One question to Claude Code, which gets no tools, no settings of the person and no server.

It refuses messages from the person's other sessions, as a run does. It starts in an empty folder
and keeps no session file. The person's sign-in is used, as in a run.
"""

from __future__ import annotations

import math
import tempfile
from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

from ..context.messages import most_tokens
from ..types import EngineEvent, Finished, ToolStarted, Usage, too_dear
from .stream import run_process

# Claude Code puts the file into the prompt that an @ names, wherever the @ comes from.
AT, NOT_AT = "@", "\uff20"
# The smallest model by its whole name, so that its price is known: in December 2026, in
# microdollars a token, $0.10 and $0.50 for a million. Writing to the cache for an hour costs twice
# the input, and above 100,000 tokens of input everything costs five times as much.
_SMALLEST = "claude-haiku-5-5"
_WRITE, _OUTPUT = 0.2, 0.5
_LONG, _LONG_TIMES = 100_000, 5
_ADDED = 3_000  # what Claude Code puts around the request, reckoned high
_ANSWER_TOKENS = 4_000  # with its thinking, which cannot be switched off for this model
# Then somebody else sells the model, or sends the request elsewhere, at a price of their own.
_SOLD_ELSEWHERE = ("CLAUDE_CODE_USE_", "ANTHROPIC_BASE_URL", "ANTHROPIC_DEFAULT_")
_BRIEF = {
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(_ANSWER_TOKENS),
    "CLAUDE_CODE_EFFORT_LEVEL": "low",
    "MAX_THINKING_TOKENS": "0",
}


@dataclass(frozen=True)
class ClaudeReader:
    command: tuple[str, ...]
    env: Mapping[str, str] = field(repr=False)
    name: str | None = None
    engine: str = "claude"

    @property
    def _priced(self) -> bool:
        return not sold_elsewhere(self.env)

    @property
    def model(self) -> str:
        return _SMALLEST if self._priced else "haiku"

    def refuses(self, tokens: int, max_microusd: int, *, known_cost: bool) -> str | None:
        """It must be able to ask twice: when an answer is cut off, Claude Code asks for the rest by
        itself, and it looks at its limit only between two requests."""
        if not self._priced:
            return "Its price is not known, and there is a money limit." if known_cost else None
        return too_dear(max_microusd) if 2 * _once(tokens) > max_microusd else None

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
            once = _once(most_tokens(system + prompt)) if self._priced else 0
            events = run_process(
                self._argv(closed(Path(folder)), text, max_microusd - once),
                cwd=empty,
                env={**self.env, **_BRIEF},
                prompt=prompt.replace(AT, NOT_AT),
                timeout_s=timeout_s,
                translator=translator,
            )
            async with aclosing(cast(AsyncGenerator[EngineEvent], events)) as those:
                async for event in those:
                    if isinstance(event, ToolStarted):
                        why = "It tried to use a tool, and it has none."
                        return Finished("error", "", Usage(known=False), error=why)
                    if isinstance(event, Finished):
                        return replace(event, text=event.text.replace(NOT_AT, AT))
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
            f"{max(1, max_microusd) / 1_000_000:.6f}",
        ]


def sold_elsewhere(env: Iterable[str]) -> bool:
    """Whether these variables send Claude Code to somebody whose prices we do not know."""
    return any(name.upper().startswith(_SOLD_ELSEWHERE) for name in env)


def _once(tokens: int) -> int:
    """The highest cost of one request, in microdollars."""
    tokens += _ADDED
    cost = tokens * _WRITE + _ANSWER_TOKENS * _OUTPUT
    return math.ceil(cost * (_LONG_TIMES if tokens > _LONG else 1))
