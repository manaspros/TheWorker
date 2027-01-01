"""Claude Code, headless: `claude -p` with stream-json output.

The person's own login is used. Their settings, hooks, plugins and MCP servers are not: no
setting source is loaded and only the harness's MCP server is configured.

Access is enforced by Claude Code's permission rules, not by a sandbox:

- read_only: the Read, Grep and Glob tools, plus the harness tools. `--restricted` keeps the
  file tools inside the workspace.
- A run with many connection tools also gets `ToolSearch`, so that their definitions are loaded
  when needed. The harness's own tools are always loaded.
- workspace_write: also Edit and Write inside the workspace, and the exact shell commands the
  done contract runs (`allow_commands` on the request). On Windows Claude Code has no Bash
  sandbox. An allowed command can run code from files the engine just edited, with the person's
  own rights.
- full: every tool, no permission checks. The core asks the person before using it.

A run refuses messages from the person's other Claude Code sessions, which would reach it between
two tool calls otherwise (https://code.claude.com/docs/en/cross-session-messaging). Managed settings
of an organization stand above ours. A version that does not know the setting ignores it.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..connect.tools import for_run
from ..home import Home
from ..types import (
    Capabilities,
    Copy,
    EngineEvent,
    Finished,
    Note,
    Past,
    Reader,
    RunRequest,
    Started,
    TextDelta,
    ToolFinished,
    ToolStarted,
    Usage,
)
from . import outward
from .claude_copy import NOT_SHOWN, ClaudeCopy, last_request, session_file, shown, too_old
from .claude_reader import ClaudeReader
from .process import clean_env, output_of, resolve_program
from .refusal import Why, by_status, by_words
from .stream import (
    MCP_COMMAND,
    MCP_NAME,
    REFUSAL,
    JsonTranslator,
    Outcome,
    Totals,
    failure,
    run_process,
    shorten,
)

_READ_TOOLS = ("Read", "Grep", "Glob")
_EDIT_TOOLS = ("Edit", "Write")
# Claude Code sends every MCP tool definition with each request unless `ToolSearch` is in `--tools`.
# With it, they are found when needed, which costs one more step for each search. Its documentation
# says that below about 10 tools, loading all of them is the faster way
# (https://code.claude.com/docs/en/agent-sdk/tool-search).
_MANY_TOOLS = 10
_ENV = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH")
_SETTINGS_ENV = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "DISABLE_AUTOUPDATER": "1",
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
}
_SETTINGS = {"crossSessionInbound": "refuse"}
_REFUSE = f"import sys; sys.stderr.write('Refused: {REFUSAL}.'); sys.exit(2)"
# Asked before every call of any tool, and exit code 2 refuses it. It is started without a shell.
# If it cannot be started, takes too long or answers anything else, the call is refused as well
# (https://code.claude.com/docs/en/hooks). `disableAllHooks` would switch it off with the others.
_NO_TOOLS = {
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": sys.executable,
                        "args": ["-I", "-S", "-c", _REFUSE],
                        "timeout": 20,
                        "onFailure": "block",
                    }
                ],
            }
        ]
    }
}


def _hold(home: Home, run_id: str) -> dict[str, Any]:
    """Asked before every command. It refuses what cannot be undone until the person says yes."""
    hook = {
        "type": "command",
        "command": sys.executable,
        "args": ["-I", "-m", "theworker_harness.hold_hook", str(home.path), run_id],
        "timeout": 60,
        "onFailure": "block",
    }
    matched = {"matcher": "Bash|PowerShell|Monitor", "hooks": [hook]}
    return {"hooks": {"PreToolUse": [matched]}}


def closed(
    folder: Path, *, refuse_tools: bool = False, extra: dict[str, Any] | None = None
) -> list[str]:
    """What every start of Claude Code gets, so that nothing of the person's own set-up and other
    sessions reaches it. The folder is ours and lasts as long as the process."""
    settings = folder / "settings.json"
    own = _NO_TOOLS if refuse_tools else (extra or {})
    settings.write_text(json.dumps(_SETTINGS | own), "utf-8")
    return [
        "--setting-sources",
        "",
        "--settings",
        str(settings),
        "--strict-mcp-config",
        "--permission-prompts",
        "none",
    ]


_REFUSED: dict[str, Why] = {
    "authentication_failed": "key",
    "oauth_org_not_allowed": "key",
    "cloud_credential_error": "key",
    "billing_error": "money",
    "account_on_hold": "money",
    "rate_limit": "limited",
    "overloaded": "down",
    "server_error": "down",
}
_QUIET_SYSTEM = {"status", "thinking_tokens", "hook_started", "hook_progress", "hook_response"}


class ClaudeEngine:
    name = "claude"

    def __init__(
        self,
        home: Home | None = None,
        *,
        command: str | Sequence[str] = "claude",
        model: str | None = None,
        effort: str | None = None,
        pass_env: Sequence[str] = (),
        mcp_command: Sequence[str] = MCP_COMMAND,
    ) -> None:
        self._command = (command,) if isinstance(command, str) else tuple(command)
        self._model = model
        self._effort = effort
        self._pass_env = tuple(pass_env)
        self._mcp_command = tuple(mcp_command)
        self._home = home
        self._totals = Totals(self.name, home)

    def probe(self) -> Capabilities:
        env = self._env()
        try:
            path = resolve_program(self._command[0], env)[-1]
            code, version = output_of([*self._command, "--version"], env)
            if code != 0 or not version:
                raise OSError(f"`{self._command[0]} --version` failed")
            _, status = output_of([*self._command, "auth", "status"], env)
            login = json.loads(status)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            return Capabilities(name=self.name, available=False, detail=str(error))
        logged_in = bool(login.get("loggedIn"))
        how = f"logged in ({login.get('authMethod')})" if logged_in else "run `claude auth login`"
        return Capabilities(
            name=self.name,
            available=logged_in,
            version=version.split()[0],
            detail=f"{how}; {path}",
            resume=True,
            tools=True,
        )

    def readers(self, models: Iterable[str] = ()) -> list[Reader]:
        """For questions about other agents: the cheapest model, whatever was asked for."""
        return [ClaudeReader(self._command, self._env())]

    def copy_of(self, past: Past) -> Copy | str:
        """The agent of that run once more, or why that cannot be."""
        if why := too_old(past.version):
            return why
        if self._home is None or shown(self._home) != past.version:
            return NOT_SHOWN.format(version=past.version)
        env = self._env()
        config = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        path = session_file(config, past.session_id)
        if path is None:
            return "Its session file is not here."
        try:
            last = last_request(path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return "Its session file could not be read."
        if isinstance(last, str):
            return last
        # As `run` starts it, but for the rules that allow a tool.
        request = RunRequest(past.run_id, "", past.cwd, past.access, tool_env={"": ""})
        access = self._access_args(request)
        if past.access == "full" or "Bash" in ",".join(access):
            return "It may run commands."
        model = past.asked or self._model
        effort = ["--effort", self._effort] if self._effort else []
        return ClaudeCopy(
            command=self._command,
            env=env,
            session_id=past.session_id,
            run_id=past.run_id,
            cwd=past.cwd,
            last=last,
            access=tuple(access[: access.index("--allowedTools")]),
            model_args=(*(["--model", model] if model else []), *effort),
            server=self._mcp_command,
            home=self._home.path,
        )

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        previous = self._totals.get(request.session_id) if request.session_id else None
        translator = _Translator(
            resumed=request.session_id is not None,
            previous_cost=None if previous is None else previous["cost_microusd"],
        )
        with tempfile.TemporaryDirectory(prefix="worker-claude-") as folder:
            events = run_process(
                self._argv(request, Path(folder)),
                cwd=request.cwd,
                env=self._env(request.run_id),
                prompt=request.prompt,
                timeout_s=request.timeout_s,
                translator=translator,
            )
            try:
                async for event in events:
                    if isinstance(event, Finished) and translator.total_cost is not None:
                        session = translator.session_id
                        if session:
                            self._totals.put(session, {"cost_microusd": translator.total_cost})
                    yield event
            finally:
                await events.aclose()  # type: ignore[attr-defined]

    def _env(self, run_id: str = "") -> dict[str, str]:
        run = {"WORKER_RUN_ID": run_id} if run_id else {}
        return clean_env((*_ENV, *self._pass_env), {**_SETTINGS_ENV, **run})

    def _argv(self, request: RunRequest, folder: Path) -> list[str]:
        argv = [
            *self._command,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            *closed(folder, extra=self._holding(request)),
            "--max-turns",
            str(request.max_turns),
        ]
        argv += self._access_args(request)
        if request.tool_env:
            config = folder / "mcp.json"
            command, *args = self._mcp_command
            server = {
                "type": "stdio",
                "command": command,
                "args": args,
                "env": dict(request.tool_env),
            }
            config.write_text(json.dumps({"mcpServers": {MCP_NAME: server}}), "utf-8")
            argv += ["--mcp-config", str(config)]
        if request.system:
            system = folder / "system.md"
            system.write_text(request.system, "utf-8")
            argv += ["--append-system-prompt-file", str(system)]
            if request.session_id:
                # Otherwise a resumed session keeps the system text it was started with.
                argv += ["--system-prompt-snapshot", "off"]
        if model := request.model or self._model:
            argv += ["--model", model]
        if self._effort:
            argv += ["--effort", self._effort]
        if request.max_microusd is not None:
            argv += ["--max-budget-usd", f"{request.max_microusd / 1_000_000:.6f}"]
        if request.session_id:
            argv += ["--resume", request.session_id]
        return argv

    def _holding(self, request: RunRequest) -> dict[str, Any] | None:
        if self._home is None or request.access == "read_only":
            return None
        if not outward.settings(self._home).applies(request.access):
            return None
        return _hold(self._home, request.run_id)

    def _access_args(self, request: RunRequest) -> list[str]:
        harness = [f"mcp__{MCP_NAME}"] if request.tool_env else []
        if request.access == "full":
            return ["--permission-mode", "bypassPermissions"]
        tools = list(_READ_TOOLS)
        allowed = list(harness)
        if request.access == "workspace_write":
            tools += _EDIT_TOOLS
            allowed += _EDIT_TOOLS
            rules = _command_rules(getattr(request, "allow_commands", ()))
            if rules:
                tools.append("Bash")
                allowed += rules
        if request.tool_env and self._connection_tools(request.run_id) >= _MANY_TOOLS:
            # It only reads definitions. A call of a tool found this way is checked like any other.
            tools.append("ToolSearch")
            allowed.append("ToolSearch")
        args = ["--restricted", "--permission-mode", "dontAsk", "--tools", ",".join(tools)]
        return [*args, "--allowedTools", *allowed] if allowed else args

    def _connection_tools(self, run_id: str) -> int:
        """How many tools of the bot's connections this run is given. The ones that are off are not
        among them."""
        if self._home is None:
            return 0
        return len(for_run(self._home, run_id))


def _command_rules(commands: Sequence[Sequence[str]]) -> list[str]:
    """One exact permission rule per command. A character that would widen a rule drops it."""
    rules = (shlex.join(argv) for argv in commands)
    return [f"Bash({rule})" for rule in rules if not set(rule) & set("*()\r\n")]


class _Translator(JsonTranslator):
    def __init__(self, *, resumed: bool, previous_cost: float | None) -> None:
        super().__init__()
        self._resumed = resumed
        self._previous_cost = previous_cost
        self._streamed = False
        self._model: str | None = None  # as `init` named it, or that answered first
        self._other = False  # whether another one answered too
        self._texts: list[str] = []
        self._result: dict[str, Any] | None = None
        self._rejected: dict[str, Any] = {}  # the last word about the plan's limit, if it was a no
        self._refused: Why | None = None  # by the last request, until one is answered
        self.session_id: str | None = None
        self.total_cost: int | None = None

    def translate(self, record: dict[str, Any]) -> list[EngineEvent]:
        kind = record.get("type")
        if kind == "system":
            return self._system(record)
        if kind == "stream_event":
            delta = record["event"].get("delta", {})
            if delta.get("type") != "text_delta" or record.get("parent_tool_use_id"):
                return []
            self._streamed = True
            return [TextDelta(delta["text"])]
        if kind == "assistant":
            return self._assistant(record)
        if kind == "user":
            return self._tool_results(record)
        if kind == "rate_limit_event":
            info = record.get("rate_limit_info", {})
            self._rejected = info if info.get("status") == "rejected" else {}
            return [Note("rate_limit", info)]
        if kind == "result":
            self._result = record
            self.session_id = record.get("session_id") or self.session_id
            cost = record.get("total_cost_usd")
            if isinstance(cost, int | float):
                self.total_cost = round(cost * 1_000_000)
            return []
        return self.note("unknown_event", type=str(kind))

    def _system(self, record: dict[str, Any]) -> list[EngineEvent]:
        subtype = record.get("subtype")
        if subtype == "init":
            self.session_id = record.get("session_id")
            named = str(record.get("model"))
            if "claude" in named.lower() or _bare(named) in _FAMILIES:
                self._model = named  # else the name of a deployment, which does not say the model
            events: list[EngineEvent] = [Started(self.session_id, record.get("model"))]
            for server in record.get("mcp_servers", []):
                if server.get("name") == MCP_NAME and server.get("status") != "connected":
                    events += self.note("harness_tools_unavailable", status=server.get("status"))
            return events
        if subtype == "api_retry":
            self._refused = _REFUSED.get(str(record.get("error"))) or by_status(
                record.get("error_status")
            )
            return [Note("retry", {key: record.get(key) for key in ("attempt", "error")})]
        if subtype == "permission_denied":
            return [Note("permission_denied", {"tool": record.get("tool_name")})]
        if subtype in _QUIET_SYSTEM:
            return []
        return self.note("unknown_event", type=f"system/{subtype}")

    def _assistant(self, record: dict[str, Any]) -> list[EngineEvent]:
        events: list[EngineEvent] = []
        subagent = bool(record.get("parent_tool_use_id"))
        if not subagent and record.get("error"):
            # Claude Code wrote this message itself, about the error. `result` repeats it.
            self._refused = _REFUSED.get(str(record["error"])) or self._refused
            return []
        self._refused = None
        said = None if subagent else record["message"].get("model")
        if said and not said.startswith("<"):  # `<synthetic>` is Claude Code itself
            named, answered = _bare(self._model or said), _bare(said)
            if named in _FAMILIES:  # it stands for any of its versions
                other = "claude" in answered and named not in answered.split("-")
                self._model = said
            else:
                other = named != answered
                self._model = self._model or said
            if other and not self._other:
                self._other = True
                events.append(Note("another_model", {"model": said}))
        for block in record["message"]["content"]:
            if block["type"].endswith("tool_use"):  # also one that runs at the provider
                events.append(ToolStarted(block["id"], block["name"], block.get("input") or {}))
            elif block["type"] == "text" and not subagent:
                self._texts.append(block["text"])
                if not self._streamed:
                    events.append(TextDelta(block["text"]))
        if not subagent:
            self._streamed = False
        return events

    def _tool_results(self, record: dict[str, Any]) -> list[EngineEvent]:
        content = record["message"]["content"]
        if not isinstance(content, list):
            return []
        events: list[EngineEvent] = []
        for block in content:
            if block.get("type") != "tool_result":
                continue
            output = block.get("content") or ""
            if isinstance(output, list):
                output = "\n".join(str(part.get("text", part.get("type"))) for part in output)
            events.append(
                ToolFinished(block["tool_use_id"], not block.get("is_error"), shorten(output))
            )
        return events

    def finish(self, outcome: Outcome) -> Finished:
        result = self._result
        text = "".join(self._texts[-1:])
        if result is None:
            return replace(failure(outcome, None, text=text), stopped=self._refused)
        raw = result.get("usage") or {}
        cached = raw.get("cache_read_input_tokens") or 0
        usage = Usage(
            known="input_tokens" in raw,
            input_tokens=(raw.get("input_tokens") or 0)
            + (raw.get("cache_creation_input_tokens") or 0)
            + cached,
            cached_tokens=cached,
            output_tokens=raw.get("output_tokens") or 0,
        )
        ok = (
            result.get("subtype") == "success"
            and not result.get("is_error")
            and outcome.exit_code == 0
            and not outcome.timed_out
        )
        stopped, retry_at = (None, None) if ok else self._why_stopped(result)
        if isinstance(result.get("result"), str) and not stopped:
            text = result["result"]
        if not ok:
            finished = failure(outcome, _reason(result), text=text, usage=usage)
        else:
            finished = Finished(status="ok", text=text, usage=usage, exit_code=0)
        cost = self._run_cost()
        return replace(finished, cost_microusd=cost, stopped=stopped, retry_at=retry_at)

    def _why_stopped(self, result: dict[str, Any]) -> tuple[Why | None, datetime | None]:
        if str(result.get("subtype")).startswith("error_max"):
            return None, None  # our own limits
        why = (
            by_words(_reason(result)) or self._refused or by_status(result.get("api_error_status"))
        )
        if self._rejected.get("errorCode") == "credits_required":
            why = "money"
        resets = self._rejected.get("resetsAt")
        if why != "limited" or not isinstance(resets, int | float):
            return why, None
        try:
            return why, datetime.fromtimestamp(resets, UTC)
        except (ValueError, OverflowError, OSError):
            return why, None

    def _run_cost(self) -> int | None:
        """The reported total includes earlier runs of a resumed session."""
        if self.total_cost is None:
            return None
        if not self._resumed:
            return self.total_cost
        if self._previous_cost is None:
            return None
        spent = self.total_cost - round(self._previous_cost)
        return spent if spent >= 0 else self.total_cost


_FAMILIES = ("opus", "sonnet", "haiku", "fable")


def _bare(model: str) -> str:
    """The name without the date, the size of the window, its provider, and what a cloud adds."""
    name = re.sub(r"\[[^\]]*\]$", "", model.strip().lower())
    name = name.rpartition("/")[2].rpartition("anthropic.")[2]
    return re.sub(r"[-@]\d{8}$", "", re.sub(r"-v\d+(:\d+)?$", "", name)).replace(".", "-")


def _reason(result: dict[str, Any]) -> str:
    if result.get("subtype") == "error_max_turns":
        return "the run reached its turn limit"
    errors = result.get("errors")
    detail = "; ".join(map(str, errors)) if errors else result.get("result")
    return shorten(detail or f"Claude Code reported {result.get('subtype')}", 800)
