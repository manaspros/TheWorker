"""A copy of an agent of Claude Code, for one question about it.

`--fork-session` gives the copy an id of its own, and `--no-session-persistence` keeps it off the
disk. It starts with the model, the tools and the folder of the agent, because otherwise the
provider does not find the start of the conversation. No tool of it may run, and three things see to
that, each by itself:

- a hook that refuses every call, also when the hook itself fails (`closed` in claude.py);
- the permission mode, which refuses what no rule allows, and no rule is given. It may let a tool
  read;
- our own server, which names its tools and answers every call with a no.

That they hold has to be shown with the real program, for each version of it (bench/PROTOCOL-5.md).
Until then there are no copies.
"""

from __future__ import annotations

import json
import math
import re
import tempfile
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

from ..context.messages import most_tokens
from ..home import Home
from ..types import Copied, EngineEvent, Finished, ToolFinished, ToolStarted, Usage
from .claude_reader import AT, NOT_AT, sold_elsewhere
from .stream import MCP_NAME, REFUSAL, JsonTranslator, run_process

TURNS = 2
_ANSWER_TOKENS = 2_000  # with its thinking
_LIKELY_ANSWER = 1_000
_ADDED = 3_000  # what Claude Code puts around a question, reckoned high
_SESSION = re.compile(r"[0-9a-fA-F-]{36}")
_SHOWN = "ask.shown.claude"
_COPY_OF = "WORKER_COPY_OF"  # see mcp_server.py
# In microdollars a token, in December 2026: input, a read from the cache, output. Writing to the
# cache costs 1.25 times the input for five minutes, and twice the input for an hour.
_PRICES = {
    "claude-opus-5-6": (4.0, 0.2, 20.0),
    "claude-opus-5-5": (4.0, 0.2, 20.0),
    "claude-sonnet-5-6": (2.0, 0.1, 10.0),
    "claude-sonnet-5-5": (2.0, 0.1, 10.0),
}
_OLDEST = (2, 1, 295)  # the first that knows `onFailure`, by its notes. An older one passes over it
NOT_SHOWN = (
    "Claude Code {version} has not been tried for this. It has to be shown first that no tool of a"
    " copy runs, and that costs a little: see bench/PROTOCOL-5.md."
)


def shown(home: Home) -> str | None:
    """The version with which the trial of bench/copy_trial.py has passed."""
    return home.setting(_SHOWN)


def show(home: Home, version: str) -> None:
    home.set_setting(_SHOWN, version)


def too_old(version: str) -> str | None:
    """Why this version cannot be trusted with a copy, if it cannot."""
    parts = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if parts and tuple(map(int, parts.groups())) >= _OLDEST:
        return None
    return (
        f"A copy needs Claude Code {'.'.join(map(str, _OLDEST))} or newer, and this is {version}."
    )


@dataclass(frozen=True)
class Last:
    """The last request of a session, as its file has it."""

    model: str
    tokens: int
    kept_s: float
    added: int  # tokens at the most of what came after it


def last_request(path: Path) -> Last | str:
    """Or why no copy can start from this file."""
    found: Last | None = None
    message_id: object = None
    whole = False  # whether the file holds the tools and the form of the requests
    for line in path.read_bytes().splitlines(keepends=True):
        if not line.endswith(b"\n"):
            break  # it is being written now
        if b"goal_status" in line:
            return "It has a goal of Claude Code, and a copy would go on with that."
        try:
            record = json.loads(line)
        except ValueError:
            return "Its session file could not be read."
        if not isinstance(record, dict) or record.get("isSidechain"):
            continue
        if record.get("type") == "system" and record.get("subtype") == "compact_boundary":
            found, message_id, whole = None, None, False  # the start of the next request is new
            continue
        note = record.get("attachment")
        if isinstance(note, dict) and note.get("type") == "prompt_snapshot" and "tools" in note:
            whole = True
        answer = record.get("message") if record.get("type") == "assistant" else None
        # One answer is written as several records, each with the same numbers. What the program
        # wrote in the name of the model, about an error, has none.
        if answer and (sent := _sent(answer["usage"])) and answer["id"] != message_id:
            message_id = answer["id"]
            found = Last(str(answer["model"]), sent, _kept_s(answer["usage"]), 0)
        if found is not None and record.get("type") in ("user", "assistant", "attachment"):
            found = replace(found, added=found.added + most_tokens(line.decode("utf-8", "replace")))
    if found is None:
        return "Its provider does not have the start of its conversation any more."
    # Claude Code writes them when the first tool result has come back. Before that a fork makes its
    # first request anew, a little different, and pays for what the provider has under another form.
    return found if whole else "Its session file does not hold its tools yet."


def _sent(usage: Mapping[str, Any]) -> int:
    parts = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return sum(int(usage.get(part) or 0) for part in parts)


def _kept_s(usage: Mapping[str, Any]) -> float:
    """An hour only if this request says so."""
    written = usage.get("cache_creation") or {}
    return 3_600.0 if written.get("ephemeral_1h_input_tokens") else 300.0


def session_file(config: Path, session_id: str) -> Path | None:
    if not _SESSION.fullmatch(session_id):
        return None
    found = [
        path
        for path in (config / "projects").glob(f"*/{session_id}.jsonl")
        if path.is_file() and not path.is_symlink()
    ]
    return found[0] if len(found) == 1 else None


def _failed(why: str) -> Finished:
    return Finished("error", "", Usage(known=False), error=why)


def _ran(*names: str, first: int | None) -> Copied:
    return Copied(_failed("A tool ran in it."), first, names)


@dataclass(frozen=True)
class ClaudeCopy:
    command: tuple[str, ...]
    env: Mapping[str, str] = field(repr=False)
    session_id: str
    run_id: str
    cwd: Path
    last: Last
    access: tuple[str, ...]  # the arguments for its tools, without any rule that allows one
    model_args: tuple[str, ...]
    server: tuple[str, ...]  # the command that starts ours
    home: Path
    engine: str = "claude"

    @property
    def model(self) -> str:
        return self.last.model

    @property
    def kept(self) -> int:
        return self.last.tokens

    @property
    def kept_s(self) -> float:
        return self.last.kept_s

    def _sent(self, tokens: int) -> int:
        return self.last.tokens + self.last.added + tokens + _ADDED + _ANSWER_TOKENS

    def most_tokens(self, tokens: int) -> int:
        return TURNS * (self._sent(tokens) + _ANSWER_TOKENS)

    def _once(self, tokens: int) -> int | None:
        """The highest cost of one request, in microdollars."""
        price = None if sold_elsewhere(self.env) else _PRICES.get(self.model)
        if price is None:
            return None
        # As if it were all written for an hour. That the last request did not do so proves nothing:
        # it can have written nothing at all.
        return math.ceil(self._sent(tokens) * price[0] * 2 + _ANSWER_TOKENS * price[2])

    def cost(self, tokens: int) -> tuple[int, int] | None:
        if (once := self._once(tokens)) is None:
            return None
        _, read, output = _PRICES[self.model]
        likely = self.last.tokens * read * TURNS + _LIKELY_ANSWER * output
        return round(likely), TURNS * once

    async def ask(self, prompt: str, *, timeout_s: float, max_microusd: int) -> Copied:
        from .claude import _Translator, closed  # which offers this copy

        class Watch(_Translator):
            first: int | None = None  # what the provider had kept for the first request

            def _assistant(self, record: dict[str, Any]) -> list[EngineEvent]:
                usage = record["message"].get("usage") or {}
                if self.first is None and not record.get("error"):
                    self.first = usage.get("cache_read_input_tokens")
                return super()._assistant(record)

        watch = Watch(resumed=False, previous_cost=None)
        names: dict[str, str] = {}  # of the calls that nobody has refused yet
        # It looks at its limit between two requests, so it can pass it by one.
        limit = max_microusd - (self._once(most_tokens(prompt)) or 0)
        with tempfile.TemporaryDirectory(prefix="worker-copy-") as folder:
            argv = self._argv(closed(Path(folder), refuse_tools=True), Path(folder), limit)
            async with aclosing(self.start(argv, prompt, watch, timeout_s)) as those:
                async for event in those:
                    if isinstance(event, ToolStarted):
                        names[event.id] = event.name
                    if isinstance(event, ToolFinished):
                        name = names.pop(event.id, "a tool")
                        # One that ends with an error of its own can have changed something before.
                        if event.ok or REFUSAL not in event.output:
                            return _ran(name, first=watch.first)
                    if isinstance(event, Finished):
                        if names:
                            return _ran(*names.values(), first=watch.first)
                        said = replace(event, text=event.text.replace(NOT_AT, AT))
                        return Copied(said, watch.first)
        return Copied(_failed("It gave no answer."), None)

    def start(
        self, argv: Sequence[str], prompt: str, translator: JsonTranslator, timeout_s: float
    ) -> AsyncGenerator[EngineEvent]:
        events = run_process(
            argv,
            cwd=self.cwd,
            env={
                **self.env,
                "CLAUDE_CODE_DISABLE_CRON": "1",  # its schedules stay with the agent
                "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(_ANSWER_TOKENS),
            },
            prompt=prompt.replace(AT, NOT_AT),
            timeout_s=timeout_s,
            translator=translator,
        )
        return cast(AsyncGenerator[EngineEvent], events)

    def _argv(self, closed: Sequence[str], folder: Path, max_microusd: int) -> list[str]:
        program, *args = self.server
        env = {"WORKER_HOME": str(self.home), _COPY_OF: self.run_id}
        ours = {"type": "stdio", "command": program, "args": args, "env": env}
        servers = folder / "mcp.json"
        servers.write_text(json.dumps({"mcpServers": {MCP_NAME: ours}}), "utf-8")
        return [
            *self.command,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            *closed,
            *self.access,
            "--mcp-config",
            str(servers),
            *self.model_args,
            "--max-turns",
            str(TURNS),
            "--max-budget-usd",
            f"{max(1, max_microusd) / 1_000_000:.6f}",
            "--no-session-persistence",
            "--fork-session",
            "--resume",
            self.session_id,
        ]
