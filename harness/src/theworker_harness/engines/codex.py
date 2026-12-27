"""Codex, headless: `codex exec --json`.

The person's own login is used. Their config and rule files are not.

Access is passed to Codex as its own sandbox mode, and the harness never answers an approval
(`approval_policy="never"`, so anything that would ask is refused):

- read_only: `--sandbox read-only`
- workspace_write: `--sandbox workspace-write`
- full: `--sandbox danger-full-access`

The sandbox is Codex's, not ours. On Windows, without the person's config, Codex treats
workspace-write as read-only (seen with 0.180.0), so for that level its `unelevated` Windows
sandbox is selected for the run; it sets permissions on the workspace folder. It cannot write
in a folder whose permissions admit the owner alone, such as one from `tempfile.mkdtemp`.
Codex's workspace-write also allows the system temp folder.

The apps, plugins, hooks and agents that the person has in Codex are switched off for our runs: the
sandbox holds commands only, and `--ignore-user-config` leaves `hooks.json` and the apps of the
ChatGPT account on. Codex refuses to start on the name of a feature that it does not know, so it is
asked first which ones it has. If it cannot say, the run starts with them on and a note says so.
Another session can put a message in line for one of our threads with `codex queue`. No flag of
0.180.0 refuses that, and whether a run of `codex exec` ever reads it is not known.

Codex has no turn or cost flags, so the harness stops a run after `max_turns` tool calls; cost
is unknown.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..home import Home
from ..types import (
    Capabilities,
    EngineEvent,
    Finished,
    Note,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Usage,
)
from .process import ask, clean_env, output_of, resolve_program
from .refusal import by_words, retry_time
from .stream import (
    MCP_COMMAND,
    MCP_NAME,
    JsonTranslator,
    Outcome,
    Totals,
    failure,
    run_process,
    shorten,
)

_SANDBOX = {
    "read_only": "read-only",
    "workspace_write": "workspace-write",
    "full": "danger-full-access",
}
# What would let others act in a run, or a run act as the person elsewhere.
_SWITCHED_OFF = {
    "apps",
    "browser_use",
    "browser_use_external",
    "codex_hooks",  # the older name
    "computer_use",
    "hooks",
    "multi_agent",
    "multi_agent_v2",
    "plugins",
}
_FEATURE = re.compile(r"^(\w+) +\w[\w ]*? +(?:true|false)$", re.MULTILINE)
# A launcher that picks a version by itself looks the same after an update.
_ASK_AGAIN_S = 3600
_TOOL_ITEMS = {"command_execution", "mcp_tool_call", "tool_call", "file_change", "web_search"}
# The request may have been worked on before the connection broke.
_CUT_OFF = ("stream disconnected", "server response")
_QUIET_ITEMS = {"reasoning", "todo_list"}


class CodexEngine:
    name = "codex"

    def __init__(
        self,
        home: Home | None = None,
        *,
        command: str | Sequence[str] = "codex",
        model: str | None = None,
        effort: str | None = None,
        windows_sandbox: str = "unelevated",
        pass_env: Sequence[str] = (),
        mcp_command: Sequence[str] = MCP_COMMAND,
    ) -> None:
        self._command = (command,) if isinstance(command, str) else tuple(command)
        self._model = model
        self._effort = effort
        self._windows_sandbox = windows_sandbox
        self._pass_env = tuple(pass_env)
        self._mcp_command = tuple(mcp_command)
        self._totals = Totals(self.name, home)
        self._known: tuple[Any, float, list[str]] | None = None  # program, until when, answer

    def probe(self) -> Capabilities:
        env = clean_env(("CODEX_HOME", *self._pass_env))
        try:
            path = resolve_program(self._command[0], env)[-1]
            code, version = output_of([*self._command, "--version"], env)
            if code != 0 or not version:
                raise OSError(f"`{self._command[0]} --version` failed")
            code, status = output_of([*self._command, "login", "status"], env)
        except (OSError, subprocess.TimeoutExpired) as error:
            return Capabilities(name=self.name, available=False, detail=str(error))
        # The status line may go on to show part of a key, after " - ".
        login = next(
            (line.split(" - ")[0] for line in status.splitlines() if line.startswith("Logged in")),
            None,
        )
        logged_in = code == 0 and login is not None
        return Capabilities(
            name=self.name,
            available=logged_in,
            version=version.split()[-1],
            detail=f"{login.lower() if logged_in and login else 'run `codex login`'}; {path}",
            resume=True,
            tools=True,
        )

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        previous = self._totals.get(request.session_id) if request.session_id else None
        translator = _Translator(request, request.model or self._model, previous)
        prompt = f"{request.system}\n\n{request.prompt}" if request.system else request.prompt
        features = await self._features(request.timeout_s)
        if not features:
            yield Note("features_not_switched_off", {})
        events = run_process(
            self._argv(request, features),
            cwd=request.cwd,
            env=clean_env(
                ("CODEX_HOME", *self._pass_env),
                {**request.tool_env, "WORKER_RUN_ID": request.run_id},
            ),
            prompt=prompt,
            timeout_s=request.timeout_s,
            translator=translator,
        )
        try:
            async for event in events:
                if isinstance(event, Finished):
                    if translator.totals and translator.session_id:
                        self._totals.put(translator.session_id, translator.totals)
                    if event.status == "error":
                        self._known = None  # perhaps it no longer knows one of these names
                    if translator.includes_earlier_runs:
                        yield Note("usage_includes_earlier_runs", {})
                yield event
        finally:
            await events.aclose()  # type: ignore[attr-defined]

    async def _features(self, timeout_s: float) -> list[str]:
        """The features to switch off that this version has. An answer is kept for the same program:
        an update may come while we run for weeks."""
        env = clean_env(("CODEX_HOME", *self._pass_env))
        try:
            program = await asyncio.to_thread(self._program, env)
            if self._known and self._known[0] == program and time.monotonic() < self._known[1]:
                return self._known[2]
            argv = [*self._command, "features", "list"]
            code, said = await ask(argv, env, min(30, timeout_s))
        except (OSError, subprocess.TimeoutExpired):
            return []
        found = sorted(_SWITCHED_OFF.intersection(_FEATURE.findall(said))) if code == 0 else []
        self._known = (program, time.monotonic() + _ASK_AGAIN_S, found) if found else None
        return found

    def _program(self, env: Mapping[str, str]) -> list[Any]:
        """What tells one version of the program files from another, without starting it."""
        seen: list[Any] = []
        for part in (*resolve_program(self._command[0], env), *self._command[1:]):
            file = Path(part)
            if not (file.is_absolute() and file.is_file()):
                continue
            file = file.resolve()
            stat = file.stat()
            seen.append((str(file), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
            # npm gives every file the same date, and only this one names the version for sure.
            about = file.parent.parent / "package.json"
            if about.is_file():
                seen.append(about.read_bytes())
        return seen

    def _argv(self, request: RunRequest, features: Sequence[str]) -> list[str]:
        argv = [*self._command, "exec", "--sandbox", _SANDBOX[request.access]]
        for feature in features:
            argv += ["--disable", feature]
        argv += ["-C", str(request.cwd), "--ignore-rules"]
        if request.access != "full":
            argv += ["--web-search", "disabled"]
        if request.session_id:
            argv.append("resume")
        argv += ["--json", "--skip-git-repo-check", "--ignore-user-config"]
        if model := request.model or self._model:
            argv += ["-m", model]
        if self._effort:
            argv += ["--effort", self._effort]
        for key, value in self._config(request).items():
            argv += ["-c", f"{key}={json.dumps(value)}"]
        if request.session_id:
            argv.append(request.session_id)
        return [*argv, "-"]

    def _config(self, request: RunRequest) -> dict[str, Any]:
        config: dict[str, Any] = {"approval_policy": "never"}
        if sys.platform == "win32" and request.access == "workspace_write":
            config["windows.sandbox"] = self._windows_sandbox
        if request.tool_env:
            server = f"mcp_servers.{MCP_NAME}"
            command, *args = self._mcp_command
            config |= {
                f"{server}.command": command,
                f"{server}.args": args,
                # Names only: the values stay out of the command line.
                f"{server}.env_vars": sorted(request.tool_env),
                f"{server}.required": True,
                f"{server}.default_tools_approval_mode": "approve",
                f"{server}.startup_timeout_sec": 60,
                f"{server}.tool_timeout_sec": 600,
                "shell_environment_policy.exclude": sorted(request.tool_env),
            }
        return config


class _Translator(JsonTranslator):
    def __init__(
        self, request: RunRequest, model: str | None, previous: dict[str, float] | None
    ) -> None:
        super().__init__()
        self._model = model
        self._resumed = request.session_id is not None
        self._previous = previous
        self._max_tools = request.max_turns
        self._open: set[str] = set()
        self._tools = 0
        self._text = ""
        self._error: str | None = None
        self._failed = False
        self._answered = False
        self.includes_earlier_runs = False
        self.session_id = request.session_id
        self.totals: dict[str, float] | None = None

    def translate(self, record: dict[str, Any]) -> list[EngineEvent]:
        kind = record.get("type")
        if kind == "thread.started":
            self.session_id = record["thread_id"]
            return [Started(self.session_id, self._model)]
        if kind in ("item.started", "item.completed", "item.updated"):
            return self._item(record["item"], kind)
        if kind == "turn.completed":
            usage = record["usage"]
            self.totals = {
                "input": usage.get("input_tokens") or 0,
                "cached": usage.get("cached_input_tokens") or 0,
                "output": usage.get("output_tokens") or 0,
            }
            return []
        if kind == "turn.failed":
            self._failed = True
            self._error = shorten(record["error"].get("message"), 800)
            return []
        if kind == "error":
            self._error = shorten(record.get("message"), 800)
            return [Note("engine_error", {"message": self._error})]
        if kind == "turn.started":
            return []
        return self.note("unknown_event", type=str(kind))

    def _item(self, item: dict[str, Any], kind: str) -> list[EngineEvent]:
        type_ = item.get("type")
        done = kind == "item.completed"
        self._answered = self._answered or type_ != "error"
        if type_ == "agent_message":
            if not done:
                return []
            self._text = item["text"]
            return [TextDelta(self._text)]
        if type_ == "error":
            return [Note("engine_error", {"message": shorten(item.get("message"), 800)})]
        if type_ not in _TOOL_ITEMS:
            if type_ in _QUIET_ITEMS or kind != "item.completed":
                return []
            return self.note("unknown_event", type=f"item/{type_}")
        return self._tool(item, str(type_), done)

    def _tool(self, item: dict[str, Any], type_: str, done: bool) -> list[EngineEvent]:
        call = str(item["id"])
        events: list[EngineEvent] = []
        if call not in self._open:
            self._open.add(call)
            self._tools += 1
            if self._tools > self._max_tools:
                self.stop_reason = f"stopped after {self._max_tools} tool calls (turn limit)"
            name: str = type_
            arguments: object = {}
            if type_ == "mcp_tool_call":
                name = f"mcp__{item.get('server')}__{item.get('tool')}"
                arguments = item.get("arguments") or {}
            elif type_ == "tool_call":
                name = str(item.get("tool"))
                arguments = item.get("arguments") or item.get("input") or {}
            elif type_ == "command_execution":
                arguments = {"command": item.get("command")}
            elif type_ == "file_change":
                arguments = {"changes": item.get("changes")}
            elif type_ == "web_search":
                arguments = {"query": item.get("query")}
            events.append(ToolStarted(call, name, arguments if isinstance(arguments, dict) else {}))
        if done:
            ok = item.get("status") not in ("failed", "declined") and not item.get("error")
            if type_ == "command_execution":
                ok = ok and item.get("exit_code") == 0
                output = item.get("aggregated_output") or ""
            else:
                output = item.get("error") or _content(item.get("result")) or item.get("changes")
                output = output or ""
            events.append(ToolFinished(call, ok, shorten(output)))
        return events

    def finish(self, outcome: Outcome) -> Finished:
        usage = self._run_usage()
        ok = (
            self.totals is not None
            and not self._failed
            and outcome.exit_code == 0
            and not outcome.timed_out
        )
        if not ok:
            return self._refusal(failure(outcome, self._error, text=self._text, usage=usage))
        return Finished(status="ok", text=self._text, usage=usage, exit_code=0)

    def _refusal(self, finished: Finished) -> Finished:
        said = self._error or finished.error or ""  # the second holds what stderr said
        if self.stop_reason or not (why := by_words(said)):
            return finished
        finished = replace(finished, stopped=why, retry_at=retry_time(said, datetime.now(UTC)))
        if self._answered or any(words in said for words in _CUT_OFF):
            return finished
        return replace(finished, usage=Usage(), cost_microusd=0)  # refused, so nothing was used

    def _run_usage(self) -> Usage:
        """Totals of a resumed session include earlier runs."""
        if self.totals is None:
            return Usage(known=False)
        totals = self.totals
        if self._resumed:
            if self._previous is None:
                self.includes_earlier_runs = True
            else:
                totals = {key: max(value - self._previous[key], 0) for key, value in totals.items()}
        return Usage(int(totals["input"]), int(totals["cached"]), int(totals["output"]))


def _content(result: object) -> object:
    """The text of an MCP result; anything else as it is."""
    if isinstance(result, dict) and isinstance(result.get("content"), list):
        return "\n".join(str(part.get("text", part.get("type"))) for part in result["content"])
    return result
