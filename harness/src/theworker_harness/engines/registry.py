"""Which engines this machine has, from `[engines]` in config.toml.

[engines.claude]                 # also codex and native; all three are on by default
enabled = true
model = "haiku"
effort = "low"
pass_env = ["ANTHROPIC_API_KEY"] # variables of yours the engine may see; none by default

[engines.mytool]                 # any command
argv = ["mytool", "--headless"]
prompt = "stdin"                 # or "file", with {prompt_file} in argv
output = "text"                  # or "jsonl", with text_key

[engines.gemini]
preset = "gemini"
"""

from __future__ import annotations

import copy
import tomllib
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import fields
from typing import Any

from ..home import Home
from ..toolbox import Controls, task_tools
from ..types import Engine, EngineEvent, RunRequest
from .claude import ClaudeEngine
from .codex import CodexEngine
from .command import PRESETS, CommandEngine, CommandSpec, preset

_AGENTS: dict[str, type[ClaudeEngine] | type[CodexEngine]] = {
    "claude": ClaudeEngine,
    "codex": CodexEngine,
}


class ConfigError(ValueError):
    pass


def load(
    home: Home, *, hosted: bool = False, controls: Controls | None = None
) -> dict[str, Engine]:
    """Engines by name. Hosted mode gets the engines that do not run on this computer (R11).

    `controls` gives the built-in loop the control tools; the others get them over `worker mcp`.
    """
    configured = _read(home)
    engines: dict[str, Engine] = {}
    for name in dict.fromkeys(("native", *_AGENTS, *configured)):
        options = dict(configured.get(name, {}))
        if not options.pop("enabled", True):
            continue
        # Claude Code, Codex and commands run on this computer, so they are never built hosted.
        if hosted and name != "native":
            continue
        try:
            engine = _build(home, name, options, controls)
        except (TypeError, ValueError, KeyError) as error:
            raise ConfigError(f"[engines.{name}] in {home.config_file}: {error}") from error
        if hosted and engine.probe().local_only:
            continue
        engines[name] = engine
    return engines


def _read(home: Home) -> dict[str, dict[str, Any]]:
    try:
        text = home.config_file.read_text("utf-8-sig")
    except FileNotFoundError:
        return {}
    try:
        table = tomllib.loads(text).get("engines", {})
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{home.config_file} is not valid TOML: {error}") from error
    if not isinstance(table, dict) or not all(isinstance(v, dict) for v in table.values()):
        raise ConfigError(f"{home.config_file}: [engines] holds one table per engine")
    return table


def _build(home: Home, name: str, options: dict[str, Any], controls: Controls | None) -> Engine:
    if name == "native":
        return _native(home, options, controls)
    if name in _AGENTS:
        return _AGENTS[name](home, **options)
    if "preset" in options:
        chosen = options.pop("preset")
        if chosen not in PRESETS:
            raise ValueError(f"no preset {chosen!r}. There are: {', '.join(PRESETS)}")
        return CommandEngine(name, preset(chosen, **options))
    if "argv" not in options:
        raise ValueError("needs `argv` or `preset`")
    known = {f.name for f in fields(CommandSpec)}
    if unknown := sorted(set(options) - known):
        raise ValueError(f"unknown setting {', '.join(unknown)}")
    for key in ("argv", "model_args", "env"):
        if key in options:
            options[key] = tuple(options[key])
    if "access_args" in options:
        options["access_args"] = {k: tuple(v) for k, v in options["access_args"].items()}
    return CommandEngine(name, CommandSpec(**options))


def _native(home: Home, options: dict[str, Any], controls: Controls | None) -> Engine:
    # Imported here: the built-in loop and its model clients are not needed to list the others.
    from ..connect.tools import for_run
    from ..native.engine import NativeEngine

    class Native(NativeEngine):
        """The built-in loop, with the connections of the bot that a run belongs to."""

        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            one = copy.copy(self)
            one._extra_tools = (*self._extra_tools, *for_run(home, request.run_id))
            async with aclosing(NativeEngine.run(one, request)) as events:  # type: ignore[type-var]
                async for event in events:
                    yield event

    return Native(home, extra_tools=task_tools(home, controls), **options)
