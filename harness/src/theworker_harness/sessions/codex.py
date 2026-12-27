"""Session files of Codex: one JSON record a line.

Seen with 0.149, 0.178 and 0.180, where every finished item of the talk is one record. Older files
mix the talk of a session with that of the one it was split off from, so they are not read.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..context.record import Builder
from .form import CannotRead, Found, parsed, when, whole_lines, words

WHOSE = "Codex"
_SILENT = {"Reasoning", "ContextCompaction"}
_OLD = {"user_message", "agent_message"}
_SERVICE = re.compile(rb"mcp__(?!worker-ask__)|mcp_resource")
_CALLS = {"custom_tool_call", "function_call"}
# Calls that use no account at another service. Any other one counts as one that does.
_NAMES = """
    apply_patch close_agent create_goal exec exec_command followup_task get_goal interrupt_agent
    list_agents request_user_input resume_agent send_input send_message shell shell_command
    spawn_agent tool_search update_goal update_plan view_image wait wait_agent web_search
    write_stdin
"""
_LOCAL = frozenset(_NAMES.split())
_WEB = "web.search"


def read(path: Path) -> Found:
    made, folders = Builder(), set[str]()
    own = version = None
    for line in whole_lines(path):
        record = parsed(line)
        payload = record.get("payload") if record else None
        if record is None or not isinstance(payload, dict):
            raise CannotRead(WHOSE, version)
        if own is None:
            if record.get("type") != "session_meta" or not isinstance(payload.get("id"), str):
                raise CannotRead(WHOSE)
            own, version = payload["id"], str(payload.get("cli_version"))
        if isinstance(payload.get("cwd"), str) and payload.get("id", own) == own:
            folders.add(payload["cwd"])
        type_ = payload.get("type")
        # A tool that is called from code is named only in the text.
        known = payload.get("name") in _LOCAL and not _SERVICE.search(line)
        if record["type"] == "response_item" and type_ in _CALLS and not known:
            made.uses_connections()
        if record["type"] != "event_msg":
            continue
        if type_ in _OLD:
            raise CannotRead(WHOSE, version)
        if type_ == "item_completed" and payload.get("thread_id") == own:
            item = payload.get("item")
            if not isinstance(item, dict):
                raise CannotRead(WHOSE, version)
            _item(made, item, record, version)
    if own is None:
        raise CannotRead(WHOSE)
    return Found(made.record(), folders, version)


def _item(made: Builder, item: dict[str, Any], record: dict[str, Any], version: str | None) -> None:
    type_, at = item.get("type"), when(record)
    if type_ in _SILENT:
        return
    if type_ == "UserMessage":
        made.told(words(item.get("content")), at)
        return
    if type_ in ("AgentMessage", "Plan"):
        made.said(words(item.get("content")) or str(item.get("text") or ""), at)
        return
    given: dict[str, Any] = {}
    if type_ == "CommandExecution":
        name, given = "command", {"command": item.get("command")}
    elif type_ == "FileChange" and isinstance(item.get("changes"), dict):
        name, given = "file_change", {"changes": [{"path": p} for p in item["changes"]]}
    elif type_ == "McpToolCall":
        name = f"mcp__{item.get('server')}__{item.get('tool')}"
        if item.get("server") == "worker":
            made.uses_connections()  # a run of ours, whose tools can be those of a service
    elif type_ == "CollabAgentToolCall":
        name = f"agent {item.get('tool')}"
    elif type_ == "Extension":
        name, given = str(item.get("kind")), {"query": item.get("query")}
        if name != _WEB:
            made.uses_connections()
    else:
        raise CannotRead(WHOSE, version)
    id_ = str(item.get("id"))
    made.started(id_, name, given, at)
    made.finished(id_, at, item.get("status") != "failed")
