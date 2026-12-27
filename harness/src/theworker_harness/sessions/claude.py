"""Transcripts of Claude Code: one JSON record a line, for a session or one of its agents.

Seen with 2.1.226 and 2.1.348 to 2.1.358. Records that hold no talk (settings, titles, costs) come
and go with versions, so an unknown one is passed over. An unknown form of the talk itself is not.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..context.record import Builder
from .form import CannotRead, Found, parsed, when, whole_lines, words

WHOSE = "Claude Code"
_SILENT = {
    "thinking",
    "redacted_thinking",
    "image",
    "document",
    "fallback",
    "container_upload",
}
# Records about the talk that repeat a part of it under the same names.
_COPIES = {"system", "api-request-blob"}
# Talk that nobody typed: results of background work, and what the program adds by itself.
_NOT_TOLD = {"task-notification", "auto-continuation"}
_ADDED = re.compile(r"<system-reminder>.*?(?:</system-reminder>|\Z)", re.DOTALL)
_PRINTED = ("<local-command-", "<bash-stdout>", "<bash-stderr>", "<task-notification>")
_OURS = "mcp__worker-ask__"  # the tools of a run of ours can be those of a connected service
_MARK = "marker_only_not_a_tool_call"  # says that a service is connected, and not that it was used
_NOTED = "ReadMcpResourceTool"  # stands in the notes of sessions that never called it
# Tools that use no account at another service. Any other one counts as one that does, so a new tool
# keeps words back until it is known here. The web is read without an account.
_NAMES = """
    Agent AskUserQuestion Bash BashOutput CronCreate CronDelete CronList Edit EnterPlanMode
    EnterWorktree ExitPlanMode ExitWorktree Glob Grep KillBash KillShell LS LSP ListAgents Monitor
    MultiEdit NotebookEdit NotebookRead PowerShell Read ScheduleWakeup SendMessage Skill
    SlashCommand StructuredOutput Task TaskCreate TaskGet TaskList TaskOutput TaskStop TaskUpdate
    TodoRead TodoWrite ToolSearch WebFetch WebSearch Workflow Write web_fetch web_search
"""
_LOCAL = frozenset(_NAMES.split())
_PROMPT = "<command-name>/mcp__"  # a text that a service gave, asked for by the person
_HINTS = (b"tool_use", b"tools-used", b"mcp_")  # in every line that `_foreign` can say yes to


def read(path: Path) -> Found:
    made, folders, seen = Builder(), set[str](), set[str]()
    version, talk = None, False
    for line in whole_lines(path):
        record = parsed(line)
        if record is None:
            raise CannotRead(WHOSE, version)
        version = record["version"] if isinstance(record.get("version"), str) else version
        if isinstance(record.get("cwd"), str):
            folders.add(record["cwd"])
        id_ = record.get("uuid")
        if isinstance(id_, str):
            if id_ in seen:  # a session that was taken up again repeats what was before
                continue
            seen.add(id_)
        type_ = record.get("type")
        if _foreign(record):
            made.uses_connections()
        if type_ in ("user", "assistant"):
            talk = True
            _talk(made, record, version)
        elif type_ == "attachment":
            _queued(made, record)
        elif not isinstance(type_, str) or (type_ not in _COPIES and "message" in record):
            raise CannotRead(WHOSE, version)
    if not talk:
        raise CannotRead(WHOSE, version)
    return Found(made.record(), folders, version)


def used_a_service(path: Path) -> bool:
    """Whether an agent got something from a connected service. Quicker than `read`. A line that
    cannot be read may say so, so it counts."""
    for line in whole_lines(path):
        if any(hint in line for hint in _HINTS):
            record = parsed(line)
            if record is None or _foreign(record):
                return True
    return False


def _foreign(record: dict[str, Any]) -> bool:
    """Whether this record says that something of a connected service came into the talk."""
    type_ = record.get("type")
    if type_ == "tools-used":
        names = record.get("tools")
        return isinstance(names, list) and any(
            _is_service(n) for n in names if not str(n).endswith((_MARK, _NOTED))
        )
    if type_ == "attachment":
        note = record.get("attachment")
        return isinstance(note, dict) and "mcp_resource" in str(note.get("type"))
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if type_ not in ("user", "assistant") or not content:
        return False
    if isinstance(content, str):
        return _PROMPT in content
    return isinstance(content, list) and any(
        (str(b.get("type")).endswith("tool_use") and _is_service(b.get("name")))
        or _PROMPT in str(b.get("text"))
        for b in content
        if isinstance(b, dict)
    )


def _is_service(name: object) -> bool:
    return not isinstance(name, str) or not (name in _LOCAL or name.startswith(_OURS))


def _talk(made: Builder, record: dict[str, Any], version: str | None) -> None:
    message, at = record.get("message"), when(record)
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str | list):
        raise CannotRead(WHOSE, version)
    if record.get("isApiErrorMessage"):
        return
    mine = record["type"] == "assistant"
    told = not (record.get("isMeta") or record.get("isCompactSummary") or _origin(record))
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for block in content:
        type_ = block.get("type") if isinstance(block, dict) else None
        if type_ == "text" and isinstance(block.get("text"), str):
            if mine:
                made.said(block["text"], at)
            elif told:
                _told(made, block["text"], at)
        elif type_ in ("tool_use", "server_tool_use"):
            given = block.get("input")
            name = str(block.get("name"))
            made.started(str(block.get("id")), name, given if isinstance(given, dict) else {}, at)
        elif isinstance(type_, str) and type_.endswith("tool_result"):
            made.finished(str(block.get("tool_use_id")), at, not block.get("is_error"))
        elif type_ not in _SILENT:
            raise CannotRead(WHOSE, version)


def _queued(made: Builder, record: dict[str, Any]) -> None:
    """A message that came while the agent was at work."""
    note = record.get("attachment")
    if isinstance(note, dict) and note.get("type") == "queued_command" and not _origin(note):
        _told(made, words(note.get("prompt")), when(record))


def _origin(record: dict[str, Any]) -> bool:
    origin = record.get("origin")
    return isinstance(origin, dict) and origin.get("kind") in _NOT_TOLD


def _told(made: Builder, text: str, at: Any) -> None:
    text = _ADDED.sub("", text).strip()
    if text and not text.startswith(_PRINTED):
        made.told(text, at)
